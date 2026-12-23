"""Give HQPlayer profile files the EQ slots of HQP Remote (command line version).
Author: Marcus17 (Toronto) - https://github.com/masa17188 - License: MIT

The page can do this for you (Tone EQ > Set up). This tool is for profile files kept elsewhere.
Every plain stereo matrix profile gets copies "<name> +eq", "+mix", "+wide" (see eqlab.py); the
originals are not changed. Running it again replaces the copies. Each file is saved as
<file>.bak first.

  python make_eq.py [--skip "Measurement"] D:\\...\\profiles\\*.xml
"""
import argparse
import glob
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eqlab  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="profile files (wildcards allowed)")
    ap.add_argument("--skip", action="append", default=[], help="matrix profile to leave as it is")
    ap.add_argument("--no-backup", action="store_true")
    a = ap.parse_args()
    folder = os.path.join(os.environ.get("LOCALAPPDATA", ""), "HQPlayer", "hqp-remote-eq")
    files = sorted({f for pat in a.files for f in glob.glob(pat)})
    if not files:
        sys.exit("no files")
    if not os.path.isfile(os.path.join(folder, eqlab.MAIN)):
        eqlab.write_files(folder, {})
    for path in files:
        with open(path, encoding="utf-8", newline="") as f:
            old = f.read()
        new, n = eqlab.add_slots(old, folder, a.skip)
        if new != old:
            if not a.no_backup:
                shutil.copy2(path, path + ".bak")
            with open(path + ".new", "w", encoding="utf-8", newline="") as f:
                f.write(new)
            os.replace(path + ".new", path)
        print(f"  {os.path.basename(path)}: {n} matrix profiles with EQ slots")


if __name__ == "__main__":
    main()
