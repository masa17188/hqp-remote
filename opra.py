"""Headphone corrections from OPRA for HQP Remote.
Author: Marcus17 (Toronto) - https://github.com/masa17188 - License: MIT

OPRA (https://github.com/opra-project/OPRA) is an open directory of headphone EQs, started by Roon
Labs; its data (AutoEQ, oratory1990 and others) is licensed CC BY-SA 4.0. Nothing of it is part of
this software: the database is downloaded from the mirror that OPRA provides for free players when
the headphone list is opened for the first time, and asked for changes once a day after that. The
whole file is fetched, so nobody learns which headphones are looked up.

Standard library only.
"""
import gzip
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

URL = "https://opra.roonlabs.net/database_v1.jsonl"
MAX_AGE = 24 * 3600
KINDS = {"peak_dip": "PK", "low_shelf": "LS", "high_shelf": "HS"}


class Library:
    def __init__(self, folder: str):
        self.path, self.info = os.path.join(folder, "opra_cache.jsonl"), os.path.join(folder, "opra_cache.json")
        self.lock, self.items, self.eqs, self.busy, self.error = threading.Lock(), [], {}, False, ""

    def _meta(self) -> dict:
        try:
            with open(self.info, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _fetch(self) -> None:
        """Download if there is something new. An older copy stays in use when that fails."""
        old = self._meta() if os.path.exists(self.path) else {}
        rq = urllib.request.Request(URL, headers={"Accept-Encoding": "gzip", "User-Agent": "hqp-remote"})
        if old.get("etag"):
            rq.add_header("If-None-Match", old["etag"])
        try:
            with urllib.request.urlopen(rq, timeout=60) as r:
                raw, etag = r.read(), r.headers.get("ETag", "")
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
            items, eqs = self._parse(raw.decode("utf-8").splitlines())
            if len(eqs) < 100:
                raise ValueError("unexpected content")
            with open(self.path + ".tmp", "wb") as f:
                f.write(raw)
            for i in range(40):                    # Windows refuses while the file is being read
                try:
                    os.replace(self.path + ".tmp", self.path)
                    break
                except PermissionError:
                    if i == 39:
                        raise
                    time.sleep(0.05)
            old = {"etag": etag, "changed": time.time()}
            self.items, self.eqs = items, eqs
        except urllib.error.HTTPError as e:
            if e.code != 304:
                raise
        old["checked"] = time.time()
        with open(self.info, "w", encoding="utf-8") as f:
            json.dump(old, f)

    @staticmethod
    def _parse(lines) -> tuple:
        """([(search text, name, product id)], {eq id: entry})"""
        vendors, products, eqs, has = {}, {}, {}, set()
        for line in lines:
            if not line.strip():
                continue
            d = json.loads(line)
            v, k = d.get("data") or {}, d.get("type")
            if k == "vendor":
                vendors[d["id"]] = str(v.get("name", ""))
            elif k == "product":
                products[d["id"]] = v
            elif k == "eq" and v.get("type") == "parametric_eq":
                bands = []
                for b in (v.get("parameters") or {}).get("bands", []):
                    f, g, q = b.get("frequency"), b.get("gain_db"), b.get("q")
                    if b.get("type") not in KINDS or not all(isinstance(x, (int, float)) for x in (f, g, q)) \
                            or not (10 <= f <= 24000 and abs(g) <= 30 and 0.05 <= q <= 30):
                        bands = []
                        break                      # a kind of filter that is not supported: leave the entry out
                    bands.append([KINDS[b["type"]], f, g, q])
                if bands and len(bands) <= 20:
                    eqs[d["id"]] = {"id": d["id"], "product": v.get("product_id", ""), "author": str(v.get("author", "")),
                                    "details": str(v.get("details", "")), "link": str(v.get("link", "")), "bands": bands}
                    has.add(v.get("product_id"))
        items = []
        for pid, p in products.items():
            if pid in has:
                name = (vendors.get(p.get("vendor_id"), "") + " " + str(p.get("name", ""))).strip()
                items.append((_norm(name), name, pid))
        for e in eqs.values():
            p = products.get(e["product"], {})
            e["name"] = (vendors.get(p.get("vendor_id"), "") + " " + str(p.get("name", ""))).strip()
        return sorted(items, key=lambda x: (len(x[1]), x[1])), eqs

    def refresh(self, wait: bool = False) -> None:
        """Load the copy on disk, look for a newer one when it is a day old."""
        with self.lock:
            if not self.eqs and os.path.exists(self.path):
                try:
                    with open(self.path, encoding="utf-8") as f:
                        self.items, self.eqs = self._parse(f)
                except (OSError, ValueError, KeyError):
                    self.items, self.eqs = [], {}
            if self.busy or (self.eqs and time.time() - self._meta().get("checked", 0) < MAX_AGE):
                return
            self.busy, self.error = True, ""

        def run():
            try:
                self._fetch()
            except Exception as e:
                self.error = str(e)
            finally:
                self.busy = False
        t = threading.Thread(target=run, daemon=True)
        t.start()
        if wait:
            t.join(90)

    def search(self, text: str, limit: int = 30) -> list:
        """Headphones whose name has all the words, with their EQs."""
        words = _norm(text).split()
        if not words:
            return []
        squeezed = "".join(words)
        hit = [(n, p) for s, n, p in self.items if all(w in s for w in words) or (len(squeezed) > 2 and squeezed in s.replace(" ", ""))]
        by = {}
        for e in self.eqs.values():
            by.setdefault(e["product"], []).append(e)
        rank = lambda e: (e["author"] != "oratory1990", e["author"], e["details"])
        return [{"name": n, "eqs": [{k: e[k] for k in ("id", "author", "details")} for e in sorted(by[p], key=rank)]} for n, p in hit[:limit]]

    def state(self) -> dict:
        m = self._meta()
        return {"count": len(self.items), "eqs": len(self.eqs), "busy": self.busy, "error": self.error,
                "changed": m.get("changed", 0), "checked": m.get("checked", 0)}


# Chinese names of brands, so that they can be typed as people know them
ALIASES = {"天使吉米": "tanchjim", "水月雨": "moondrop", "森海塞尔": "sennheiser", "森海": "sennheiser", "拜亚动力": "beyerdynamic",
           "拜雅": "beyerdynamic", "海菲曼": "hifiman", "头领科技": "hifiman", "爱科技": "akg", "铁三角": "audio technica", "索尼": "sony",
           "歌德": "grado", "奥蒂兹": "audeze", "劲浪": "focal", "高斯": "koss", "舒尔": "shure", "飞傲": "fiio", "达音科": "dunu",
           "山灵": "shanling", "凯声": "cayin", "徕声": "letshuoer", "铄耳": "letshuoer", "兴戈": "simgot", "漫步者": "edifier",
           "苹果": "apple", "三星": "samsung", "华为": "huawei", "小米": "xiaomi", "天龙": "denon", "先锋": "pioneer", "飞利浦": "philips",
           "极致": "ultrasone", "威士顿": "westone", "威泽": "whizzer", "双木三林": "thieaudio", "声德": "sendy"}
_LINE = re.compile(r"filter\s*\d*\s*:?\s*on\s+([a-z]+)\s+fc\s+([\d.,]+)\s*(k?)hz(?:\s+gain\s+([-+\u2212]?[\d.,]+)\s*db)?(?:\s+q\s+([\d.,]+))?", re.I)
_TYPES = {"pk": "PK", "peq": "PK", "peak": "PK", "ls": "LS", "lsc": "LS", "lsq": "LS", "hs": "HS", "hsc": "HS", "hsq": "HS"}


def read_text(text: str):
    """The bands of an EQ in the text format of Equalizer APO, Peace, AutoEQ, squig.link and REW
    ("Filter 1: ON PK Fc 105 Hz Gain -2.0 dB Q 0.70"), or None. The preamp is not needed: headroom is
    calculated for the whole setting."""
    out, num = [], lambda s: float(s.replace(",", ".").replace("\u2212", "-"))
    for line in str(text)[:20000].splitlines():
        m = _LINE.search(line)
        if not m:
            continue
        t = _TYPES.get(m.group(1).lower())
        try:
            f = num(m.group(2)) * (1000 if m.group(3) else 1)
            g, q = num(m.group(4) or "0"), num(m.group(5) or "0.71")
        except ValueError:
            return None
        if not t or not (10 <= f <= 24000 and abs(g) <= 30 and 0.05 <= q <= 30):
            return None
        if g:
            out.append([t, f, g, q])
    return out if 1 <= len(out) <= 20 else None


def write_text(bands: list) -> str:
    n = lambda v: f"{v:.3f}".rstrip("0").rstrip(".")
    kind = {"PK": "PK", "LS": "LSC", "HS": "HSC"}
    return "\n".join(f"Filter {i}: ON {kind[t]} Fc {n(f)} Hz Gain {n(g)} dB Q {n(q)}" for i, (t, f, g, q) in enumerate(bands, 1))


def _norm(s: str) -> str:
    for zh, en in ALIASES.items():
        if zh in s:
            s = s.replace(zh, " " + en + " ")
    return re.sub(r"[^0-9a-z\u0080-\uffff]+", " ", s.lower()).strip()
