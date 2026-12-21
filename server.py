"""HQP Remote — a phone remote for switching HQPlayer Desktop profiles (Windows).

Runs a small web server on the HQPlayer PC. Open http://<PC-IP>:8765 on a phone
in the same Wi-Fi. Python standard library only (3.8+).

Author: Marcus17 (Toronto) - https://github.com/masa17188
License: MIT

Not affiliated with Signalyst. HQPlayer is a trademark of Signalyst.
"""
import collections
import ctypes
import hmac
import ipaddress
import json
import math
import os
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import quoteattr

VERSION = "1.0.1"
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(HERE, "config.json")
STATE_FILE = os.path.join(HERE, "last_profile.json")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULTS = {
    "port": 8765,            # web page port
    "pin": "",               # optional PIN; empty = no PIN
    "lan_only": True,        # refuse clients outside private/LAN addresses
    "hqplayer_exe": "",      # empty = auto-detect
    "settings_dir": "",      # empty = %LOCALAPPDATA%\\HQPlayer
    "control_port": 4321,    # HQPlayer control port
    "groups": [],            # empty = group automatically by the first part of the name
    "allow_power": True,     # show PC sleep / shutdown buttons
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_FILE, encoding="utf-8-sig") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"config.json ignored: {e}", file=sys.stderr)
    if not cfg["settings_dir"]:
        cfg["settings_dir"] = os.path.join(os.environ.get("LOCALAPPDATA", ""), "HQPlayer")
    return cfg


CFG = load_config()
HQP_LOCK = threading.Lock()
SWITCH_LOCK = threading.Lock()


# ---------------------------------------------------------------- HQPlayer control

_CONN = {"sock": None, "file": None, "used": 0.0}


def _idle_closer():
    """Don't hold HQPlayer's control connection open while nobody is using the page."""
    while True:
        time.sleep(2)
        with HQP_LOCK:
            if _CONN["sock"] is not None and time.time() - _CONN["used"] > 10:
                _drop_conn()


threading.Thread(target=_idle_closer, daemon=True).start()


def _drop_conn():
    for k in ("file", "sock"):
        try:
            if _CONN[k]:
                _CONN[k].close()
        except Exception:
            pass
        _CONN[k] = None


def hqp(cmd: str, timeout: float = 8.0) -> ET.Element:
    """Send one XML command to HQPlayer's control port and return the reply.

    Keeps one connection open: opening a new one costs ~0.4 s each time."""
    data = ('<?xml version="1.0" encoding="UTF-8"?>' + cmd + "\n").encode("utf-8")
    with HQP_LOCK:
        for attempt in (1, 2):
            fresh = _CONN["sock"] is None
            try:
                if fresh:
                    s = socket.create_connection(("127.0.0.1", int(CFG["control_port"])), timeout=timeout)
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    _CONN["sock"], _CONN["file"] = s, s.makefile("rb")
                _CONN["sock"].settimeout(timeout)
                _CONN["sock"].sendall(data)
                line = _CONN["file"].readline()
                if not line:
                    raise ConnectionError("HQPlayer closed the connection")
                _CONN["used"] = time.time()
                return ET.fromstring(line.decode("utf-8", "replace").strip())
            except Exception:
                _drop_conn()
                # Retry only a reused connection that went stale; a fresh connect that
                # fails means HQPlayer is not listening (and each try costs ~2 s on Windows).
                if attempt == 2 or fresh:
                    raise


def control_up() -> bool:
    try:
        hqp("<GetInfo/>", timeout=2)
        return True
    except Exception:
        return False


def _running_desktop_exe() -> str:
    """Path of a running HQPlayer*Desktop.exe, if any."""
    ps = ("Get-Process | Where-Object { $_.Name -like 'HQPlayer*Desktop' } | "
          "Select-Object -First 1 -ExpandProperty Path")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                           text=True, timeout=15, creationflags=NO_WINDOW)
        p = r.stdout.strip()
        return p if p and os.path.isfile(p) else ""
    except Exception:
        return ""


def find_exe() -> str:
    if CFG["hqplayer_exe"] and os.path.isfile(CFG["hqplayer_exe"]):
        return CFG["hqplayer_exe"]
    p = _running_desktop_exe()
    if p:
        return p
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        for v in ("6", "5", "4"):
            c = os.path.join(base, "Signalyst", f"HQPlayer {v} Desktop", f"HQPlayer{v}Desktop.exe")
            if os.path.isfile(c):
                return c
    return ""


EXE = find_exe()


def _image() -> str:
    return os.path.basename(EXE) if EXE else "HQPlayer6Desktop.exe"


def hqp_running() -> bool:
    return proc_running(_image())


class _PE32(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]


def proc_running(image: str) -> bool:
    """Like hqp_running() but without starting a child process: cheap enough to call every few seconds."""
    if os.name != "nt":
        return False
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PE32)]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    snap = k.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return False
    try:
        pe = _PE32()
        pe.dwSize = ctypes.sizeof(_PE32)
        ok = k.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if pe.szExeFile.lower() == image.lower():
                return True
            ok = k.Process32NextW(snap, ctypes.byref(pe))
        return False
    finally:
        k.CloseHandle(snap)


def uptime_s() -> float:
    try:
        k = ctypes.windll.kernel32
        k.GetTickCount64.restype = ctypes.c_uint64
        return k.GetTickCount64() / 1000.0
    except Exception:
        return 1e9


def wait_for(cond, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.5)
    return cond()


# ---------------------------------------------------------------- profiles

def cfgs_dir() -> str:
    return os.path.join(CFG["settings_dir"], "cfgs")


def _signature(path: str):
    """Fields that tell profiles apart (HQPlayer rewrites some others on save)."""
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return None
    keep = {"defaults": None, "engine": ("type",), "network": ("address", "device"),
            "matrix": ("enabled", "name")}
    parts = []
    for tag, attrs in keep.items():
        el = root.find(".//" + tag)
        if el is not None:
            items = el.attrib.items() if attrs is None else ((a, el.get(a)) for a in attrs)
            parts.append((tag, tuple(sorted(items))))
    return tuple(parts) or None


def guess_active(names, live_matrix: str = "") -> str:
    cur = _signature(os.path.join(CFG["settings_dir"], "settings.xml"))
    if not cur:
        return ""
    live_matrix = split_eq(live_matrix)[0]       # an EQ copy belongs to the same profile file
    if live_matrix:
        # settings.xml is only rewritten when HQPlayer exits, so a matrix profile
        # switched live is not in it yet: use the live one.
        cur = tuple((t, tuple(sorted(dict(a, name=live_matrix).items())) if t == "matrix" else a)
                    for t, a in cur)
    # Every step of a group switch (e.g. cross-feed strengths) belongs to the same profile file
    # as its first ("off") step.
    norm = {}
    for g in CFG["groups"]:
        st = group_steps(g)
        for s in st[1:]:
            norm[s["matrix"]] = st[0]["matrix"]
    cur = tuple((t, tuple(sorted((k, norm.get(v, v) if k == "name" else v) for k, v in a)))
                if t == "matrix" else (t, a) for t, a in cur)
    hits = [n for n in names if _signature(os.path.join(cfgs_dir(), n + ".xml")) == cur]
    return hits[0] if len(hits) == 1 else ""


def profile_names(ask_hqplayer: bool = True):
    if ask_hqplayer:
        try:
            return [i.get("name") for i in hqp("<ConfigurationList/>").findall("ConfigurationItem")]
        except Exception:
            pass
    d = cfgs_dir()
    return sorted(f[:-4] for f in os.listdir(d) if f.lower().endswith(".xml")) if os.path.isdir(d) else []


def load_last() -> str:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f).get("name", "")
    except Exception:
        return ""


def save_last(name: str) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"name": name}, f, ensure_ascii=False)


def describe_rate(mode: str, rate: int, state: str) -> dict:
    if rate <= 0 or state == "0":
        return {"kind": "idle"}
    if mode == "1" and rate >= 2822400:
        return {"kind": "dsd", "text": f"DSD{round(rate / 44100)}  ({rate / 1e6:.4g} MHz)"}
    return {"kind": "pcm", "text": f"PCM {rate / 1000:g} kHz"}


def _now_playing(stt: ET.Element) -> dict:
    """Track info from <Status/>. Metadata comes as a child element while playing."""
    a = stt.attrib
    out = {"clips": int(float(a.get("clips", "0") or 0)),
           "position": float(a.get("position", "0") or 0), "length": float(a.get("length", "0") or 0),
           "filter": a.get("active_filter", ""), "shaper": a.get("active_shaper", "")}
    for child in stt:
        m = child.attrib
        for k in ("artist", "album", "song", "title", "composer", "performer", "genre"):
            if m.get(k):
                out.setdefault(k, m[k])
        if m.get("samplerate"):
            sr = int(float(m["samplerate"]))
            bits = m.get("bits", "")
            out["input"] = (f"DSD{round(sr / 44100)}" if bits == "1" and sr >= 2822400
                            else f"{sr / 1000:g} kHz" + (f" / {bits} bit" if bits else ""))
    return out


