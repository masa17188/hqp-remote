"""Add EQ versions of matrix profiles to HQPlayer profile files (HQP Remote tool).
Author: Marcus17 (Toronto) - https://github.com/masa17188 - License: MIT

For every base matrix profile named with --base, one copy per EQ preset is added, named
"<base> +<preset id>" (for example "Room Std +warm"). The presets come from the
"eq" section of config.json. Each copy keeps the base's convolution and appends the preset's
IIR filters (minimum phase, p=m) to the left and right pipelines, with the preset's gain
as headroom. The "mono" preset sums left and right instead (and turns cross-feed off).

Running it again replaces the copies it made before, so it is safe to re-run after
changing a preset. Back up your profile files first.

  python make_eq.py --base "Room Std" --skip night  C:\\...\\cfgs\\MyDAC-*.xml
"""
import argparse
import glob
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

SEP = " +"
HERE = os.path.dirname(os.path.abspath(__file__))


def attr(tag: str, name: str) -> str:
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return m.group(1) if m else ""


def set_attr(tag: str, name: str, value: str) -> str:
    return re.sub(rf'(\b{name}=")[^"]*(")', lambda m: m.group(1) + value + m.group(2), tag, count=1)


def esc_name(s: str) -> str:
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def pipeline(block: str, ch: int):
    m = re.search(rf'<pipeline channel="{ch}" [^>]*?/>', block)
    return m


def make_copy(block: str, base: str, p: dict) -> str:
    b = block.replace(f'name="{esc_name(base)}"', f'name="{esc_name(base + SEP + p["id"])}"', 1)
    p0, p1 = pipeline(b, 0), pipeline(b, 1)
    if not p0 or not p1:
        raise ValueError(f"{base}: no pipelines for channels 0 and 1")
    t0, t1 = p0.group(0), p1.group(0)
    g0, g1 = float(attr(t0, "gain") or 0), float(attr(t1, "gain") or 0)
    if p.get("mono") or p.get("crossmix"):
        # mono: L' = L/2 + R/2 through the left correction, R' = L/2 + R/2 through the right one.
        # crossmix x: L' = (L + x*R)/(1+x), likewise R'; a centred sound keeps its level.
        x = 1.0 if p.get("mono") else float(p["crossmix"])
        h, hx = 20 * math.log10(1 / (1 + x)), 20 * math.log10(x / (1 + x))
        n0, n1 = set_attr(t0, "gain", f"{g0 + h:.2f}"), set_attr(t1, "gain", f"{g1 + h:.2f}")
        p2, p3 = pipeline(b, 2), pipeline(b, 3)
        if not p2 or not p3:
            raise ValueError(f"{base}: mono needs pipelines 2 and 3")
        n2 = set_attr(set_attr(set_attr(set_attr(p2.group(0), "source", "1"), "mixdown", "0"),
                               "process", attr(t0, "process")), "gain", f"{g0 + hx:.2f}")
        n3 = set_attr(set_attr(set_attr(set_attr(p3.group(0), "source", "0"), "mixdown", "1"),
                               "process", attr(t1, "process")), "gain", f"{g1 + hx:.2f}")
        for old, new in ((t0, n0), (t1, n1), (p2.group(0), n2), (p3.group(0), n3)):
            b = b.replace(old, new, 1)
        # cross-feed on top would mix twice (and means nothing on a mono signal)
        b = re.sub(r'(<plugin enabled=")1("[^>]*type="bauer")', r"\g<1>0\2", b)
        return b
    proc, gain = p["process"], float(p.get("gain", 0))
    for t, g in ((t0, g0), (t1, g1)):
        old = attr(t, "process")
        n = set_attr(set_attr(t, "process", (old + "," + proc) if old else proc), "gain", f"{g + gain:.2f}")
        b = b.replace(t, n, 1)
    return b


def process_file(path: str, bases, presets, skip, skip_on) -> int:
    with open(path, encoding="utf-8", newline="") as f:
        x = f.read()
    ids = {p["id"] for p in presets}
    added = 0
    for base in bases:
        # drop copies made by an earlier run
        x = re.sub(rf'[ \t]*<matrix_profile [^>]*name="{re.escape(esc_name(base))}{re.escape(SEP)}'
                   rf'(?:{"|".join(map(re.escape, ids))})">.*?</matrix_profile>\r?\n', "", x, flags=re.S)
        m = re.search(rf'([ \t]*)<matrix_profile [^>]*name="{re.escape(esc_name(base))}">.*?</matrix_profile>(\r?\n)',
                      x, re.S)
        if not m:
            print(f"  {os.path.basename(path)}: no matrix profile '{base}', skipped")
            continue
        block = m.group(0)
        new = ""
        for p in presets:
            if not p["id"] or p["id"] in skip or p["id"] in skip_on.get(base, ()):
                continue
            new += make_copy(block, base, p)
            added += 1
        end = x.rfind("</engine>")
        line_start = x.rfind("\n", 0, end) + 1
        x = x[:line_start] + new + x[line_start:]
    ET.fromstring(x.encode("utf-8"))            # must still be valid XML
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(x)
    return added


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="profile files (wildcards allowed)")
    ap.add_argument("--base", action="append", required=True, help="matrix profile to make EQ copies of")
    ap.add_argument("--skip", action="append", default=[], help="preset id to leave out")
    ap.add_argument("--skip-on", action="append", default=[], metavar="BASE:ID",
                    help="leave a preset out for one base only")
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    a = ap.parse_args()
    with open(a.config, encoding="utf-8") as f:
        presets = [p for p in json.load(f).get("eq", {}).get("presets", []) if isinstance(p, dict)]
    skip_on = {}
    for s in a.skip_on:
        base, _, pid = s.rpartition(":")
        skip_on.setdefault(base, set()).add(pid)
    files = sorted({f for pat in a.files for f in glob.glob(pat)})
    if not files:
        sys.exit("no files")
    for path in files:
        n = process_file(path, a.base, presets, set(a.skip), skip_on)
        print(f"  {os.path.basename(path)}: {n} EQ profiles")


if __name__ == "__main__":
    main()