def _settings_matrix() -> str:
    """Name of the matrix profile in settings.xml: what HQPlayer uses right after it starts."""
    try:
        with open(os.path.join(CFG["settings_dir"], "settings.xml"), "rb") as f:
            m = ET.fromstring(f.read()).find(".//matrix")
        return (m.get("name") or "") if m is not None else ""
    except Exception:
        return ""


def matrix_info():
    try:
        lst = [p.get("name") for p in hqp("<MatrixListProfiles/>").iter("MatrixProfile")]
        cur = hqp("<MatrixGetProfile/>").get("value", "")
    except Exception:
        return [], ""
    if not cur:
        # Right after a start HQPlayer reports no profile, but plays the one saved in settings.xml
        # (settings.xml is only rewritten when HQPlayer exits, so it still holds that one).
        s = _settings_matrix()
        cur = s if s in lst else ""
    return lst, cur


# ---------------------------------------------------------------- EQ presets
# An EQ preset is a copy of a matrix profile named "<base> +<id>" (made by make_eq.py), with
# the preset's IIR filters added after the base's convolution. One EQ choice is kept for all
# systems: whenever a base matrix is selected, its copy for that EQ is used if it exists.

EQ_SEP = " +"
EQ_FILE = os.path.join(HERE, "eq.json")


def eq_presets() -> list:
    lst = (CFG.get("eq") or {}).get("presets") or []
    return [p for p in lst if isinstance(p, dict) and "id" in p]


def split_eq(name: str):
    """'Room Std +warm' -> ('Room Std', 'warm'); names without a preset -> (name, '')."""
    if name and EQ_SEP in name:
        base, _, suf = name.rpartition(EQ_SEP)
        if suf and suf in {p["id"] for p in eq_presets()}:
            return base, suf
    return name or "", ""


def wanted_eq() -> str:
    d = _read_json(EQ_FILE, {})
    v = d.get("eq", "") if isinstance(d, dict) else ""
    return v if v in {p["id"] for p in eq_presets()} else ""


def _save_eq(pid: str) -> None:
    with _FILE_LOCK:
        _write_json(EQ_FILE, {"eq": pid})


def compose(base: str, mlist, pid=None) -> str:
    """The matrix profile to use for this base with the chosen EQ (the base itself when that
    system has no copy for it)."""
    pid = wanted_eq() if pid is None else pid
    return base + EQ_SEP + pid if pid and base + EQ_SEP + pid in mlist else base


def eq_state(mlist=None, cur: str = "") -> dict:
    w = wanted_eq()
    base, now = split_eq(cur)
    has_any = bool(mlist) and any(m.startswith(base + EQ_SEP) for m in mlist)
    out = []
    for p in eq_presets():
        if not p["id"]:
            ok, why = True, ""
        elif mlist is None or not base:
            ok, why = True, ""                 # HQPlayer is not running: nothing to check against
        elif base + EQ_SEP + p["id"] in mlist:
            ok, why = True, ""
        else:
            ok, why = False, ("base" if not has_any else "missing")
        out.append({"id": p["id"], "label": p.get("label", p["id"]), "hint": p.get("hint", ""),
                    "label_en": p.get("label_en", ""), "hint_en": p.get("hint_en", ""),
                    "ok": ok, "why": why})
    return {"wanted": w, "current": now, "presets": out, "down": mlist is None}


def set_eq(pid: str) -> dict:
    if pid not in {p["id"] for p in eq_presets()}:
        return {"ok": False, "error": "bad_request"}
    _save_eq(pid)
    try:
        mlist, cur = matrix_info()
    except Exception:
        mlist, cur = [], ""
    if not cur:
        return {"ok": True, "applied": False}
    target = compose(split_eq(cur)[0], mlist, pid)
    if target != cur:
        r = hqp(f"<MatrixSetProfile value={quoteattr(target)}/>", timeout=30)
        if r.get("result") != "OK":
            return {"ok": False, "error": "refused"}
    log(f"eq: {pid or 'off'} -> {target}")
    return {"ok": True, "applied": split_eq(target)[1] == pid, "now": target}


def _down_status(detail: str, running: bool) -> dict:
    names = profile_names(ask_hqplayer=False)    # HQPlayer is not answering: read the folder
    return {"ok": False, "error": "hqp_down", "detail": detail, "groups": CFG["groups"],
            "bridges": bridges(), "power": bool(CFG["allow_power"]), "can_start": bool(EXE),
            "profiles": names, "active": guess_active(names) or load_last(),
            "dac_wait": _DAC_WAIT["active"], "engine_error": _LAST_ENGINE_ERR[0],
            "toggles": {g["prefix"]: wanted_step(g) for g in CFG["groups"] if group_steps(g)},
            "eq": eq_state(None),
            "eq_switch": bool(eq_presets()),
            "pending": power_pending(), "sleep_failed": sleep_failed(),
            "starting": SWITCH_LOCK.locked(),
            # running but not answering: usually stuck on an error window (e.g. its DAC is off)
            "stuck": bool(EXE) and not _DAC_WAIT["active"] and not SWITCH_LOCK.locked() and running}


def status() -> dict:
    # HQPlayer not running at all: say so at once. Connecting to its closed port costs ~2 s
    # on Windows, and pages asking every few seconds would queue up behind each other.
    if EXE and not proc_running(_image()):
        return _down_status("HQPlayer is not running", False)
    try:
        st = hqp("<State/>").attrib
        lst = hqp("<ConfigurationList/>")
        info = hqp("<GetInfo/>").attrib
        stt = hqp('<Status subscribe="0"/>')
    except Exception as e:
        return _down_status(str(e), proc_running(_image()))
    names = [i.get("name") for i in lst.findall("ConfigurationItem")]
    raw_list, raw_cur = matrix_info()
    eq = eq_state(raw_list, raw_cur)
    # The page works with base matrix profiles; EQ copies are chosen with the EQ bar.
    mlist = [m for m in raw_list if not split_eq(m)[1]]
    mcur = split_eq(raw_cur)[0]
    now = _now_playing(stt)
    if BLIND["active"]:
        # a blind test must not show what is playing
        if BLIND["a"].startswith("eq:"):
            eq["current"] = BLIND["orig"][3:]
        elif BLIND["a"].startswith("dsp:"):
            now["filter"] = now["shaper"] = ""
        else:
            mcur = BLIND["orig"]
    rate = int(float(st.get("active_rate", "0") or 0))
    vol = float(st.get("volume", "0") or 0)
    if BLIND["active"] and BLIND.get("vol") is not None:
        vol = BLIND["vol"]            # the level-matched volume would give the answer away
    vr = hqp("<VolumeRange/>").attrib
    return {
        "ok": True,
        "state": {"0": "stopped", "1": "paused", "2": "playing"}.get(st.get("state", ""), "unknown"),
        "output": describe_rate(st.get("active_mode", ""), rate, st.get("state", "")),
        "volume": vol,
        "vol_min": float(vr.get("min", "-60") or -60), "vol_max": float(vr.get("max", "0") or 0),
        "muted": MUTE["on"],
        "now": now,
        "profiles": names,
        "active": lst.get("active") or guess_active(names, mcur) or load_last(),
        "matrix": {"list": mlist, "current": "" if BLIND["active"] else mcur},
        "eq": eq,
        "eq_switch": bool(eq_presets()),
        "blind": blind_state(),
        "groups": CFG["groups"],
        "bridges": bridges(),
        "power": bool(CFG["allow_power"]),
        "toggles": {g["prefix"]: wanted_step(g) for g in CFG["groups"] if group_steps(g)},
        "pending": power_pending(),
        "sleep_failed": sleep_failed(),
        "output_error": dict(_OUT, path=None, offset=None) if _OUT["state"] else None,
        "hqplayer": f'{info.get("product", "HQPlayer")} {info.get("engine", "")}'.strip(),
    }


# ---------------------------------------------------------------- output health (NAA bridges)
# With a network bridge HQPlayer starts even when the bridge or its DAC is missing, then keeps
# retrying every few seconds and connects by itself once it is back. Its log says why it fails;
# follow the log so the phone can show it.
_OUT = {"state": "", "name": "", "path": "", "offset": 0}


def _scan_output_log():
    path = _hqp_log()
    if not path:
        return
    size = os.path.getsize(path)
    if path != _OUT["path"] or size < _OUT["offset"]:
        _OUT.update(path=path, offset=max(0, size - 2_000_000), state="", name="")
    if size <= _OUT["offset"]:
        return
    with open(path, "rb") as f:
        f.seek(_OUT["offset"])
        data = f.read(min(size - _OUT["offset"], 8_000_000))
    cut = data.rfind(b"\n") + 1
    _OUT["offset"] += cut
    for line in data[:cut].decode("utf-8", "replace").splitlines():
        if "Control server allow remote control" in line or "Stoppping UPnP Renderer" in line:
            _OUT.update(state="", name="")                     # HQPlayer (re)started or quit
        elif "NAA output endpoint '" in line:
            _OUT["name"] = line.split("endpoint '", 1)[1].split("'", 1)[0]
        elif "NAA output adapter '" in line and "not found" in line:
            _OUT.update(state="bridge_missing", name=line.split("adapter '", 1)[1].split("'", 1)[0])
        elif "NAA output clNetEngine::Connect()" in line:
            _OUT["state"] = "dac_busy" if "busy" in line else "dac_off"
        elif "NAA output network format:" in line or "NAA output set sampling rate" in line:
            _OUT["state"] = ""                                 # connected


def _output_loop():
    while True:
        try:
            _scan_output_log()
        except Exception:
            pass
        time.sleep(3)


# ---------------------------------------------------------------- bridges (NAA) online check

_BRIDGES = {}


def _bridge_hosts():
    return sorted({g["naa"] for g in CFG["groups"] if isinstance(g, dict) and g.get("naa")})


def _check(host: str) -> bool:
    try:
        socket.create_connection((host, 43210), timeout=1.0).close()  # networkaudiod
        return True
    except Exception:
        return False


def _bridge_loop():
    while True:
        for h in _bridge_hosts():
            _BRIDGES[h] = _check(h)
        time.sleep(10)


def bridges() -> dict:
    return {h: _BRIDGES.get(h) for h in _bridge_hosts()}


def load_profile(name: str) -> dict:
    src = os.path.join(cfgs_dir(), name + ".xml")
    if not name or os.path.basename(src) != name + ".xml" or not os.path.isfile(src):
        return {"ok": False, "error": "no_profile"}
    try:
        ET.parse(src)
    except Exception:
        return {"ok": False, "error": "bad_profile"}
    if not SWITCH_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "busy"}
    try:
        # 1) Official command. HQPlayer 5+/6 accepts it only from Signalyst's own
        #    authenticated client, but try it: if it works, no restart is needed.
        try:
            r = hqp(f"<ConfigurationLoad value={quoteattr(name)}/>", timeout=30)
            if r.get("result") == "OK":
                save_last(name)
                return {"ok": True, "restarted": False}
        except Exception:
            pass
        # 2) Same as File > Import settings: close HQPlayer, put the profile in
        #    place as settings.xml, start HQPlayer again.
        if not EXE:
            return {"ok": False, "error": "no_exe"}
        dst = os.path.join(CFG["settings_dir"], "settings.xml")
        with HQP_LOCK:
            _drop_conn()
        if hqp_running():
            subprocess.run(["taskkill", "/IM", _image()], capture_output=True, creationflags=NO_WINDOW)
            if not wait_for(lambda: not hqp_running(), 15):
                subprocess.run(["taskkill", "/F", "/IM", _image()], capture_output=True,
                               creationflags=NO_WINDOW)
                if not wait_for(lambda: not hqp_running(), 10):
                    return {"ok": False, "error": "cannot_close"}
        if os.path.isfile(dst):
            shutil.copy2(dst, dst + ".remote-bak")
        shutil.copyfile(src, dst)
        save_last(name)
        err = launch_and_wait()
        if err:
            return {"ok": False, "error": err, "detail": _LAST_ENGINE_ERR[0]}
        apply_toggle_for(name)
        return {"ok": True, "restarted": True}
    finally:
        SWITCH_LOCK.release()


def _items(cmd: str, tag: str):
    return list(hqp(f"<{cmd}/>").iter(tag))


def options() -> dict:
    """Lists and current choices for the live playback settings.

    HQPlayer's <State/> and the Set* commands use list indexes, not the
    'value' codes stored in settings files."""
    st = hqp("<State/>").attrib
    # Not cached: HQPlayer's filter list can change (output mode, version), and a stale list
    # shows the wrong names.
    filters = [{"i": int(f.get("index")), "name": f.get("name")} for f in _items("GetFilters", "FiltersItem")]
    modes = [{"i": int(m.get("index")), "name": m.get("name"), "value": m.get("value")}
             for m in _items("GetModes", "ModesItem")]
    shapers = [{"i": int(s.get("index")), "name": s.get("name")} for s in _items("GetShapers", "ShapersItem")]
    rates = [{"i": int(r.get("index")), "rate": int(r.get("rate"))} for r in _items("GetRates", "RatesItem")]
    cur_mode = next((m for m in modes if str(m["i"]) == st.get("mode")), None)
    cur = {k: int(st.get(k, "0") or 0) for k in ("mode", "filter1x", "filterNx", "shaper", "rate")}
    hide = BLIND["active"] and BLIND["a"].startswith("dsp:")
    if hide:
        # a filter / modulator blind test must not show what is playing
        p = _combo_parse(BLIND["orig"])
        idx = lambda lst, n: next((x["i"] for x in lst if x["name"] == n), -1)
        if p:
            cur.update(filter1x=idx(filters, p[0]), filterNx=idx(filters, p[1]), shaper=idx(shapers, p[2]))
    return {
        "ok": True,
        "modes": modes,
        "filters": filters,
        "shapers": shapers,
        "rates": rates,
        "sdm": bool(cur_mode and cur_mode["value"] == "1"),
        "cur": cur,
        "combo": "" if hide else _combo_of(cur, filters, shapers),
    }


# A filter + modulator combination is written "dsp:<1x filter>|<Nx filter>|<modulator or noise shaper>",
# by name (HQPlayer's list indexes can change). It is switched live, without restarting HQPlayer.
def _combo_parse(item: str):
    if not item.startswith("dsp:"):
        return None
    p = item[4:].split("|")
    return p if len(p) == 3 and all(p) else None


def _combo_of(cur: dict, filters: list, shapers: list) -> str:
    name = lambda lst, i: next((x["name"] for x in lst if x["i"] == i), "")
    p = [name(filters, cur.get("filter1x")), name(filters, cur.get("filterNx")), name(shapers, cur.get("shaper"))]
    return "dsp:" + "|".join(p) if all(p) else ""


def set_combo(item: str) -> dict:
    """Set the 1x filter, Nx filter and modulator together. HQPlayer restarts its processing on
    every Set command, even to the same value, so every switch has the same short dropout."""
    p = _combo_parse(item)
    if not p:
        return {"ok": False, "error": "bad_request"}
    o = options()
    idx = lambda lst, n: next((x["i"] for x in lst if x["name"] == n), None)
    f1, fn, sh = idx(o["filters"], p[0]), idx(o["filters"], p[1]), idx(o["shapers"], p[2])
    if None in (f1, fn, sh):
        return {"ok": False, "error": "no_combo"}
    for cmd in (f'<SetFilter value="{fn}" value1x="{f1}"/>', f'<SetShaping value="{sh}"/>'):
        r = hqp(cmd, timeout=20)
        if r.get("result") != "OK":
            return {"ok": False, "error": "refused", "detail": (r.text or r.get("result") or "")}
    out = options()
    out["ok"] = True
    return out


def set_option(what: str, index: int) -> dict:
    if index < 0:
        return {"ok": False, "error": "bad_request"}
    st = hqp("<State/>").attrib
    if what == "mode":
        cmd = f'<SetMode value="{index}"/>'
    elif what == "shaper":
        cmd = f'<SetShaping value="{index}"/>'
    elif what == "rate":
        cmd = f'<SetRate value="{index}"/>'
    elif what in ("filter1x", "filterNx"):
        # SetFilter sets both at once: value = Nx (oversampling) filter, value1x = 1x filter.
        nx = index if what == "filterNx" else int(st.get("filterNx", "0"))
        one = index if what == "filter1x" else int(st.get("filter1x", "0"))
        cmd = f'<SetFilter value="{nx}" value1x="{one}"/>'
    else:
        return {"ok": False, "error": "bad_request"}
    r = hqp(cmd, timeout=20)
    if r.get("result") != "OK":
        return {"ok": False, "error": "refused", "detail": (r.text or r.get("result") or "")}
    out = options()
    out["ok"] = True
    return out


# ---------------------------------------------------------------- volume, matrix

MUTE = {"on": False, "before": None}


def volume(data: dict) -> dict:
    if "value" in data:
        vr = hqp("<VolumeRange/>").attrib
        lo, hi = float(vr.get("min", "-60")), float(vr.get("max", "0"))
        v = max(lo, min(hi, float(data["value"])))
        if BLIND["active"] and BLIND.get("vol") is not None:
            # EQ blind test: move the shown volume and the level-matched one together
            d = v - BLIND["vol"]
            BLIND["vol"] = v
            BLIND["vol_base"] += d
            item = BLIND["map"].get(BLIND["playing"], "")
            v = max(lo, min(hi, BLIND["vol_base"] + (_eq_comp(item) if item else 0)))
        hqp(f'<Volume value="{v:.1f}"/>')
        MUTE["on"] = False
    elif "mute" in data:
        if data["mute"] and not MUTE["on"]:
            MUTE["before"] = float(hqp("<State/>").get("volume", "0"))
            hqp("<VolumeMute/>")           # HQPlayer: sets volume to its minimum
            MUTE["on"] = True
        elif not data["mute"] and MUTE["on"]:
            if MUTE["before"] is not None:
                hqp(f'<Volume value="{MUTE["before"]:.1f}"/>')
            MUTE["on"] = False
    else:
        hqp("<VolumeUp/>" if float(data.get("delta", 0)) > 0 else "<VolumeDown/>")
        MUTE["on"] = False
    return {"ok": True}


def set_matrix(name: str) -> dict:
    """Switch the matrix profile. A base name gets the chosen EQ added when this system has
    that copy; a name that already carries an EQ ("<base> +warm") also becomes the EQ choice."""
    mlist, _ = matrix_info()
    if name not in mlist:
        return {"ok": False, "error": "no_matrix"}
    base, pid = split_eq(name)
    if pid:
        _save_eq(pid)
        target = name
    else:
        target = compose(base, mlist)
    r = hqp(f"<MatrixSetProfile value={quoteattr(target)}/>", timeout=30)
    if r.get("result") != "OK":
        return {"ok": False, "error": "refused"}
    return {"ok": True}


# ---------------------------------------------------------------- scenes

SCENES_FILE = os.path.join(HERE, "scenes.json")
SCHED_FILE = os.path.join(HERE, "schedules.json")
_FILE_LOCK = threading.Lock()


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def scenes() -> list:
    return _read_json(SCENES_FILE, [])


def save_scene(name: str) -> dict:
    name = name.strip()[:40]
    if not name:
        return {"ok": False, "error": "bad_request"}
    o = options()
    c = o["cur"]
    by = lambda lst, i: next((x["name"] for x in lst if x["i"] == i), "")
    st = status()
    sc = {
        "name": name,
        "profile": st.get("active", ""),
        "matrix": st.get("matrix", {}).get("current", ""),
        "eq": wanted_eq(),
        "mode": by(o["modes"], c["mode"]),
        "filter1x": by(o["filters"], c["filter1x"]),
        "filterNx": by(o["filters"], c["filterNx"]),
        "shaper": by(o["shapers"], c["shaper"]),
        "rate": next((r["rate"] for r in o["rates"] if r["i"] == c["rate"]), 0),
    }
    with _FILE_LOCK:
        lst = [s for s in scenes() if s.get("name") != name] + [sc]
        _write_json(SCENES_FILE, lst)
    return {"ok": True, "scenes": lst}


def delete_scene(name: str) -> dict:
    with _FILE_LOCK:
        lst = [s for s in scenes() if s.get("name") != name]
        _write_json(SCENES_FILE, lst)
    return {"ok": True, "scenes": lst}


def apply_scene(name: str) -> dict:
    sc = next((s for s in scenes() if s.get("name") == name), None)
    if not sc:
        return {"ok": False, "error": "no_scene"}
    restarted = False
    if sc.get("profile"):
        st = status()
        if st.get("active") != sc["profile"]:
            r = load_profile(sc["profile"])
            if not r.get("ok"):
                return r
            restarted = r.get("restarted", False)
    if "eq" in sc:                      # scenes saved before v1.6 have no EQ: leave it as it is
        if sc.get("matrix"):
            _save_eq(sc["eq"] if sc["eq"] in {p["id"] for p in eq_presets()} else "")
        else:
            set_eq(sc["eq"])
    if sc.get("matrix"):
        set_matrix(sc["matrix"])
    o = options()
    idx = lambda lst, n: next((x["i"] for x in lst if x["name"] == n), None)
    m = idx(o["modes"], sc.get("mode"))
    if m is not None and m != o["cur"]["mode"]:
        set_option("mode", m)
        o = options()
    f1, fn = idx(o["filters"], sc.get("filter1x")), idx(o["filters"], sc.get("filterNx"))
    if f1 is not None and fn is not None and (f1, fn) != (o["cur"]["filter1x"], o["cur"]["filterNx"]):
        hqp(f'<SetFilter value="{fn}" value1x="{f1}"/>', timeout=20)
    s = idx(o["shapers"], sc.get("shaper"))
    if s is not None and s != o["cur"]["shaper"]:
        set_option("shaper", s)
    r = next((x["i"] for x in o["rates"] if x["rate"] == sc.get("rate", 0)), None)
    if r is not None and r != o["cur"]["rate"]:
        set_option("rate", r)
    return {"ok": True, "restarted": restarted}


# ---------------------------------------------------------------- schedules

SCHED_KINDS = ("profile", "scene", "matrix", "volume", "stop", "hqp_start", "hqp_stop", "sleep", "shutdown")
WHEN_PLAYING = ("run", "skip", "wait")


def schedules() -> list:
    lst = _read_json(SCHED_FILE, [])
    for s in lst:                                   # files written by older versions
        s.setdefault("days", list(range(7)))
        if "when_playing" not in s:
            s["when_playing"] = "skip" if s.get("skip_playing") else "run"
    return lst


def save_schedules(lst) -> dict:
    clean = []
    for s in lst if isinstance(lst, list) else []:
        t = str(s.get("time", ""))
        if len(t) != 5 or t[2] != ":" or not (t[:2].isdigit() and t[3:].isdigit()) \
                or int(t[:2]) > 23 or int(t[3:]) > 59:
            continue
        kind = s.get("kind")
        if kind not in SCHED_KINDS:
            continue
        name = str(s.get("name", ""))[:120]
        if kind == "volume":
            try:
                name = f"{max(-100.0, min(0.0, float(name))):.1f}"
            except ValueError:
                continue
        days = sorted({int(d) for d in s.get("days", range(7)) if str(d).isdigit() and 0 <= int(d) <= 6})
        wp = s.get("when_playing")
        if wp not in WHEN_PLAYING:
            wp = "skip" if s.get("skip_playing") else "run"
        clean.append({"time": t, "kind": kind, "name": name, "enabled": bool(s.get("enabled", True)),
                      "days": days or list(range(7)), "when_playing": wp})
    clean.sort(key=lambda s: s["time"])
    with _FILE_LOCK:
        _write_json(SCHED_FILE, clean)
    return {"ok": True, "schedules": clean}


def run_action(kind: str, name: str) -> dict:
    if kind == "profile":
        return load_profile(name)
    if kind == "scene":
        return apply_scene(name)
    if kind == "matrix":
        return set_matrix(name)
    if kind == "volume":
        return volume({"value": float(name)})
    if kind == "stop":
        hqp("<Stop/>")
        return {"ok": True}
    if kind == "hqp_start":
        return hqp_app("start")
    if kind == "hqp_stop":
        return hqp_app("stop")
    if kind in ("sleep", "shutdown"):
        return power(kind)
    return {"ok": False, "error": "bad_request"}


def is_playing() -> bool:
    try:
        return hqp("<State/>", timeout=4).get("state") == "2"
    except Exception:
        return False


_KIND_TEXT = {"profile": ("切换配置", "Load profile"), "scene": ("应用场景", "Apply scene"),
              "matrix": ("切换卷积", "Switch convolution"), "volume": ("设定音量", "Set volume"),
              "stop": ("停止播放", "Stop playback"), "hqp_start": ("启动 HQPlayer", "Start HQPlayer"),
              "hqp_stop": ("关闭 HQPlayer", "Close HQPlayer"), "sleep": ("电脑睡眠", "PC sleep"),
              "shutdown": ("电脑关机", "PC shut down")}


_ERR_TEXT = {"busy": ("正在切换中", "busy switching"), "no_profile": ("没有这个配置", "no such profile"),
             "no_scene": ("没有这个场景", "no such scene"), "no_matrix": ("当前配置里没有这个卷积", "not in this profile"),
             "no_dac": ("解码器没开机", "the DAC is off"), "hqp_down": ("HQPlayer 没在运行", "HQPlayer is not running"),
             "cannot_close": ("HQPlayer 关不掉", "HQPlayer would not close"),
             "slow_start": ("HQPlayer 没能按时准备好", "HQPlayer was not ready in time"),
             "engine_failed": ("HQPlayer 的音频输出启动失败", "HQPlayer's audio output failed"),
             "power_off": ("电源控制已关闭", "power control is disabled")}


def _run_schedule(s: dict, note: str = "") -> None:
    try:
        r = run_action(s["kind"], s["name"])
        log(f"schedule {s}{note}: {r}")
        code = "" if r.get("ok") else str(r.get("error") or "?")
        detail = str(r.get("detail") or "")
    except Exception as e:
        log(f"schedule {s}{note} failed: {e}")
        code, detail = "?", str(e)
    if code:
        ezh, een = _ERR_TEXT.get(code, (detail or code, detail or code))
        zh, en = _KIND_TEXT.get(s["kind"], (s["kind"], s["kind"]))
        what = f'{s["time"]} {zh}' + (f'「{s["name"]}」' if s.get("name") else "")
        add_alert("schedule", f"定时任务没有成功：{what}（{ezh}）",
                  f'Timer failed: {s["time"]} {en}' + (f' "{s["name"]}"' if s.get("name") else "") + f" ({een})")


def _sched_loop():
    fired, waiting = set(), []          # waiting: [(schedule, give-up time)] for "wait until stopped"
    while True:
        now = time.localtime()
        key_now = time.strftime("%Y-%m-%d %H:%M", now)
        for i, s in enumerate(schedules()):
            if not s.get("enabled", True) or s.get("time") != time.strftime("%H:%M", now) \
                    or now.tm_wday not in s.get("days", range(7)):
                continue
            key = (key_now, i)
            if key in fired:
                continue
            fired.add(key)
            wp = s.get("when_playing", "run")
            if wp != "run" and is_playing():
                if wp == "skip":
                    log(f"schedule {s} skipped: playing")
                else:
                    waiting.append((s, time.time() + 6 * 3600))
                    log(f"schedule {s} waits until playback stops")
                continue
            _run_schedule(s)
        if waiting and not is_playing():
            for s, _ in waiting:
                _run_schedule(s, " (after playback)")
            waiting = []
        waiting = [(s, end) for s, end in waiting if time.time() < end]
        fired = {k for k in fired if k[0] == key_now}
        time.sleep(15)


# ---------------------------------------------------------------- matrix toggles (e.g. cross-feed)

TOGGLES_FILE = os.path.join(HERE, "toggles.json")


def toggles() -> dict:
    d = _read_json(TOGGLES_FILE, {})
    return d if isinstance(d, dict) else {}


def group_for(name: str):
    """The group a profile belongs to: the first one in config.json whose prefix matches."""
    for g in CFG["groups"]:
        if isinstance(g, dict) and g.get("prefix") and (name or "").startswith(g["prefix"]):
            return g
    return None


def group_steps(g) -> list:
    """A group's live switch as a list of steps [{"label", "matrix"}], the first one being "off".
    Config: "matrix_steps": {"label": ..., "steps": [...]}, or the older two-step
    "matrix_toggle": {"label": ..., "off": ..., "on": ...}."""
    if not isinstance(g, dict):
        return []
    ms = g.get("matrix_steps")
    if isinstance(ms, dict) and isinstance(ms.get("steps"), list):
        return [s for s in ms["steps"] if isinstance(s, dict) and s.get("matrix")]
    mt = g.get("matrix_toggle")
    if isinstance(mt, dict) and mt.get("off") and mt.get("on"):
        return [{"label": "Off", "matrix": mt["off"]}, {"label": "On", "matrix": mt["on"]}]
    return []


def wanted_step(g) -> str:
    """The step the user last chose for this group (toggles.json holds its matrix name;
    older versions stored true/false)."""
    steps = group_steps(g)
    if not steps:
        return ""
    v = toggles().get(g["prefix"])
    names = [s["matrix"] for s in steps]
    if isinstance(v, str) and v in names:
        return v
    if v is True:
        mt = g.get("matrix_toggle") or {}
        return mt.get("on") if mt.get("on") in names else ("HP Crossfeed" if "HP Crossfeed" in names else names[-1])
    return names[0]


def apply_toggle_for(name: str) -> None:
    """After a profile is loaded, put its group's switch (e.g. cross-feed strength) back as the user left it."""
    g = group_for(name)
    want = wanted_step(g) if g else ""
    try:
        mlist, cur = matrix_info()
        base = want if want and want in mlist else split_eq(cur)[0]
        if not base:
            return
        target = compose(base, mlist)          # and the chosen EQ, where this system has it
        if target != cur:
            r = hqp(f"<MatrixSetProfile value={quoteattr(target)}/>", timeout=30)
            log(f"restore {target}: {r.get('result')}")
    except Exception as e:
        log(f"restore {want} failed: {e}")


def set_toggle(prefix: str, matrix: str = "", on=None) -> dict:
    g = next((g for g in CFG["groups"] if isinstance(g, dict) and g.get("prefix") == prefix
              and group_steps(g)), None)
    if not g:
        return {"ok": False, "error": "bad_request"}
    names = [s["matrix"] for s in group_steps(g)]
    if not matrix and on is not None:                  # older pages send on: true/false
        matrix = names[-1] if on else names[0]
    if matrix not in names:
        return {"ok": False, "error": "bad_request"}
    d = toggles()
    d[prefix] = matrix
    with _FILE_LOCK:
        _write_json(TOGGLES_FILE, d)
    try:
        mlist, cur = matrix_info()
    except Exception:
        return {"ok": True, "applied": False}
    # Only switch now if the profile in use belongs to this group (other groups may have
    # matrix profiles with the same names).
    g_act = group_for(guess_active(profile_names(), split_eq(cur)[0]) or load_last())
    if matrix not in mlist or not g_act or g_act.get("prefix") != prefix:
        return {"ok": True, "applied": False}
    if cur != compose(matrix, mlist):
        r = set_matrix(matrix)
        if not r.get("ok"):
            return r
    return {"ok": True, "applied": True}

# ---------------------------------------------------------------- processing speed

def speed() -> dict:
    try:
        a = hqp('<Status subscribe="0"/>').attrib
        st = hqp("<State/>").attrib
    except Exception as e:
        return {"ok": False, "error": "hqp_down", "detail": str(e)}

    def num(k):
        try:
            return float(a.get(k, ""))
        except ValueError:
            return None
    return {"ok": True,
            "state": {"0": "stopped", "1": "paused", "2": "playing"}.get(st.get("state", ""), "unknown"),
            "speed": num("process_speed"), "fill": num("output_fill"), "clips": int(num("clips") or 0),
            "output": describe_rate(st.get("active_mode", ""), int(float(st.get("active_rate", "0") or 0)),
                                    st.get("state", ""))}


def log(msg: str):
    try:
        with open(os.path.join(HERE, "hqp-remote.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- start / stop HQPlayer

def hqp_app(action: str) -> dict:
    """Start HQPlayer with the settings it had last time, or close it."""
    if not SWITCH_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "busy"}
    try:
        if action == "start":
            if control_up():
                return {"ok": True, "already": True}
            if not EXE:
                return {"ok": False, "error": "no_exe"}
            if hqp_running():          # started but not answering (e.g. stuck on an error)
                close_hqp(force=True)
            err = launch_and_wait()
            if err:
                return {"ok": False, "error": err, "detail": _LAST_ENGINE_ERR[0]}
            log("hqplayer: started")
            apply_toggle_for(guess_active(profile_names()) or load_last())
            return {"ok": True}
        if action == "stop":
            _DAC_WAIT["active"] = False
            if not close_hqp():
                return {"ok": False, "error": "cannot_close"}
            log("hqplayer: stopped")
            return {"ok": True}
        if action == "cancel_wait":
            _DAC_WAIT["active"] = False
            return {"ok": True}
        return {"ok": False, "error": "bad_request"}
    finally:
        SWITCH_LOCK.release()


def close_hqp(force: bool = False) -> bool:
    with HQP_LOCK:
        _drop_conn()
    if not hqp_running():
        return True
    if not force:
        subprocess.run(["taskkill", "/IM", _image()], capture_output=True, creationflags=NO_WINDOW)
        if wait_for(lambda: not hqp_running(), 15):
            return True
    subprocess.run(["taskkill", "/F", "/IM", _image()], capture_output=True, creationflags=NO_WINDOW)
    return wait_for(lambda: not hqp_running(), 10)


# HQPlayer cannot start its audio engine when the USB DAC is switched off: it logs
# "createEngine(): ... ASIOInit(): ... No device is connected" and waits on an error.
# Then close it, wait until a new USB device appears (the DAC being switched on)
# and start HQPlayer again by itself.
_DAC_WAIT = {"active": False, "since": 0.0}
_LAST_ENGINE_ERR = [""]


def _hqp_log() -> str:
    d = CFG["settings_dir"]
    try:
        logs = [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith("desktop.log")]
    except OSError:
        return ""
    return max(logs, key=os.path.getmtime) if logs else ""


def _read_from(path: str, offset: int) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            return f.read(200000).decode("utf-8", "replace")
    except OSError:
        return ""


def usb_devices() -> set:
    try:
        r = subprocess.run(["pnputil", "/enum-devices", "/connected", "/bus", "USB"], capture_output=True,
                           text=True, errors="replace", timeout=20, creationflags=NO_WINDOW)
    except Exception:
        return set()
    out = set()
    for line in r.stdout.splitlines():
        if ":" in line:
            v = line.split(":", 1)[1].strip().upper()
            if v.startswith("USB\\"):
                out.add(v)
    return out


def show_hqp_window() -> bool:
    """Un-minimise HQPlayer's main window. Started from this background service, Windows
    may open it minimised in the taskbar, so it looks as if HQPlayer never started."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    pids = set()
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {_image()}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, creationflags=NO_WINDOW, timeout=10).stdout
        for line in out.splitlines():
            parts = line.strip().strip('"').split('","')
            if len(parts) > 1 and parts[1].isdigit():
                pids.add(int(parts[1]))
    except Exception:
        return False
    found = []

    def cb(h, _):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pids and u32.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            u32.GetWindowTextW(h, buf, 256)
            if buf.value.startswith("Signalyst HQPlayer"):
                found.append(h)
        return True
    u32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    for h in found:
        if u32.IsIconic(h):
            u32.ShowWindow(h, 9)          # SW_RESTORE
        u32.SetForegroundWindow(h)        # may be refused by Windows; the window is shown anyway
    return bool(found)


def launch_and_wait(timeout: float = 60) -> str:
    """Start HQPlayer and wait until its control port answers. Returns "" or an error code."""
    _LAST_ENGINE_ERR[0] = ""
    log_path = _hqp_log()
    offset = os.path.getsize(log_path) if log_path else 0
    si = None
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 1                # SW_SHOWNORMAL: open the window normally, not minimised
    subprocess.Popen([EXE], cwd=os.path.dirname(EXE), startupinfo=si,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    end = time.time() + timeout
    while time.time() < end:
        if control_up():
            for _ in range(5):            # the window appears a moment after the control port
                if show_hqp_window():
                    break
                time.sleep(1)
            return ""
        lp = log_path or _hqp_log()
        bad = [l for l in _read_from(lp, offset if lp == log_path else 0).splitlines()
               if "createEngine()" in l and "Initialize()" in l]  # audio engine failed (not e.g. the web UI port)
        if bad:
            _LAST_ENGINE_ERR[0] = bad[-1].split("createEngine():", 1)[-1].strip()[:200]
            close_hqp(force=True)
            if "ASIO" in bad[-1]:
                _start_dac_wait()
                return "no_dac"
            return "engine_failed"
        time.sleep(1)
    return "slow_start"


def _start_dac_wait():
    if _DAC_WAIT["active"]:
        return
    _DAC_WAIT.update(active=True, since=time.time())
    log("hqplayer: DAC not connected, waiting for it")
    threading.Thread(target=_dac_wait_loop, args=(usb_devices(),), daemon=True).start()


def _dac_wait_loop(before: set):
    end = time.time() + 15 * 60
    while _DAC_WAIT["active"] and time.time() < end:
        time.sleep(3)
        if control_up():          # started some other way
            break
        if usb_devices() - before:
            time.sleep(4)         # let the driver finish loading
            if not _DAC_WAIT["active"]:
                break
            _DAC_WAIT["active"] = False
            with SWITCH_LOCK:
                err = launch_and_wait()
            log(f"hqplayer: DAC appeared, started again: {err or 'ok'}")
            if not err:
                apply_toggle_for(guess_active(profile_names()) or load_last())
            return
    _DAC_WAIT["active"] = False


# ---------------------------------------------------------------- PC power

# One pending action at a time, run by _power_loop when its time comes, so the phone can
# show a countdown and cancel it. "stop" (stop playback) is the sleep timer's gentlest choice.
POWER = {"action": "", "at": 0.0}
POWER_ACTIONS = ("stop", "sleep", "shutdown", "restart")
POWER_DELAY = {"stop": 0, "sleep": 3, "shutdown": 15, "restart": 15}


# Sleep check: on "Modern Standby" PCs the sleep call sometimes does nothing. While the PC
# really sleeps this process is frozen, so a long gap between the 1-second ticks of
# _power_loop means it slept; no gap within 45 s means it did not.
SLEEP_CHECK = {"since": 0.0, "failed_at": 0.0}


def sleep_failed() -> bool:
    return bool(SLEEP_CHECK["failed_at"]) and time.time() - SLEEP_CHECK["failed_at"] < 300


def power_pending():
    if not POWER["action"]:
        return None
    return {"action": POWER["action"], "remaining": max(0, round(POWER["at"] - time.time()))}


def power(action: str, minutes=None) -> dict:
    if action == "cancel":
        POWER["action"] = ""
        subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=NO_WINDOW)
        log("power: cancelled")
        return {"ok": True}
    if action not in POWER_ACTIONS:
        return {"ok": False, "error": "bad_request"}
    if action != "stop" and not CFG["allow_power"]:
        return {"ok": False, "error": "power_off"}
    delay = POWER_DELAY[action]
    if minutes not in (None, ""):
        delay = max(1, min(600, int(float(minutes)))) * 60
    if delay == 0:
        _do_power(action)
    else:
        POWER.update(action=action, at=time.time() + delay)
    log(f"power: {action} in {delay} s")
    return {"ok": True, "pending": power_pending()}


def _do_power(action: str):
    try:
        hqp("<Stop/>", timeout=5)
    except Exception:
        pass
    if action == "stop":
        return
    if action == "sleep":
        ps = ("Add-Type -AssemblyName System.Windows.Forms; "
              "[System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)")
        SLEEP_CHECK.update(since=time.time(), failed_at=0.0)
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         creationflags=NO_WINDOW)
        return
    # Shut down / restart: close HQPlayer the normal way first, so it saves its settings
    # (a convolution switched from the phone is only written to disk when HQPlayer exits).
    _DAC_WAIT["active"] = False
    ok = close_hqp()
    log(f"power: HQPlayer closed before {action}: {ok}")
    subprocess.Popen(["shutdown", "/s" if action == "shutdown" else "/r", "/t", "0", "/c", "HQP Remote"],
                     creationflags=NO_WINDOW)


def _power_loop():
    last = time.time()
    while True:
        time.sleep(1)
        now = time.time()
        if SLEEP_CHECK["since"]:
            if now - last > 8:
                log(f"power: PC slept (about {now - last:.0f} s)")
                SLEEP_CHECK["since"] = 0.0
            elif now - SLEEP_CHECK["since"] > 45:
                log("power: PC did not go to sleep")
                SLEEP_CHECK.update(since=0.0, failed_at=now)
        last = now
        a = POWER["action"]
        if a and time.time() >= POWER["at"]:
            POWER["action"] = ""
            try:
                _do_power(a)
                log(f"power: {a} done")
            except Exception as e:
                log(f"power: {a} failed: {e}")


# ---------------------------------------------------------------- alerts for the phone app
# Things worth a phone notification. The Android app polls /api/alerts; each alert carries
# its text in Chinese and English, the app shows the one matching the phone's language.

ALERTS = collections.deque(maxlen=60)
_ALERT = {"seq": 0, "boot": str(int(time.time()))}
_ALERT_LOCK = threading.Lock()


def add_alert(kind: str, zh: str, en: str) -> None:
    with _ALERT_LOCK:
        _ALERT["seq"] += 1
        ALERTS.append({"id": _ALERT["seq"], "t": int(time.time()), "kind": kind, "zh": zh, "en": en})
    log(f"alert {kind}: {zh}")


def alerts_since(since: int, boot: str) -> dict:
    """since < 0: only tell the current position (a phone that just started listening)."""
    with _ALERT_LOCK:
        if since >= 0 and boot != _ALERT["boot"]:
            since = 0                            # this server restarted: its numbers start again
        items = [] if since < 0 else [a for a in ALERTS
                                      if a["id"] > since and time.time() - a["t"] < 1800]
        return {"ok": True, "boot": _ALERT["boot"], "last": _ALERT["seq"], "alerts": items}


_OUT_TEXT = {
    "bridge_missing": ("找不到网桥“{n}”：网桥没开机或断网了", 'Bridge "{n}" not found: it is off or off the network'),
    "dac_off": ("网桥“{n}”上的解码器没连上：解码器没开机，或 USB 线没插好",
                'The DAC on bridge "{n}" is not connected: it is off or its USB cable is loose'),
    "dac_busy": ("网桥“{n}”上的解码器正被别的程序占用（比如 Roon 或 DLNA）",
                 'The DAC on bridge "{n}" is in use by another program (e.g. Roon or DLNA)'),
}
_MON = {"track": None, "clips": 0, "clip_track": None, "slow": 0, "slow_track": None, "t_track": 0.0,
        "out_since": 0.0, "out_said": "", "dac_said": False, "skip": 0}


def _monitor_once():
    m = _MON
    if _DAC_WAIT["active"]:
        if not m["dac_said"]:
            m["dac_said"] = True
            add_alert("dac", "HQPlayer 在等解码器开机：打开解码器后会自动启动",
                      "HQPlayer is waiting for the DAC: switch it on and HQPlayer starts by itself")
    else:
        m["dac_said"] = False
    if not proc_running(_image()):
        m.update(track=None, slow=0, out_since=0.0, out_said="", skip=0)
        return
    # a network bridge or its DAC missing (HQPlayer's log; it retries by itself)
    if _OUT["state"] in _OUT_TEXT:
        key = _OUT["state"] + "|" + _OUT["name"]
        if not m["out_since"]:
            m["out_since"] = time.time()
        elif time.time() - m["out_since"] >= 20 and m["out_said"] != key:
            m["out_said"] = key
            zh, en = _OUT_TEXT[_OUT["state"]]
            add_alert("output", zh.replace("{n}", _OUT["name"] or "?"), en.replace("{n}", _OUT["name"] or "?"))
    else:
        m["out_since"], m["out_said"] = 0.0, ""
    if m["skip"]:                    # HQPlayer did not answer lately (starting, or stuck on an error)
        m["skip"] -= 1
        return
    try:
        st = hqp("<State/>", timeout=3)
        if st.get("state") != "2":
            m["slow"] = 0
            return
        stt = hqp('<Status subscribe="0"/>', timeout=3)
    except Exception:
        m["skip"] = 6
        return
    now = _now_playing(stt)
    track = (now.get("song") or now.get("title") or "", now.get("artist", ""), round(now.get("length", 0)))
    name = track[0] or "?"
    if track != m["track"]:
        m.update(track=track, slow=0, t_track=time.time())
    clips = now["clips"]
    if clips < m["clips"]:
        m["clips"] = 0                           # HQPlayer started counting again
    if clips > m["clips"]:
        if m["clip_track"] != track:
            m["clip_track"] = track
            add_alert("clip", f"削波 {clips} 次：{name}。音量或卷积增益偏高",
                      f"Clipping ({clips}x): {name}. Volume or convolution gain too high")
        m["clips"] = clips
    try:
        spd = float(stt.get("process_speed", "") or 0)
    except ValueError:
        spd = 0.0
    if time.time() - m["t_track"] > 20 and 0 < spd < 1.1:
        m["slow"] += 1
    else:
        m["slow"] = 0
    if m["slow"] >= 3 and m["slow_track"] != track:
        m["slow_track"] = track
        add_alert("slow", f"处理速度只有 {spd:.2f}× 实时，可能会断音：换更轻的滤波器或调制器（{name}）",
                  f"Processing speed only {spd:.2f}x realtime, the sound may drop out: "
                  f"use a lighter filter or modulator ({name})")


def _monitor_loop():
    while True:
        time.sleep(5)
        try:
            _monitor_once()
        except Exception as e:
            log(f"monitor: {e}")


# ---------------------------------------------------------------- A/B blind comparison
# The phone picks two matrix profiles (convolutions) A and B. Each round they are randomly
# named X and Y; the listener plays both and picks the one they like better, then sees what
# it was. The switch is always reloaded, even to the one already playing, so the short
# dropout of a switch gives nothing away.

BLIND = {"active": False, "a": "", "b": "", "orig": "", "map": {}, "picks": [], "heard": [], "playing": ""}
BLIND_FILE = os.path.join(HERE, "blind_results.json")


def _blind_round():
    x = random.choice([BLIND["a"], BLIND["b"]])
    BLIND.update(map={"X": x, "Y": BLIND["b"] if x == BLIND["a"] else BLIND["a"]}, heard=[], playing="")


def blind_p(k: int, n: int) -> float:
    """Chance of a split at least this one-sided if the listener only guessed (two-sided)."""
    if n <= 0:
        return 1.0
    k = max(k, n - k)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n)


def blind_state():
    if not BLIND["active"]:
        return None
    na = sum(1 for p in BLIND["picks"] if p == BLIND["a"])
    return {"a": BLIND["a"], "b": BLIND["b"], "round": len(BLIND["picks"]) + 1, "a_votes": na,
            "b_votes": len(BLIND["picks"]) - na, "heard": BLIND["heard"], "playing": BLIND["playing"]}


def blind_history() -> list:
    d = _read_json(BLIND_FILE, [])
    return d if isinstance(d, list) else []


# EQ presets in a comparison are written "eq:<id>" ("eq:" = off). Their headroom makes boosting
# presets quieter, and the louder one tends to win a blind test, so during an EQ blind test the
# HQPlayer volume is moved to make up for each preset's headroom; it is put back at the end.
def _eq_comp(item: str) -> float:
    p = next((p for p in eq_presets() if p["id"] == item[3:]), {})
    return -float(p.get("gain", 0) or 0) if p.get("process") else 0.0


def _blind_apply(item: str) -> dict:
    if item.startswith("dsp:"):
        r = set_combo(item)
        return {"ok": True} if r.get("ok") else r
    if not item.startswith("eq:"):
        return set_matrix(item)
    mlist, cur = matrix_info()
    target = compose(split_eq(cur)[0], mlist, item[3:])
    r = hqp(f"<MatrixSetProfile value={quoteattr(target)}/>", timeout=30)
    if r.get("result") != "OK":
        return {"ok": False, "error": "refused"}
    if BLIND.get("vol") is not None:
        v = BLIND["vol_base"] + _eq_comp(item)
        hqp(f'<Volume value="{v:.1f}"/>')
    return {"ok": True}


def blind(data: dict) -> dict:
    action = str(data.get("action", ""))
    if action == "start":
        a, b = str(data.get("a", "")), str(data.get("b", ""))
        mlist, cur = matrix_info()
        if a == b:
            return {"ok": False, "error": "bad_request"}
        if a.startswith("eq:") and b.startswith("eq:"):
            base = split_eq(cur)[0]
            ids = {p["id"] for p in eq_presets()}
            for it in (a, b):
                if it[3:] not in ids or (it[3:] and compose(base, mlist, it[3:]) == base):
                    return {"ok": False, "error": "bad_request"}
            orig = "eq:" + wanted_eq()
            try:
                vol = float(hqp("<State/>").get("volume", "0"))
                vmax = float(hqp("<VolumeRange/>").get("max", "0"))
                base_v = min(vol, vmax - max(_eq_comp(a), _eq_comp(b)))
            except Exception:
                vol = base_v = None
            if BLIND["active"] and BLIND.get("vol") is not None:
                vol = BLIND["vol"]
            BLIND.update(vol=vol, vol_base=base_v)
        elif a.startswith("dsp:") and b.startswith("dsp:"):
            o = options()
            names_f = {x["name"] for x in o["filters"]}
            names_s = {x["name"] for x in o["shapers"]}
            for it in (a, b):
                p = _combo_parse(it)
                if not p or p[0] not in names_f or p[1] not in names_f or p[2] not in names_s:
                    return {"ok": False, "error": "no_combo"}
            orig = BLIND["orig"] if BLIND["active"] else o["combo"]
            if not orig:
                return {"ok": False, "error": "hqp_down"}
            if BLIND["active"] and BLIND.get("vol") is not None:
                try:
                    hqp(f'<Volume value="{BLIND["vol"]:.1f}"/>')
                except Exception:
                    pass
            BLIND.update(vol=None, vol_base=None)
        elif a in mlist and b in mlist:
            orig = split_eq(cur)[0]
            if BLIND["active"] and BLIND.get("vol") is not None:
                try:
                    hqp(f'<Volume value="{BLIND["vol"]:.1f}"/>')
                except Exception:
                    pass
            BLIND.update(vol=None, vol_base=None)
        else:
            return {"ok": False, "error": "bad_request"}
        BLIND.update(active=True, a=a, b=b, orig=BLIND["orig"] if BLIND["active"] else orig, picks=[])
        _blind_round()
        log(f"blind: start {a} / {b}")
        return {"ok": True, "blind": blind_state()}
    if not BLIND["active"]:
        return {"ok": False, "error": "no_blind"}
    which = str(data.get("which", ""))
    if action == "play":
        if which not in ("X", "Y"):
            return {"ok": False, "error": "bad_request"}
        r = _blind_apply(BLIND["map"][which])
        if not r.get("ok"):
            return r
        BLIND["playing"] = which
        if which not in BLIND["heard"]:
            BLIND["heard"].append(which)
        return {"ok": True, "blind": blind_state()}
    if action == "vote":
        if which not in ("X", "Y"):
            return {"ok": False, "error": "bad_request"}
        if len(BLIND["heard"]) < 2:
            return {"ok": False, "error": "listen_both"}
        picked = BLIND["map"][which]
        BLIND["picks"].append(picked)
        reveal = {"picked": picked, "x": BLIND["map"]["X"], "y": BLIND["map"]["Y"]}
        _blind_round()
        return {"ok": True, "reveal": reveal, "blind": blind_state()}
    if action == "end":
        st = blind_state()
        n = len(BLIND["picks"])
        res = {"a": BLIND["a"], "b": BLIND["b"], "a_votes": st["a_votes"], "b_votes": st["b_votes"], "n": n,
               "p": round(blind_p(st["a_votes"], n), 4), "time": time.strftime("%Y-%m-%d %H:%M")}
        if n:
            with _FILE_LOCK:
                _write_json(BLIND_FILE, (blind_history() + [res])[-20:])
        keep = str(data.get("keep", ""))
        target = keep if keep in (BLIND["a"], BLIND["b"]) else BLIND["orig"]
        vol = BLIND.get("vol")
        BLIND.update(active=False, map={}, playing="", vol=None, vol_base=None)
        log(f"blind: end {res}, now {target}")
        try:
            if target.startswith("eq:"):
                set_eq(target[3:])
            elif target.startswith("dsp:"):
                set_combo(target)
            elif target:
                set_matrix(target)
            if vol is not None:
                hqp(f'<Volume value="{vol:.1f}"/>')
        except Exception:
            pass
        return {"ok": True, "result": res, "now": target}
    return {"ok": False, "error": "bad_request"}


# ---------------------------------------------------------------- ready after power-on
# What to do once the PC is up again: "phone" = when the Android app powered it on (the app
# calls /api/ready), "always" = after every boot, "off" = nothing. Starts HQPlayer with the
# chosen profile, or with the settings it had last time.

PREFS_FILE = os.path.join(HERE, "prefs.json")
READY_MODES = ("phone", "always", "off")


def prefs() -> dict:
    d = _read_json(PREFS_FILE, {})
    d = d if isinstance(d, dict) else {}
    if d.get("ready_mode") not in READY_MODES:
        d["ready_mode"] = "phone"
    if not isinstance(d.get("ready_profile"), str):
        d["ready_profile"] = ""
    return d


def save_prefs(data: dict) -> dict:
    d = prefs()
    if "ready_mode" in data:
        if data["ready_mode"] not in READY_MODES:
            return {"ok": False, "error": "bad_request"}
        d["ready_mode"] = data["ready_mode"]
    if "ready_profile" in data:
        n = str(data["ready_profile"] or "")
        if n and n not in profile_names():
            return {"ok": False, "error": "no_profile"}
        d["ready_profile"] = n
    with _FILE_LOCK:
        _write_json(PREFS_FILE, d)
    return {"ok": True, "prefs": d}


def ready(source: str) -> dict:
    p = prefs()
    if p["ready_mode"] == "off" or (source == "boot" and p["ready_mode"] != "always"):
        return {"ok": True, "action": "none"}
    if SWITCH_LOCK.locked() or _DAC_WAIT["active"]:
        return {"ok": True, "action": "busy"}
    if control_up():
        return {"ok": True, "action": "already"}
    name = p["ready_profile"] if p["ready_profile"] in profile_names() else ""

    def run():
        r = load_profile(name) if name else hqp_app("start")
        log(f"ready ({source}, {name or 'last settings'}): {r}")
        if not r.get("ok") and r.get("error") not in ("no_dac", "busy"):
            err = str(r.get("detail") or r.get("error") or "?")
            add_alert("ready", f"开机后没能启动 HQPlayer（{err}）", f"Could not start HQPlayer after power-on ({err})")

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "action": "starting", "profile": name}


def _boot_ready():
    """After a real boot (not a restart of this server): start HQPlayer if set to 'always'."""
    if uptime_s() > 600:
        return
    time.sleep(8)
    log(f"boot ready: {ready('boot')}")


# ---------------------------------------------------------------- web server

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/manifest.json": ("manifest.json", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/app.apk": ("HQPRemote.apk", "application/vnd.android.package-archive"),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "HQPRemote/" + VERSION

    def log_message(self, *a):
        pass

    def _send(self, code, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _client_ok(self) -> bool:
        if not CFG["lan_only"]:
            return True
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            if ip.version == 6 and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            return ip.is_private or ip.is_loopback or ip.is_link_local
        except ValueError:
            return False

    def _pin_ok(self) -> bool:
        pin = str(CFG["pin"] or "")
        return not pin or hmac.compare_digest(self.headers.get("X-PIN", ""), pin)

    def do_GET(self):
        if not self._client_ok():
            return self._send(403, b"forbidden", "text/plain")
        path = self.path.split("?")[0]
        if path == "/api/ping":  # quick "is the PC up" check for the Android app
            return self._json({"ok": True, "app": "hqp-remote", "version": VERSION})
        if path == "/api/status":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            return self._json(status())
        if path == "/api/options":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            try:
                return self._json(options())
            except Exception as e:
                return self._json({"ok": False, "error": "hqp_down", "detail": str(e)})
        if path == "/api/speed":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            return self._json(speed())
        if path == "/api/extras":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            return self._json({"ok": True, "scenes": scenes(), "schedules": schedules(), "prefs": prefs(),
                               "blind_history": blind_history()[-5:]})
        if path == "/api/alerts":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            q = parse_qs(urlsplit(self.path).query)
            try:
                since = int((q.get("since") or ["-1"])[0])
            except ValueError:
                since = -1
            return self._json(alerts_since(since, (q.get("boot") or [""])[0]))
        if path in STATIC and os.path.isfile(os.path.join(HERE, STATIC[path][0])):
            fn, ct = STATIC[path]
            with open(os.path.join(HERE, fn), "rb") as f:
                return self._send(200, f.read(), ct)
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if not self._client_ok():
            return self._send(403, b"forbidden", "text/plain")
        if not self._pin_ok():
            return self._json({"ok": False, "error": "pin"}, 401)
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self._json({"ok": False, "error": "bad_request"}, 400)
        n = min(int(self.headers.get("Content-Length", "0") or 0), 65536)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
            name = str(data.get("name", ""))
            routes = {
                "/api/load": lambda: load_profile(name),
                "/api/set": lambda: set_option(str(data.get("what", "")), int(data.get("index", -1))),
                "/api/volume": lambda: volume(data),
                "/api/matrix": lambda: set_matrix(name),
                "/api/scenes/save": lambda: save_scene(name),
                "/api/scenes/delete": lambda: delete_scene(name),
                "/api/scenes/apply": lambda: apply_scene(name),
                "/api/schedules": lambda: save_schedules(data.get("schedules")),
                "/api/power": lambda: power(str(data.get("action", "")), data.get("minutes")),
                "/api/toggle": lambda: set_toggle(str(data.get("prefix", "")), str(data.get("matrix", "")),
                                                  data.get("on")),
                "/api/hqp": lambda: hqp_app(str(data.get("action", ""))),
                "/api/blind": lambda: blind(data),
                "/api/prefs": lambda: save_prefs(data),
                "/api/ready": lambda: ready("phone"),
                "/api/eq": lambda: set_eq(str(data.get("id", ""))),
                "/api/combo": lambda: set_combo(name),
            }
            if self.path in routes:
                return self._json(routes[self.path]())
        except Exception as e:
            return self._json({"ok": False, "error": "server", "detail": str(e)}, 500)
        self._json({"ok": False, "error": "unknown"}, 404)


def main():
    port = int(CFG["port"])
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=_bridge_loop, daemon=True).start()
    threading.Thread(target=_sched_loop, daemon=True).start()
    threading.Thread(target=_power_loop, daemon=True).start()
    threading.Thread(target=_output_loop, daemon=True).start()
    threading.Thread(target=_monitor_loop, daemon=True).start()
    threading.Thread(target=_boot_ready, daemon=True).start()
    print(f"HQP Remote {VERSION} on port {port}; HQPlayer: {EXE or 'not found'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
