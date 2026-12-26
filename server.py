"""HQP Remote — a phone remote for switching HQPlayer Desktop profiles (Windows).

Runs a small web server on the HQPlayer PC. Open http://<PC-IP>:8765 on a phone
in the same Wi-Fi. Python standard library only (3.8+).

Author: Marcus17 (Toronto) - https://github.com/masa17188
License: MIT

Not affiliated with Signalyst. HQPlayer is a trademark of Signalyst.
"""
from __future__ import annotations

import importlib.util
import collections
import ctypes
import hmac
import html
import ipaddress
import json
import math
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import quoteattr

VERSION = "1.2.4"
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
    "cast_port": 18019,      # phone casting (DLNA), for the home network
    "vst_port": 8771,        # Analog Workshop, on this computer only
    "vst3_folder": "",       # empty = C:\\Program Files\\Common Files\\VST3
    "vst_roon": "",          # address of the Roon Server, only if it is not found by itself
    "groups": [],            # empty = group automatically by the first part of the name
    "eq_skip": [],           # matrix profiles that get no EQ (e.g. one for measurements)
    "eq_headphone": [],      # matrix profiles with a convolution that are for headphones all the same
    "allow_power": True,     # show PC sleep / shutdown buttons
    "roon": True,            # use the optional Roon extension when roon-ext is installed
    "roon_core": "",         # empty = find the Roon server; or "192.168.1.10:9330"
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


def _load(name: str):
    """name.py from this folder (the service runs with "python -I", which leaves it off the path)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


eqlab = _load("eqlab")
opra = _load("opra")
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


# While HQPlayer prepares a filter it answers nobody. Usually that takes a second, but some filters
# take minutes at DSD rates (poly-sinc-mp: 135 s). Its log tells when it starts and when it is done.
CALC = {"t0": 0.0, "filter": "", "asked": "", "asked_at": 0.0, "scan": 0.0}
CALC_WAIT = 3           # seconds before it is called slow
_SCAN_LOCK = threading.Lock()


class Calculating(Exception):
    pass


def calc_now() -> dict | None:
    """What HQPlayer is calculating and for how long, or None."""
    if time.time() - CALC["scan"] > 0.7:
        CALC["scan"] = time.time()
        try:
            _scan_output_log()
        except Exception:
            pass
    ago = time.time() - CALC["t0"]
    if not CALC["t0"] or not CALC_WAIT <= ago < 1200:
        return None
    name = CALC["asked"] if abs(CALC["t0"] - CALC["asked_at"]) < 6 else ""
    return {"name": name or CALC["filter"], "ago": round(ago), "before": slow_filters().get(name, 0)}


def _calc_line(line: str) -> None:
    """Follows the log (called for every new line)."""
    if " Oversampling: " in line:
        try:
            CALC.update(t0=time.mktime(time.strptime(line[2:21], "%Y/%m/%d %H:%M:%S")), filter=line.split("Oversampling: ", 1)[1].strip())
        except ValueError:
            pass
    elif CALC["t0"] and (" Playback engine ratio" in line or " Playback engine stopped" in line or "::Execute(): " in line
                         or "Control server allow remote control" in line):
        try:
            took = time.mktime(time.strptime(line[2:21], "%Y/%m/%d %H:%M:%S")) - CALC["t0"]
        except ValueError:
            took = 0
        name = CALC["asked"] if abs(CALC["t0"] - CALC["asked_at"]) < 6 else ""
        CALC["t0"] = 0.0
        if " Playback engine ratio" in line and took >= 10 and time.time() - time.mktime(time.strptime(line[2:21], "%Y/%m/%d %H:%M:%S")) < 120:
            log(f"filter: {name or CALC['filter']} took {took:.0f} s to calculate")
            if name:
                with _FILE_LOCK:
                    _write_json(SLOW_FILE, dict(slow_filters(), **{name: round(took)}))


def slow_filters() -> dict:
    """{filter name: seconds the last calculation took}"""
    d = _read_json(SLOW_FILE, {})
    return {"poly-sinc-mp": 135, **{str(k): int(v) for k, v in d.items() if isinstance(v, (int, float))}} if isinstance(d, dict) else {}


def dial(port, timeout):
    """Connect to HQPlayer on this PC. While HQPlayer is closed, Windows may pick HQPlayer's own port for our end:
    the connection would then reach itself, stay open and keep HQPlayer from starting. So choose the port first."""
    c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        c.bind(("127.0.0.1", 0))
        if c.getsockname()[1] == port:
            return dial(port, timeout)           # c is still open here, so the next one gets another port
        c.settimeout(timeout)
        c.connect(("127.0.0.1", port))
        c, ok = None, c
        return ok
    finally:
        if c:
            c.close()


def hqp(cmd: str, timeout: float = 8.0) -> ET.Element:
    """Send one XML command to HQPlayer's control port and return the reply.

    Keeps one connection open: opening a new one costs ~0.4 s each time."""
    if calc_now():
        raise Calculating("HQPlayer is calculating a filter")
    data = ('<?xml version="1.0" encoding="UTF-8"?>' + cmd + "\n").encode("utf-8")
    with HQP_LOCK:
        for attempt in (1, 2):
            fresh = _CONN["sock"] is None
            try:
                if fresh:
                    s = dial(int(CFG["control_port"]), timeout)
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    _CONN["sock"], _CONN["file"] = s, s.makefile("rb")
                _CONN["sock"].settimeout(timeout)
                _CONN["sock"].sendall(data)
                line = _CONN["file"].readline()
                if not line:
                    raise ConnectionError("HQPlayer closed the connection")
                _CONN["used"] = time.time()
                return ET.fromstring(line.decode("utf-8", "replace").strip())
            except Exception as e:
                _drop_conn()
                if isinstance(e, TimeoutError):
                    raise                      # it got the command: sending it again would only queue it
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


def proc_running(image: str) -> int:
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
                return pe.th32ProcessID
            ok = k.Process32NextW(snap, ctypes.byref(pe))
        return False
    finally:
        k.CloseHandle(snap)


class _THROTTLE(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_uint32), ("ControlMask", ctypes.c_uint32), ("StateMask", ctypes.c_uint32)]


# Windows runs background programs in a power-saving mode on the slow cores: DSD512 1.0x instead of 1.46x.
# While HQPlayer plays, that mode is switched off for it ("fast"). It is only a flag on the running process:
# given back when playback stops, gone when HQPlayer ends, and no system setting is changed.
_FULL = {"pid": 0, "on": None, "idle": 0.0}
# The "energy saving" switch (prefs "eco"): while the PC is locked, start in Windows' own mode and go to
# fast only when the processing speed asks for it. "need": combinations known to need the fast cores.
_ECO = {"key": None, "t0": 0.0, "v": [], "trying": False, "need": {}, "locked": None}
ECO_MIN, ECO_GAIN, ECO_KEEP = 1.2, 1.45, 12 * 3600    # speed wanted; fast / normal speed (measured); seconds
FULL_IDLE = 10.0                                      # seconds after the end of playback


def _set_throttle(pid: int, fast: bool) -> bool:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenProcess(0x0200, False, pid)                      # PROCESS_SET_INFORMATION
    if not h:
        return False
    t = _THROTTLE(1, 1 if fast else 0, 0)                      # control execution speed, never throttle / let Windows decide
    ok = bool(k.SetProcessInformation(h, 4, ctypes.byref(t), ctypes.sizeof(t)))
    k.CloseHandle(h)
    return ok


def pc_locked() -> bool:
    """Is the Windows session of this service locked? Unknown counts as not locked."""
    if os.name != "nt":
        return False
    try:
        w = ctypes.WinDLL("wtsapi32")
        w.WTSFreeMemory.argtypes = [ctypes.c_void_p]
        p, n = ctypes.c_void_p(), ctypes.c_uint32()
        if not w.WTSQuerySessionInformationW(None, ctypes.c_uint32(0xFFFFFFFF), 25, ctypes.byref(p), ctypes.byref(n)):
            return False
        try:
            return n.value >= 20 and ctypes.cast(p, ctypes.POINTER(ctypes.c_int32))[4] == 0
        finally:
            w.WTSFreeMemory(p)
    except Exception:
        return False


def _fast(pid: int, on: bool, why: str):
    if _FULL["on"] is on:
        return
    ok = _set_throttle(pid, on)
    _FULL["on"] = on                                           # also when it failed: not again every round
    _SPD["key"] = None                                         # speeds of the two states are not mixed
    log(f"cores: {'fast' if on else 'normal'} ({why}){'' if ok else ' FAILED'}")


def cores_step(pid: int, playing: bool, key: tuple = (), spd: float = 0.0, known=None):
    """Every round of the monitor. known: the noted speed of this combination on the fast cores, if there is one."""
    if os.name != "nt" or not CFG.get("full_speed", True):
        return
    now = time.time()
    if pid != _FULL["pid"]:                                    # HQPlayer started or ended: nothing is set on it
        _FULL.update(pid=pid, on=None, idle=0.0)
        _ECO.update(key=None, trying=False)
    if not pid:
        return
    if not playing:
        _ECO.update(key=None, trying=False)
        _FULL["idle"] = _FULL["idle"] or now
        if _FULL["on"] is None or now - _FULL["idle"] >= FULL_IDLE:
            _fast(pid, False, "not playing")
        return
    _FULL["idle"] = 0.0
    e = _ECO
    e["locked"] = pc_locked()
    if not prefs().get("eco") or not e["locked"]:
        e.update(key=None, trying=False)
        return _fast(pid, True, "playing")
    if key != e["key"]:                                        # a start, another combination, or just locked
        e.update(key=key, t0=now, v=[], trying=False)
        if now - e["need"].get(key, 0) < ECO_KEEP:
            return _fast(pid, True, "energy saving: needed before")
        if known and known < ECO_MIN * ECO_GAIN:
            return _fast(pid, True, f"energy saving: {known:.2f}x when fast, too little without")
        e["trying"] = True
        return _fast(pid, False, "energy saving: trying")
    if _FULL["on"] or now - e["t0"] < SPD_SETTLE or not (0 < spd < 90):
        return
    e["v"] = (e["v"] + [spd])[-4:]
    mid = sorted(e["v"])[len(e["v"]) // 2]
    if (len(e["v"]) >= 4 and mid < ECO_MIN) or (len(e["v"]) >= 2 and max(e["v"][-2:]) < 1.0):
        e["need"][key] = now
        e["trying"] = False
        _fast(pid, True, f"energy saving: only {mid:.2f}x")
    elif len(e["v"]) >= 4:
        e["trying"] = False                                    # enough; still watched every 5 s


def cores_state() -> dict:
    if os.name != "nt" or not CFG.get("full_speed", True):
        return None
    return {"fast": _FULL["on"] is True, "locked": bool(_ECO["locked"]), "trying": _ECO["trying"]}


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


_SIG = {}


def _signature(path: str):
    """_read_signature, kept until the file changes (there are many files, and the page asks often)."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    key = (s.st_mtime_ns, s.st_size)
    if _SIG.get(path, (0,))[0] != key:
        _SIG[path] = (key, _read_signature(path))
    return _SIG[path][1]


def _read_signature(path: str):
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
    n = _saved_as()
    if n and n in names:
        return n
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


SYSTEMS_FILE = os.path.join(HERE, "systems.json")
_SYSTEMS: dict = {}


def systems() -> dict:
    """recent: the profiles used last, newest first (the page shows it per system); kind: what the
    user said is connected, {prefix of the system: "speakers" or "headphones"}."""
    if not _SYSTEMS:
        d = _read_json(SYSTEMS_FILE, {})
        d = d if isinstance(d, dict) else {}
        _SYSTEMS.update(recent=[str(x) for x in d.get("recent", []) if x][:60], kind=dict(d.get("kind") or {}))
    return _SYSTEMS


def system_kind(name: str) -> str:
    """Speakers or headphones? A DAC cannot tell, and a convolution alone proves nothing: what the
    user said comes first, then "kind" in config.json. "" = not known."""
    own = [p for p in systems()["kind"] if name.startswith(p)]
    if own:
        return systems()["kind"][max(own, key=len)]
    return str((group_for(name) or {}).get("kind", ""))


def set_kind(data: dict) -> dict:
    p, k = str(data.get("prefix", ""))[:80], data.get("kind")
    if not p or k not in ("speakers", "headphones"):
        return {"ok": False, "error": "bad_request"}
    systems()["kind"][p] = k
    _write_json(SYSTEMS_FILE, systems())
    return eq_apply()                  # the headphone EQ is remembered separately for speakers


def save_last(name: str, saved_as: bool = False) -> None:
    if name and systems()["recent"][:1] != [name]:
        systems()["recent"] = ([name] + [n for n in systems()["recent"] if n != name])[:60]
        try:
            _write_json(SYSTEMS_FILE, systems())
        except OSError as e:
            log(f"systems: {e}")
    """saved_as: a profile made from what plays now. settings.xml still describes the old one until
    HQPlayer writes it when it exits, so until then this name counts."""
    d = {"name": name}
    if saved_as:
        d["as_of"] = os.path.getmtime(os.path.join(CFG["settings_dir"], "settings.xml"))
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


def _saved_as() -> str:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d["name"] if d.get("as_of") == os.path.getmtime(os.path.join(CFG["settings_dir"], "settings.xml")) else ""
    except Exception:
        return ""


def describe_rate(mode: str, rate: int, state: str) -> dict:
    if rate <= 0 or state == "0":
        return {"kind": "idle"}
    if mode == "1" and rate >= 2822400:
        return {"kind": "dsd", "text": f"DSD{round(_octave(rate))}  ({rate / 1e6:.4g} MHz)"}
    return {"kind": "pcm", "text": f"PCM {rate / 1000:g} kHz"}


def _now_playing(stt: ET.Element) -> dict:
    """Track info from <Status/>. Metadata comes as a child element while playing."""
    a = stt.attrib
    out = {"clips": int(float(a.get("clips", "0") or 0)),
           "speed": float(a.get("process_speed", "0") or 0), "apod": int(float(a.get("apod", "0") or 0)),
           "correction": a.get("correction") == "1",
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
            out["input_dsd"] = bits == "1" and sr >= 2822400
            out["input_rate"] = sr
            out["input"] = (f"DSD{round(_octave(sr))}" if bits == "1" and sr >= 2822400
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


# ---------------------------------------------------------------- tone EQ
# See eqlab.py. A matrix profile "Room" has slots ("Room +eq", "+mix", "+fx" ...) that read
# the files in EQ_DIR; choosing an EQ means writing the files and selecting the slot. One EQ
# setting is kept for all systems, in eq.json:
#   spec     the knobs, e.g. "tilt=1,ess=-2"        on       False = bypassed, knobs kept
#   match    make up for the loudness an EQ costs   applied  dB the volume was moved for that
#   presets  the user's own [{"id", "name", "spec"}]

EQ_SEP = eqlab.SEP
EQ_FILE = os.path.join(HERE, "eq.json")
EQ_DIR = os.path.join(CFG["settings_dir"], "hqp-remote-eq")
CONV_CACHE = os.path.join(HERE, "conv_cache.json")
EQ_LIVE = {"spec": None}              # what HQPlayer read last; None = not known
VOL_HOLD = {"v": None}                # the volume to come back to while a switch is muted
_EQ_LOCK = threading.RLock()


def eq_spec(v):
    """A setting in its one spelling; accepts the preset names of older versions. None = not valid."""
    v = str(v or "")
    return eqlab.LEGACY[v] if v in eqlab.LEGACY else eqlab.clean(v)


def eq_store() -> dict:
    d = _read_json(EQ_FILE, {})
    d = d if isinstance(d, dict) else {}
    own = [{"id": str(p["id"]), "name": str(p["name"])[:20], "spec": eq_spec(p.get("spec"))}
           for p in d.get("presets", []) if isinstance(p, dict) and p.get("id") and p.get("name")]
    spec = eq_spec(d.get("spec", d.get("eq", ""))) or ""
    return {"spec": spec, "last": spec or eq_spec(d.get("last", "")) or "", "on": bool(d.get("on", True)),
            "match": bool(d.get("match", True)), "applied": float(d.get("applied", 0) or 0),
            "presets": [p for p in own if p["spec"] is not None],
            "phones": {str(k): v for k, v in (d.get("phones") or {}).items() if isinstance(v, dict) and _phones_ok(v)},
            "recent": [v for v in d.get("recent") or [] if isinstance(v, dict) and _phones_ok(v)][:6],
            "mine": [v for v in d.get("mine") or [] if isinstance(v, dict) and _phones_ok(v)][:40]}


def _phones_ok(v: dict) -> bool:
    b = v.get("bands")
    return bool(isinstance(b, list) and b and v.get("id")
                and all(isinstance(x, list) and len(x) == 4 and x[0] in ("PK", "LS", "HS") for x in b))


def _save_store(**kw) -> dict:
    with _EQ_LOCK:
        d = dict(eq_store(), **kw)
        d["last"] = d["spec"] or d["last"]                # "EQ on" goes back to this one
        with _FILE_LOCK:
            _write_json(EQ_FILE, d)
        return d


def wanted_eq() -> str:
    d = eq_store()
    return d["spec"] if d["on"] else ""


def _save_eq(spec: str) -> None:
    """Remember a setting chosen as a whole (scene, comparison): "" = bypass, the knobs stay."""
    _save_store(**({"spec": spec, "on": True} if spec else {"on": False}))


def split_eq(name: str):
    """'Room Std +eq' -> ('Room Std', 'eq'); names that are no copy -> (name, '')."""
    if name and EQ_SEP in name:
        base, _, suf = name.rpartition(EQ_SEP)
        if suf in eqlab.SLOTS or suf in eqlab.LEGACY:
            return base, suf
    return name or "", ""


_SETX = {"key": None, "text": "", "info": {}}


def _base_info(base: str) -> dict:
    p = os.path.join(CFG["settings_dir"], "settings.xml")
    try:
        key = os.path.getmtime(p)
        if _SETX["key"] != key:
            with open(p, encoding="utf-8") as f:
                _SETX.update(text=f.read(), info={}, key=key)
            # volume limited to -3 dB: 2 dB of that can be used by the EQ and the effects, 1 dB is kept
            # for music that is mastered up to the very top
            m = re.search(r'\bvolume_limit="(-?[\d.]+)"', _SETX["text"])
            eqlab.SPARE["db"] = min(2.0, max(0.0, -float(m.group(1)) - 1.0)) if m else 0.0
    except OSError:
        return {"wavs": [], "crossfeed": False, "gain": 0.0}
    if base not in _SETX["info"]:
        _SETX["info"][base] = eqlab.base_info(_SETX["text"], base)
    return _SETX["info"][base]


def eq_speakers(base: str) -> bool:
    """What the user said; without that a room correction means speakers."""
    k = system_kind(load_last())
    return k == "speakers" if k else bool(_base_info(base)["wavs"]) and base not in CFG["eq_headphone"]


# The correction of the headphones belongs to the system, not to the taste: it stays with every tone
# setting, "natural" included, until it is switched off (or left out on one side of a comparison: "raw").
# Each group of profiles (each DAC) remembers its own headphones.
OPRA = opra.Library(HERE)


def _phone_group(base: str = None) -> str:
    """Speakers on the same DAC remember their own choice: what was chosen for headphones never
    reaches them by itself."""
    g = group_for(load_last())
    base = split_eq(_settings_matrix())[0] if base is None else base
    return (g["prefix"] if g else "*") + ("|speakers" if base and eq_speakers(base) else "")


def phones_for(base: str):
    """The chosen headphones. Speakers can have one too, for fun: nothing is chosen for them until the user does."""
    return eq_store()["phones"].get(_phone_group(base)) if base else None


def phones_state(base: str):
    p = phones_for(base)
    if not p:
        return None
    new = OPRA.eqs.get(p["id"])
    return dict({k: p.get(k, "") for k in ("id", "name", "author", "details", "link")}, on=bool(p.get("on", True)),
                boost=eqlab.boost(tuple(tuple(b) for b in p["bands"])),
                changed=bool(new and new["bands"] != p["bands"]))


def phones_cmd(data: dict) -> dict:
    """Search the library, choose headphones for the current system, switch the correction on or off."""
    if "q" in data:
        OPRA.refresh()
        q, st = str(data["q"])[:60], eq_store()
        short = lambda ps: [{k: p.get(k, "") for k in ("id", "name", "author", "details")} for p in ps]
        return {"ok": True, "found": OPRA.search(q), "lib": OPRA.state(), "mine": short(st["mine"]),
                "recent": short(p for p in st["recent"] if not p["id"].startswith("own:"))}
    if "text" in data:                         # an imported one, to edit it
        p = next((p for p in eq_store()["mine"] if p["id"] == str(data["text"])), None)
        return {"ok": True, "name": p["name"], "text": opra.write_text(p["bands"])} if p else {"ok": False, "error": "bad_request"}
    if BLIND["active"]:
        return {"ok": False, "error": "blind"}
    st, g = eq_store(), _phone_group()
    all_, recent, mine = st["phones"], st["recent"], st["mine"]
    if "import" in data:                       # an EQ made elsewhere, as text
        bands, name = opra.read_text(data["import"]), str(data.get("name", "")).strip()[:40]
        if not bands:
            return {"ok": False, "error": "bad_eq"}
        if not name:
            return {"ok": False, "error": "bad_request"}
        old = str(data.get("edit", ""))
        if old:                                # changed: everywhere it is used
            if not any(p["id"] == old for p in mine):
                return {"ok": False, "error": "bad_request"}
            new = {"name": name, "bands": bands, "details": str(len(bands))}
            mine, recent = ([dict(p, **new) if p["id"] == old else p for p in ps] for ps in (mine, recent))
            all_ = {k: dict(v, **new) if v["id"] == old else v for k, v in all_.items()}
            _save_store(phones=all_, recent=recent, mine=mine)
            return eq_apply() if g in all_ and all_[g]["id"] == old else {"ok": True}
        e = {"id": f"own:{int(time.time() * 1000)}", "name": name, "author": "", "details": str(len(bands)), "link": "", "bands": bands}
        mine = [e] + [p for p in mine if p["name"] != name]
        data = {"pick": e["id"]}
    if "forget" in data:
        pid = str(data["forget"])
        mine, recent = [p for p in mine if p["id"] != pid], [p for p in recent if p["id"] != pid]
        all_ = {k: v for k, v in all_.items() if v["id"] != pid}
    elif "pick" in data:
        pid = str(data["pick"])
        e = OPRA.eqs.get(pid) or next((p for p in mine + recent if p["id"] == pid), None)
        if not e:
            return {"ok": False, "error": "bad_request"}
        e = {k: e.get(k, "") for k in ("id", "name", "author", "details", "link", "bands")}
        all_[g] = dict(e, on=True)
        recent = ([e] + [p for p in recent if p["id"] != pid])[:6]
    elif "clear" in data:
        all_.pop(g, None)
    elif "on" in data and g in all_:
        all_[g]["on"] = bool(data["on"])
    else:
        return {"ok": False, "error": "bad_request"}
    _save_store(phones=all_, recent=recent, mine=mine)
    return eq_apply()


def eq_effective(base: str, spec: str) -> dict:
    """The setting as this system plays it, plus "+": the headphone correction, and "peak": the
    gain of the room correction (for the headroom). Virtual speakers and the clearer centre are meant
    for headphones and for speakers, but work with both."""
    d = eqlab.parse(spec) or {}
    p = phones_for(base)
    if p and p.get("on", True):
        if not d.get("raw"):
            d["+"] = [tuple(b) for b in p["bands"]]
    else:
        d.pop("raw", None)
    if d.get("es") and _base_info(base)["crossfeed"] and not d.get("vs"):
        d.pop("es")                    # cross-feed already mixes the channels
    try:
        i = _base_info(base)
        p = eqlab.conv_peak(i["wavs"], i["gain"], CONV_CACHE) if d else None
        if p:
            d["peak"] = p
    except Exception as e:             # a file that cannot be read: the full headroom
        log(f"eq headroom: {e}")
    return d


def conv_peaks() -> None:
    """Calculate the gain of new correction files in the background, for all matrix profiles."""
    old = None
    while True:
        try:
            _base_info("")
            if _SETX["key"] != old:
                old, names = _SETX["key"], [m.group(1) for m in eqlab._PROFILE.finditer(_SETX["text"])]
                for n in names:
                    if not split_eq(n)[1]:
                        i = _base_info(html.unescape(n))
                        eqlab.conv_peak(i["wavs"], 0.0, CONV_CACHE, True)
        except Exception as e:
            log(f"eq headroom: {e}")
        time.sleep(20)


def eq_target(base: str, mlist, spec: str, fx: bool = False):
    """(matrix profile, setting it will really have, the same as eqlab wants it). The base itself
    when it has no slots."""
    d = eq_effective(base, spec)
    s = eqlab.slot(d, _base_info(base)["crossfeed"], fx)
    if not s:
        return base, eqlab.fmt(d), d   # nothing to do, e.g. "raw": without the headphone correction
    for n in (s, s.replace("mono", "mix")) if s else ():
        if base + EQ_SEP + n in mlist:
            return base + EQ_SEP + n, eqlab.fmt(d), d
    return base, "", {}


def _eq_volume(d: dict):
    """Where the volume goes for this setting: (now, target, dB of it made up), or None."""
    st = eq_store()
    want = -eqlab.levels(d)["loud"] if st["match"] and d else 0.0
    if abs(want - st["applied"]) < 0.05:
        return None
    try:
        vr = hqp("<VolumeRange/>").attrib
        lo, hi = float(vr.get("min", "-60") or -60), float(vr.get("max", "0") or 0)
        now = (VOL_HOLD["v"] if VOL_HOLD["v"] is not None
               else MUTE["before"] if MUTE["on"] and MUTE["before"] is not None
               else float(hqp("<State/>").get("volume", "0") or 0))
    except Exception:
        return None
    plain = now - st["applied"]
    to = round(max(lo, min(hi, plain + want)), 1)
    return now, to, to - plain


def _set_vol(v: float) -> None:
    if VOL_HOLD["v"] is not None:
        VOL_HOLD["v"] = v
    elif MUTE["on"]:
        MUTE["before"] = v
    else:
        hqp(f'<Volume value="{v:.1f}"/>')


def _eq_files() -> None:
    """All files the slots refer to, for the setting in use."""
    base = split_eq(_settings_matrix())[0]
    d = eq_effective(base, wanted_eq())
    os.makedirs(EQ_DIR, exist_ok=True)                       # first time on this computer
    eqlab.write_fx(EQ_DIR, d)
    eqlab.write_files(EQ_DIR, d, False, bool(_base_info(base)["wavs"]))


def eq_go(base: str, spec: str, mlist) -> dict:
    """Select a base matrix profile with an EQ setting."""
    with _EQ_LOCK:
        fx = bool(BLIND["active"] and BLIND.get("fx"))
        target, eff, d = eq_target(base, mlist, spec, fx)
        if target != base:
            eqlab.write_files(EQ_DIR, d, fx, bool(_base_info(base)["wavs"]))
        v = None if BLIND["active"] else _eq_volume(d)        # a blind test keeps its own levels
        if v and v[1] < v[0]:
            _set_vol(v[1])
        r = hqp(f"<MatrixSetProfile value={quoteattr(target)}/>", timeout=30)
        ok = r.get("result") == "OK"
        if v and ok:
            if v[1] > v[0]:
                _set_vol(v[1])
            _save_store(applied=round(v[2], 2))
        elif v and v[1] < v[0]:
            _set_vol(v[0])
        if not ok:
            return {"ok": False, "error": "refused"}
        EQ_LIVE["spec"] = eff
        return {"ok": True, "now": target, "eq": eff}


def eq_state(mlist=None, cur: str = "") -> dict:
    st = eq_store()
    base, suf = split_eq(cur)
    down = mlist is None
    ok = down or base + EQ_SEP + "ieq" in mlist       # profiles set up before 1.1 lack this one
    live = "" if suf not in eqlab.SLOTS else wanted_eq() if EQ_LIVE["spec"] is None else EQ_LIVE["spec"]
    here = base or (split_eq(_settings_matrix())[0] if down else "")
    now = eq_effective(here, live)
    want = -eqlab.levels(now)["loud"] if now and suf and st["match"] else 0.0
    presets = [{"id": "natural", "label": "原声", "label_en": "Natural", "spec": ""}]
    presets += [{"id": i, "label": zh, "label_en": en, "spec": s} for i, zh, en, s in eqlab.BUILTIN]
    presets += [{"id": p["id"], "label": p["name"], "spec": p["spec"], "own": True} for p in st["presets"]]
    genres = [{"id": i, "label": zh, "label_en": en, "specs": list(s)} for i, zh, en, s in eqlab.GENRES]
    return {"spec": st["spec"], "last": st["last"], "on": st["on"], "match": st["match"], "live": live, "genres": genres,
            "short": round(max(0.0, want - st["applied"]), 1), "presets": presets, "ok": ok, "down": down,
            "skip": not ok and base in CFG["eq_skip"],       # left without EQ on purpose (measurements)
            "crossfeed": bool(base) and not down and _base_info(base)["crossfeed"],
            "speakers": bool(here) and eq_speakers(here), "conv": bool(here) and bool(_base_info(here)["wavs"]), "phones": phones_state(here)}


def set_eq(spec: str) -> dict:
    """Use a setting as a whole ("" = bypass) and remember it."""
    s = eq_spec(spec)
    if s is None:
        return {"ok": False, "error": "bad_request"}
    _save_eq(s)
    return eq_apply()


def eq_apply() -> dict:
    mlist, cur = matrix_info()
    if not cur:
        return {"ok": True, "applied": False}
    want = wanted_eq()
    r = eq_go(split_eq(cur)[0], want, mlist)
    if r.get("ok"):
        log(f"eq: {want or 'off'} -> {r['now']}")
        r["applied"] = bool(r["eq"]) or not want
    return r


def eq_cmd(data: dict) -> dict:
    """The page's EQ panel."""
    if BLIND["active"]:
        return {"ok": False, "error": "blind"}
    if "save" in data:
        name, spec = str(data["save"]).strip()[:20], eq_spec(data.get("spec"))
        if not name or not spec:
            return {"ok": False, "error": "bad_request"}
        own = [p for p in eq_store()["presets"] if p["name"] != name][:29]
        _save_store(presets=own + [{"id": f"u{int(time.time() * 1000)}", "name": name, "spec": spec}])
        return {"ok": True}
    if "rename" in data or "delete" in data:
        pid, own = str(data.get("rename", data.get("delete"))), eq_store()["presets"]
        if "delete" in data:
            own = [p for p in own if p["id"] != pid]
        else:
            name = str(data.get("name", "")).strip()[:20]
            if not name:
                return {"ok": False, "error": "bad_request"}
            own = [dict(p, name=name) if p["id"] == pid else p for p in own]
        _save_store(presets=own)
        return {"ok": True}
    kw = {}
    if "spec" in data or "id" in data:
        s = eq_spec(data.get("spec", data.get("id")))
        if s is None:
            return {"ok": False, "error": "bad_request"}
        kw = {"spec": s, "on": True}
    for k in ("on", "match"):
        if k in data:
            kw[k] = bool(data[k])
    if kw.get("on") and "spec" not in kw:
        st = eq_store()
        if not st["last"]:
            return {"ok": False, "error": "bad_request"}      # nothing chosen yet
        kw["spec"] = st["spec"] or st["last"]
    if not kw:
        return {"ok": False, "error": "bad_request"}
    _save_store(**kw)
    return eq_apply()


def eq_curve(spec: str) -> dict:
    d = eqlab.parse(spec)
    if d is None:
        return {"ok": False, "error": "bad_request"}
    conv = None
    try:
        base = split_eq(matrix_info()[1])[0]
        d = eq_effective(base, spec)
        conv = eqlab.conv_curve(_base_info(base)["wavs"], CONV_CACHE) if base else None
    except Exception as e:
        log(f"eq curve: {e}")
    return dict(eqlab.curve(d, conv), ok=True)


def _eq_missing(files) -> bool:
    """Is there anything to add? True as well if a file cannot be read: the real run reports it."""
    for f in files:
        try:
            with open(f, encoding="utf-8", newline="") as h:
                old = h.read()
            if eqlab.add_slots(old, EQ_DIR, CFG["eq_skip"])[0] != old:
                return True
        except Exception:
            return True
    return False


def eq_install() -> dict:
    """Give every matrix profile its EQ slots: in all saved profiles and in the current settings.
    Everything is copied to a backup folder first; HQPlayer is closed and started again."""
    if BLIND["active"] or is_playing():
        return {"ok": False, "error": "playing"}
    if not SWITCH_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "busy"}
    try:
        home, running = CFG["settings_dir"], hqp_running()
        files = [os.path.join(cfgs_dir(), f) for f in sorted(os.listdir(cfgs_dir())) if f.lower().endswith(".xml")] \
            if os.path.isdir(cfgs_dir()) else []
        files.append(os.path.join(home, "settings.xml"))
        mlist, cur = matrix_info() if running else ([], "")
        base = split_eq(cur)[0]
        if (not base or base in CFG["eq_skip"] or base + EQ_SEP + "ieq" in mlist) and not _eq_missing(files):
            return {"ok": True, "files": 0, "already": True} if base or not running else {"ok": False, "error": "eq_cant"}   # nothing to do: no backup, no restart
        if running and not _eq_missing(files):
            return {"ok": False, "error": "eq_cant"}                 # its matrix is not plain stereo
        if running and not close_hqp():
            return {"ok": False, "error": "cannot_close"}
        bk = os.path.join(home, time.strftime("backup-eq-%Y%m%d-%H%M%S"))
        os.makedirs(os.path.join(bk, "cfgs"))
        _eq_files()
        done, bad = 0, []
        for f in files:
            sub = "cfgs" if os.path.dirname(f) == cfgs_dir() else ""
            try:
                shutil.copy2(f, os.path.join(bk, sub, os.path.basename(f)))
                with open(f, encoding="utf-8", newline="") as h:
                    old = h.read()
                new, n = eqlab.add_slots(old, EQ_DIR, CFG["eq_skip"])
                if new != old:
                    with open(f + ".new", "w", encoding="utf-8", newline="") as h:
                        h.write(new)
                    eqlab.replace(f + ".new", f)
                done += bool(n)
            except Exception as e:
                bad.append(os.path.basename(f))
                log(f"eq slots: {f}: {e}")
        log(f"eq slots: {done} of {len(files)} files, backup {bk}")
        if running:
            err = launch_and_wait()
            if err:
                return {"ok": False, "error": err, "detail": _LAST_ENGINE_ERR[0]}
            apply_toggle_for(guess_active(profile_names()) or load_last())
            mlist, cur = matrix_info()
            base = split_eq(cur)[0]
            if base not in CFG["eq_skip"] and base + EQ_SEP + "ieq" not in mlist:
                return {"ok": False, "error": "eq_cant", "files": done, "backup": bk}
        return {"ok": True, "files": done, "failed": bad, "backup": bk}
    finally:
        SWITCH_LOCK.release()


def _down_status(detail: str, running: bool) -> dict:
    names = profile_names(ask_hqplayer=False)    # HQPlayer is not answering: read the folder
    return {"ok": False, "error": "hqp_down", "detail": detail, "groups": CFG["groups"], "systems": systems(),
            "bridges": bridges(), "power": bool(CFG["allow_power"]), "can_start": bool(EXE),
            "profiles": names, "active": guess_active(names) or load_last(),
            "dac_wait": _DAC_WAIT["active"], "engine_error": _LAST_ENGINE_ERR[0],
            "toggles": {g["prefix"]: wanted_step(g) for g in CFG["groups"] if group_steps(g)},
            "eq": eq_state(None), "vst": vst_brief(), "cast": cast_brief(),
            "pending": power_pending(), "sleep_failed": sleep_failed(),
            "starting": SWITCH_LOCK.locked(),
            # running but not answering: usually stuck on an error window (e.g. its DAC is off)
            "stuck": bool(EXE) and not _DAC_WAIT["active"] and not SWITCH_LOCK.locked() and running}


def status() -> dict:
    # HQPlayer not running at all: say so at once. Connecting to its closed port costs ~2 s
    # on Windows, and pages asking every few seconds would queue up behind each other.
    if EXE and not proc_running(_image()):
        CALC["t0"] = 0.0
        return _down_status("HQPlayer is not running", False)
    c = calc_now()
    if c:
        return {"ok": False, "error": "calc", "calc": c}
    try:
        st = hqp("<State/>").attrib
        lst = hqp("<ConfigurationList/>")
        info = hqp("<GetInfo/>").attrib
        stt = hqp('<Status subscribe="0"/>')
    except Exception as e:
        c = calc_now()
        if c:
            return {"ok": False, "error": "calc", "calc": c}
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
            eq["live"] = BLIND["orig"][3:]
            eq["short"] = 0
        elif BLIND["a"].startswith("dsp:"):
            now["filter"] = now["shaper"] = ""
            st["active_rate"] = "-1"           # the output format would give the answer away
        else:
            mcur = BLIND["orig"]
    rate = int(float(st.get("active_rate", "0") or 0))
    vol = float(st.get("volume", "0") or 0)
    if BLIND.get("gap_vol") is not None:
        vol = BLIND["gap_vol"]        # muted for an equal gap while switching
    if BLIND["active"] and BLIND.get("vol") is not None:
        vol = BLIND["vol"]            # the level-matched volume would give the answer away
    vr = hqp("<VolumeRange/>").attrib
    active = lst.get("active") or guess_active(names, mcur) or load_last()
    _note_volume(active, vol)
    try:
        chain = None if BLIND["active"] else signal_chain(st, now, mcur, active)
    except Calculating:
        raise
    except Exception as e:
        chain = None
        log(f"signal chain: {type(e).__name__}: {e}")
    if BLIND["active"]:
        now.update(speed=0, apod=0)
    return {
        "ok": True,
        "chain": chain,
        "state": {"0": "stopped", "1": "paused", "2": "playing"}.get(st.get("state", ""), "unknown"),
        "output": ({"kind": "blind"} if rate < 0 else describe_rate(st.get("active_mode", ""), rate, st.get("state", ""))),
        "volume": vol,
        "vol_min": float(vr.get("min", "-60") or -60), "vol_max": float(vr.get("max", "0") or 0),
        "muted": MUTE["on"],
        "now": now,
        "profiles": names,
        "active": active,
        "matrix": {"list": mlist, "current": "" if BLIND["active"] else mcur},
        "eq": eq,
        "blind": blind_state(),
        "roon": roon_state(),
        "phone": phone_now(stt, now),
        "switching": ({"to": SWITCHING["to"], "dur": round(SWITCHING["dur"], 2), "ago": round(time.time() - SWITCHING["t0"], 2)}
                      if SWITCHING["to"] else None),
        "auto": {"step": AUTO["step"], "of": AUTO["of"]} if AUTO["on"] else None,
        "groups": CFG["groups"],
        "systems": systems(),
        "bridges": bridges(),
        "power": bool(CFG["allow_power"]), "vst": vst_brief(), "cast": cast_brief(),
        "toggles": {g["prefix"]: wanted_step(g) for g in CFG["groups"] if group_steps(g)},
        "pending": power_pending(),
        "sleep_failed": sleep_failed(),
        "speeds_n": _SPD["n"],
        "cores": cores_state(),
        "output_error": {"state": _OUT["state"], "name": _OUT["name"]} if _OUT["state"] else None,
        "play_wait": play_wait_left(),
        "hqplayer": f'{info.get("product", "HQPlayer")} {info.get("engine", "")}'.strip(),
    }


# ---------------------------------------------------------------- output health (NAA bridges)
# With a network bridge HQPlayer starts even when the bridge or its DAC is missing, then keeps
# retrying every few seconds and connects by itself once it is back. Its log says why it fails;
# follow the log so the phone can show it.
_OUT = {"state": "", "name": "", "path": "", "offset": 0, "oks": 0, "miss": 0, "broke": 0.0}
# oks: times it got connected; broke: when playing broke off because the DAC took no more data


def _scan_output_log():
    with _SCAN_LOCK:
        _scan_new_lines()


def _scan_new_lines():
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
        _calc_line(line)
        if "Control server allow remote control" in line or "Stoppping UPnP Renderer" in line:
            _OUT.update(state="", name="")                     # HQPlayer (re)started or quit
        elif "NAA output endpoint '" in line:
            _OUT["name"] = line.split("endpoint '", 1)[1].split("'", 1)[0]
        elif "NAA output adapter '" in line and "not found" in line:
            _OUT["miss"] += 1
            if _OUT["state"] != "dac_off" or _OUT["miss"] >= 3:       # one search now and then gets no answer
                _OUT.update(state="bridge_missing", name=line.split("adapter '", 1)[1].split("'", 1)[0])
        elif "push to FIFO failed" in line:
            try:                                               # the line's own time: old lines are read too
                _OUT["broke"] = time.mktime(time.strptime(line[2:21], "%Y/%m/%d %H:%M:%S"))
            except ValueError:
                pass
        elif "NAA output clNetEngine::Connect()" in line:
            _OUT.update(state="dac_busy" if "busy" in line else "dac_off", miss=0)
        elif "NAA output network format:" in line or "NAA output set sampling rate" in line:
            _OUT["state"] = ""                                 # connected
            _OUT["oks"] += 1


# Play was pressed while the DAC is off (many switch themselves off after a while without music).
# Roon would start the track over and over with nothing to be heard, so it is paused, and goes on
# by itself when HQPlayer gets the DAC back within PLAY_WAIT seconds.
PLAY_WAIT = 300
_PW = {"until": 0.0, "oks": 0, "zone": "", "title": "", "pos": 0.0, "bad": 0, "good": ("", 0.0, 0.0), "hold": 0.0, "lock": threading.Lock()}


def play_wait_left():
    left = _PW["until"] - time.time()
    return round(left) if left > 0 else None


def _pw_start(z: dict, title: str = "", pos: float = 0.0):
    _PW.update(until=time.time() + PLAY_WAIT, oks=_OUT["oks"], zone=z["id"], title=title, pos=pos, bad=0)
    log(f"play: waiting for the DAC ({_OUT['state']})")


def _pw_stop(why: str):
    if _PW["until"]:
        _PW["until"] = 0.0
        log(f"play: no longer waiting for the DAC ({why})")


def _pw_step():
    """Once a second."""
    now, z = time.time(), _pick_zone() if ROON_ON and ROON["paired"] else None
    runs = bool(z) and z["state"] in ("playing", "loading")
    if _PW["until"]:
        _scan_output_log()
        if now > _PW["until"]:
            return _pw_stop("time is up")
        if BLIND["active"] or LOOP["on"] or SWITCH_LOCK.locked():
            return _pw_stop("something else was started")
        if SWITCHING["to"]:
            return
        if not z or z["id"] != _PW["zone"]:
            return _pw_stop("the Roon zone is gone")
        if _OUT["oks"] != _PW["oks"] and not _OUT["state"]:
            title, pos = _PW["title"], _PW["pos"]
            _pw_stop("connected")
            time.sleep(1)
            return _pw_go(z["id"], title, pos)
        if not _OUT["state"]:
            return _pw_stop("HQPlayer was closed or restarted")
        if runs:                                           # started again in Roon: still nothing to play on
            _roon_cmd("control", z["id"], "pause")
            _PW["until"] = now + PLAY_WAIT
        return
    busy = BLIND["active"] or LOOP["on"] or SWITCHING["to"] or SWITCH_LOCK.locked()
    if _OUT["state"] and z and not runs and not busy and now - _OUT["broke"] < 20:
        # The DAC went away unnoticed: HQPlayer "played" for some seconds, gave up, and Roon stopped
        # by itself before the reason was known. (Pausing by hand does not log a broken stream.)
        _OUT["broke"] = 0.0
        title, pos, t = _PW["good"]
        return _pw_start(z, *((title, pos) if now - t < 40 else ("", 0.0)))
    if not (runs and _OUT["state"]) or busy:
        _PW["bad"] = 0
        if runs and z["state"] == "playing" and not _OUT["state"] and not LOOP["on"] and now > _PW["hold"]:
            _PW["good"] = (z["title"], _zone_pos(z), now)
        return
    _PW["bad"] += 1
    if _PW["bad"] >= 3:                                    # not just a hiccup while it connects
        title, pos, t = _PW["good"]
        _pw_start(z, *((title, pos) if now - t < 20 else ("", 0.0)))
        _roon_cmd("control", z["id"], "pause")


def _pw_go(zone: str, title: str, pos: float):
    if _roon_cmd("control", zone, "play") or pos < 5:
        return
    get = lambda: ROON["zones"].get(zone) or {}
    if wait_for(lambda: get().get("state") == "playing", 10) and get().get("title") == title and get().get("can_seek"):
        if abs(_roon_pos(get()) - pos) > 4:
            _roon_seek(zone, pos)


def _pw_loop():
    while True:
        time.sleep(1)
        try:
            with _PW["lock"]:
                _pw_step()
        except Exception as e:
            log(f"play wait: {e}")


def _output_loop():
    while True:
        try:
            _scan_output_log()
        except Exception:
            pass
        time.sleep(3)


# ---------------------------------------------------------------- bridges (NAA) online check

_BRIDGES = {}
_BRIDGE = {"asked": -1e9, "wake": threading.Event(), "done": threading.Event()}


def _bridge_hosts():
    return sorted({g["naa"] for g in CFG["groups"] if isinstance(g, dict) and g.get("naa")})


def _check(host: str) -> bool:
    try:
        socket.create_connection((host, 43210), timeout=1.0).close()  # networkaudiod
        return True
    except Exception:
        return False


def _bridge_loop():
    """Every check makes the bridge start two small programs and write six log lines,
    so ask only while somebody has the page open."""
    while True:
        if time.monotonic() - _BRIDGE["asked"] > 30:
            _BRIDGE["wake"].clear()
            _BRIDGES.clear()                   # old news by the time the page comes back
            _BRIDGE["done"].clear()
            if time.monotonic() - _BRIDGE["asked"] > 30:
                _BRIDGE["wake"].wait()
        for h in _bridge_hosts():
            _BRIDGES[h] = _check(h)
        _BRIDGE["done"].set()
        time.sleep(10)


def bridges() -> dict:
    """What is known; a bridge that has not been checked yet is left out (not "offline")."""
    _BRIDGE["asked"] = time.monotonic()
    _BRIDGE["wake"].set()
    if _bridge_hosts():
        _BRIDGE["done"].wait(0.5)
    return {h: _BRIDGES[h] for h in _bridge_hosts() if h in _BRIDGES}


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
        before = load_last() or guess_active(profile_names())
        _keep_volume(before)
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
        applied = eq_store()["applied"]
        ask = _bring_volume(before, name)
        apply_toggle_for(name)
        moved = eq_store()["applied"] - applied        # the EQ of this system costs another loudness: offer without it
        ask = {k: round(v + moved, 1) for k, v in ask.items()}
        return {"ok": True, "restarted": True, "volume": ask or None}
    finally:
        SWITCH_LOCK.release()


def _items(cmd: str, tag: str):
    return list(hqp(f"<{cmd}/>").iter(tag))


# ---------------------------------------------------------------- what really plays, compared with the profile
# HQPlayer keeps changes made after a profile was loaded, so the profile's name alone can mislead.

_FL = {"key": None, "at": 0.0}


def _lists() -> dict:
    """Filters, modulators and rates of the mode in use, with HQPlayer's codes. Kept for a minute."""
    mode = hqp("<State/>").get("mode")
    if _FL["key"] != mode or time.time() - _FL["at"] > 60:
        get = lambda c, t: [dict(x.attrib) for x in _items(c, t)]
        _FL.update(key=mode, at=time.time(), filters=get("GetFilters", "FiltersItem"), shapers=get("GetShapers", "ShapersItem"),
                   rates=get("GetRates", "RatesItem"), modes=get("GetModes", "ModesItem"))
    return _FL


_PROF = {}


def profile_settings(name: str):
    """{"mode","f1","fn","sh","rate"} of a profile file, as HQPlayer's codes; None if unknown."""
    p = os.path.join(cfgs_dir(), name + ".xml")
    try:
        key = os.path.getmtime(p)
        if _PROF.get(name, (0,))[0] != key:
            d = ET.parse(p).getroot().find(".//defaults").attrib
            sdm = d.get("mode") == "1"
            _PROF[name] = (key, {"mode": d.get("mode", ""), "f1": d.get("oversampling1x" if sdm else "filter1x", ""),
                                 "fn": d.get("oversampling" if sdm else "filter", ""), "sh": d.get("modulator" if sdm else "dither", ""),
                                 "rate": int(float(d.get("bitrate" if sdm else "samplerate", "0") or 0))})
        return _PROF[name][1]
    except Exception:
        return None


def _octave(rate: int) -> float:
    """The rate as a multiple of its family (44.1 or 48 kHz), so that DSD512 is the same for both."""
    return rate / (44100 if rate % 44100 == 0 else 48000)


# HQPlayer counts places in a recording that an apodizing filter would clean up; from about 10 per
# track its manual recommends such a filter. In its filter list arg="1" marks them (checked with the
# table in the manual).
APOD_LIMIT = 10
_APOD_FOR = {"poly-sinc-gauss-xl": "poly-sinc-gauss-xla", "poly-sinc-ext2-xl": "poly-sinc-ext2-xla", "poly-sinc-gauss-short": "poly-sinc-gauss-medium",
             "poly-sinc-ext2-short": "poly-sinc-ext2-medium", "poly-sinc-ext": "poly-sinc-ext2", "sinc-MG": "sinc-MGa",
             "poly-sinc-lp": "poly-sinc-long-lp", "poly-sinc-mp": "poly-sinc-long-mp", "poly-sinc-short-lp": "poly-sinc-long-lp",
             "poly-sinc-short-mp": "poly-sinc-long-mp", "poly-sinc-xtr-lp": "poly-sinc-xtr-short-lp", "poly-sinc-xtr-mp": "poly-sinc-xtr-short-mp"}


def signal_chain(st: dict, now: dict, base: str, active: str) -> dict:
    L = _lists()
    at = lambda lst, i: next((x for x in lst if x.get("index") == str(i)), {})
    mode, f1, fn, sh = at(L["modes"], st.get("mode")), at(L["filters"], st.get("filter1x")), at(L["filters"], st.get("filterNx")), at(L["shapers"], st.get("shaper"))
    rate = int(float(at(L["rates"], st.get("rate")).get("rate", "0") or 0))
    want, changed = profile_settings(active), None
    if want and mode:
        same_mode = str(mode.get("value")) == want["mode"]
        changed = [k for k, bad in (("mode", not same_mode), ("f1", same_mode and f1.get("value") != want["f1"]),
                                    ("fn", same_mode and fn.get("value") != want["fn"]), ("sh", same_mode and sh.get("value") != want["sh"]),
                                    ("rate", same_mode and rate and want["rate"] and abs(_octave(rate) - _octave(want["rate"])) > 0.01)) if bad]
    out = {"changed": changed, "sdm": str(mode.get("value")) == "1", "mode": mode.get("name", ""), "f1": f1.get("name", ""), "fn": fn.get("name", ""),
           "shaper": sh.get("name", ""), "rate": rate or (want["rate"] if want and "rate" not in (changed or []) and "mode" not in (changed or []) else 0),
           "auto": not rate, "dac_correction": _base_info(base).get("dac", ""), "apod": None}
    # DSD sources have nothing to count
    if st.get("state") != "0" and not now.get("input_dsd") and now.get("input_rate"):
        one = now["input_rate"] < 50000
        used = f1 if one else fn
        tip = "" if used.get("arg") == "1" else _APOD_FOR.get(used.get("name", ""), "poly-sinc-gauss-long")
        i = next((int(x["index"]) for x in L["filters"] if x.get("name") == tip), -1) if tip else -1
        out["apod"] = {"n": now["apod"], "limit": APOD_LIMIT, "tip": tip if i >= 0 else "", "what": "filter1x" if one else "filterNx", "index": i}
    return out


def restore_profile() -> dict:
    """Mode, filters, modulator and rate as the active profile has them, without a restart."""
    if BLIND["active"]:
        return {"ok": False, "error": "blind"}
    names = profile_names()
    want = profile_settings(guess_active(names, matrix_info()[1]) or load_last())
    if not want:
        return {"ok": False, "error": "no_profile"}
    L = _lists()
    m = next((x for x in L["modes"] if x.get("value") == want["mode"]), None)
    if not m:
        return {"ok": False, "error": "no_combo"}
    if hqp("<State/>").get("mode") != m["index"]:
        r = hqp(f'<SetMode value="{m["index"]}"/>', timeout=20)
        if r.get("result") != "OK":
            return {"ok": False, "error": "refused"}
        _FL["key"] = None
        L = _lists()
    st = hqp("<State/>").attrib
    idx = lambda lst, v: next((x["index"] for x in lst if x.get("value") == v), None)
    f1, fn, sh = idx(L["filters"], want["f1"]), idx(L["filters"], want["fn"]), idx(L["shapers"], want["sh"])
    if None in (f1, fn, sh):
        return {"ok": False, "error": "no_combo"}
    cmds = []
    if st.get("rate") != "0":
        cmds.append('<SetRate value="0"/>' if any(x.get("rate") == "0" for x in L["rates"]) else "")
    if (st.get("filter1x"), st.get("filterNx")) != (f1, fn):
        CALC.update(asked=next(x["name"] for x in L["filters"] if x["index"] == f1), asked_at=time.time())
        cmds.append(f'<SetFilter value="{fn}" value1x="{f1}"/>')
    if st.get("shaper") != sh:
        cmds.append(f'<SetShaping value="{sh}"/>')
    for c in filter(None, cmds):
        if hqp(c, timeout=20).get("result") != "OK":
            return {"ok": False, "error": "refused"}
    log("restored the settings of the profile")
    return {"ok": True}


def save_as_profile(name: str) -> dict:
    """A new profile file: the active one, with the mode, filters, modulator and rate in use now."""
    name = name.strip()
    if not name or len(name) > 60 or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith("."):
        return {"ok": False, "error": "bad_name"}
    if BLIND["active"]:
        return {"ok": False, "error": "blind"}
    names = profile_names(ask_hqplayer=False)
    if name.lower() in (n.lower() for n in names):
        return {"ok": False, "error": "name_used"}
    src = guess_active(names, matrix_info()[1]) or load_last()
    path = os.path.join(cfgs_dir(), src + ".xml")
    if not src or not os.path.isfile(path):
        return {"ok": False, "error": "no_profile"}
    L, st = _lists(), hqp("<State/>").attrib
    code = lambda lst, i: next(x.get("value") for x in lst if x.get("index") == st.get(i))
    mode, f1, fn, sh = code(L["modes"], "mode"), code(L["filters"], "filter1x"), code(L["filters"], "filterNx"), code(L["shapers"], "shaper")
    if mode not in ("0", "1"):
        return {"ok": False, "error": "refused"}
    rate = next((x.get("rate") for x in L["rates"] if x.get("index") == st.get("rate")), "0")
    sdm = mode == "1"
    new = {"mode": mode, "oversampling1x" if sdm else "filter1x": f1, "oversampling" if sdm else "filter": fn, "modulator" if sdm else "dither": sh}
    if rate not in ("0", None):
        new["bitrate" if sdm else "samplerate"] = rate
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    m = re.search(r"<defaults\b[^>]*>", text)
    if not m or not all(re.search(rf'\b{k}="', m.group(0)) for k in new):
        return {"ok": False, "error": "refused"}
    tag = m.group(0)
    for k, v in new.items():
        tag = re.sub(rf'(\s{k}=")[^"]*(")', lambda q: q.group(1) + v + q.group(2), tag, count=1)
    text = text[:m.start()] + tag + text[m.end():]
    ET.fromstring(text.encode("utf-8"))
    dst = os.path.join(cfgs_dir(), name + ".xml")
    with open(dst + ".new", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    eqlab.replace(dst + ".new", dst)
    save_last(name, True)
    log(f"saved as a new profile: {name} (from {src}): {new}")
    return {"ok": True, "name": name}


# ---------------------------------------------------------------- one volume per system
# In-ears need another volume than a power amplifier: every group of profiles (each DAC) gets its
# last volume back. Kept without the loudness make-up of the EQ.

VOL_FILE = os.path.join(HERE, "volumes.json")
_VSEEN = {"group": None, "vol": None}


def _note_volume(active: str, vol: float) -> None:
    if BLIND["active"] or MUTE["on"] or VOL_HOLD["v"] is not None or SWITCH_LOCK.locked() or SWITCHING["to"]:
        return
    g = group_for(active)
    key, plain = g["prefix"] if g else "*", round(vol - eq_store()["applied"], 1)
    if _VSEEN["group"] == key and _VSEEN["vol"] != plain:       # changed while this system was in use
        d = _read_json(VOL_FILE, {})
        with _FILE_LOCK:
            _write_json(VOL_FILE, dict(d if isinstance(d, dict) else {}, **{key: plain}))
    _VSEEN.update(group=key, vol=plain)


def _keep_volume(before: str):
    """The volume of the system that is about to be left."""
    try:
        if before and not MUTE["on"] and not BLIND["active"]:
            g = group_for(before)
            d = _read_json(VOL_FILE, {})
            with _FILE_LOCK:
                _write_json(VOL_FILE, dict(d if isinstance(d, dict) else {},
                                           **{g["prefix"] if g else "*": round(float(hqp("<State/>", timeout=4).get("volume")) - eq_store()["applied"], 1)}))
    except Exception:
        pass


def _bring_volume(before: str, name: str) -> dict:
    """After a change of system. A lot louder than now is not set, only offered: {"to", "now"}."""
    a, b = group_for(before), group_for(name)
    if not b or (a and a["prefix"] == b["prefix"]):
        return {}
    v = (_read_json(VOL_FILE, {}) or {}).get(b["prefix"])
    if not isinstance(v, (int, float)):
        return {}
    try:
        now, vr = float(hqp("<State/>").get("volume")), hqp("<VolumeRange/>").attrib
        to = max(float(vr.get("min", "-60")), min(float(vr.get("max", "0")), v + eq_store()["applied"]))
        if to - now > 10:
            return {"to": round(to, 1), "now": round(now, 1)}
        if abs(to - now) > 0.05:
            hqp(f'<Volume value="{to:.1f}"/>')
            log(f"volume of {b['prefix']}: {now:.1f} -> {to:.1f} dB")
    except Exception as e:
        log(f"volume: {e}")
    return {}


def options(real: bool = False) -> dict:
    """Lists and current choices for the live playback settings (real: what HQPlayer really uses,
    also during a blind test, for the server's own use).

    HQPlayer's <State/> and the Set* commands use list indexes, not the
    'value' codes stored in settings files."""
    _load_lists()
    st = hqp("<State/>").attrib
    # Not cached for the current mode: HQPlayer's lists change with the output mode (and version),
    # and a stale list shows the wrong names.
    filters = [{"i": int(f.get("index")), "name": f.get("name")} for f in _items("GetFilters", "FiltersItem")]
    modes = [{"i": int(m.get("index")), "name": m.get("name"), "value": m.get("value")}
             for m in _items("GetModes", "ModesItem")]
    shapers = [{"i": int(s.get("index")), "name": s.get("name")} for s in _items("GetShapers", "ShapersItem")]
    rates = [{"i": int(r.get("index")), "rate": int(r.get("rate"))} for r in _items("GetRates", "RatesItem")]
    cur_mode = next((m for m in modes if str(m["i"]) == st.get("mode")), None)
    mval = cur_mode["value"] if cur_mode else ""
    if mval in ("0", "1"):
        _remember_lists(mval, filters, shapers, rates)
    cur = {k: int(st.get(k, "0") or 0) for k in ("mode", "filter1x", "filterNx", "shaper", "rate")}
    combo = _combo_of(cur, mval, filters, shapers, rates)
    hide = BLIND["active"] and BLIND["a"].startswith("dsp:") and not real
    sdm = mval == "1"
    if hide:
        # a filter / mode / rate blind test must not show what is playing: show what was in use before it
        p = _combo_parse(BLIND["orig"]) or ["", "", "", mval, "0"]
        lists = MODE_LISTS.get(p[3]) or {"filters": filters, "shapers": shapers, "rates": rates}
        idx = lambda lst, n: next((x["i"] for x in lst if x["name"] == n), -1)
        cur.update(filter1x=idx(lists["filters"], p[0]), filterNx=idx(lists["filters"], p[1]),
                   shaper=idx(lists["shapers"], p[2]),
                   mode=next((m["i"] for m in modes if m["value"] == p[3]), cur["mode"]),
                   rate=next((r["i"] for r in lists["rates"] if r["rate"] == int(p[4] or 0)), -1))
        filters, shapers, rates, sdm, combo = lists["filters"], lists["shapers"], lists["rates"], p[3] == "1", ""
    return {
        "ok": True,
        "modes": modes,
        "filters": filters,
        "shapers": shapers,
        "rates": rates,
        "sdm": sdm,
        "cur": cur,
        "combo": combo,
        "lists": MODE_LISTS,
        "pcm_gain": pcm_gain(),
        "slow": slow_filters(),
        "auto_family": _engine_flag("auto_family"),
        "auto_rate": _auto_rate(mval),
        "my_plans": my_plans(),
        "speeds": {} if BLIND["active"] else {k: v[0] for k, v in _speeds().items()},
    }


def _engine_flag(name: str) -> bool:
    try:
        e = ET.parse(os.path.join(CFG["settings_dir"], "settings.xml")).getroot().find(".//engine")
        return e is not None and e.get(name) == "1"
    except Exception:
        return False


def _auto_rate(mval: str) -> int:
    """The highest rate that "auto" may use: the one in the active profile (0 = not known)."""
    want = profile_settings(load_last() or guess_active(profile_names()))
    return want["rate"] if want and want["mode"] == mval else 0


# How fast this PC computes each filter with each modulator and output rate, noted while music plays:
# {"filter|modulator|multiple of 44.1/48 kHz": [speed, times noted]}. 1.0 = just fast enough.
SPEED_FILE = os.path.join(HERE, "speeds.json")
_SPD = {"key": None, "v": [], "seen": None, "t0": 0.0, "old": None, "n": 0}
SPD_SETTLE, SPD_FIRST = 3.0, 12        # seconds left out after a start; readings (one a second) for the first result


def _speeds() -> dict:
    if _SPD["seen"] is None:
        d = _read_json(SPEED_FILE, {})
        _SPD["seen"] = {k: v for k, v in d.items() if isinstance(v, list) and len(v) in (2, 3)} if isinstance(d, dict) else {}
    return _SPD["seen"]


def _speed_note(st: dict, now: dict, spd: float) -> None:
    """Every 5 s while playing, and once a second for a new combination (_speed_wait), so that its first
    result is there after 15-20 s. The middle value counts: single readings jump."""
    try:
        rate = int(float(st.get("active_rate", "0") or 0))
        if BLIND["active"] or SWITCHING["to"] or not (0 < spd < 90) or rate <= 0 or now.get("input_dsd") or not now.get("input_rate"):
            _SPD["key"] = None
            return
        L, i = _lists(), st.get("filter1x" if now["input_rate"] < 50000 else "filterNx")
        name = lambda lst, n: next((x.get("name") for x in lst if x.get("index") == n), "")
        f, sh = name(L["filters"], i), name(L["shapers"], st.get("shaper"))
        key = f"{f}|{sh}|{round(_octave(rate))}"
        if not f or not sh:
            return
        if key != _SPD["key"]:
            old = _speeds().get(key)
            if old and len(old) == 3 and _FULL["on"]:          # measured while saving energy: the fast cores do better
                old = None
            _SPD.update(key=key, v=[], t0=time.time(), old=old)
        _speed_add(spd)
    except Exception as e:
        log(f"speed note: {e}")


def _speed_add(spd: float) -> None:
    if time.time() - _SPD["t0"] < SPD_SETTLE:                  # the first readings after a start are no measure
        return
    v, old = _SPD["v"], _SPD["old"]
    eco = _FULL["on"] is False
    if eco and (_ECO["trying"] or (old and len(old) == 2)):    # saving energy: keep the result of the fast cores
        return
    v.append(spd)
    if len(v) in (SPD_FIRST, 30, 120):                         # later ones only make the first result more exact
        mid = sorted(v)[len(v) // 2]
        _speeds()[_SPD["key"]] = [round(mid if not old or abs(mid / old[0] - 1) > 0.15 else old[0] * 0.5 + mid * 0.5, 2), (old[1] if old else 0) + 1] + (["eco"] if eco else [])
        _SPD["n"] += 1
        with _FILE_LOCK:
            _write_json(SPEED_FILE, _speeds())


_MON_WAKE = threading.Event()


def _zone_runs() -> bool:
    """Has Roon just started to play to HQPlayer? True once per start (what the extension reported; asks nobody)."""
    z = _pick_zone() if ROON_ON and ROON["paired"] else None
    runs = bool(z) and z["state"] in ("playing", "loading")
    new = runs and not _MON.get("ran")
    _MON["ran"] = runs
    return new


def _speed_wait(secs: int) -> None:
    """The monitor's pause between two rounds; a combination without a result yet is read every second."""
    f = None
    for _ in range(secs):
        if _MON_WAKE.wait(1):                                  # a switch was changed: look at once
            _MON_WAKE.clear()
            return
        if _FULL["on"] is False and not _ECO["key"] and _FULL["pid"] and _zone_runs():
            return                                             # Roon starts to play: do not wait for the next round
        if _ECO["trying"] and not SWITCHING["to"]:             # is the normal speed enough? Known after some seconds
            return
        if not _SPD["key"] or _SPD["old"] or len(_SPD["v"]) >= SPD_FIRST or BLIND["active"] or SWITCHING["to"]:
            continue
        try:
            a = hqp('<Status subscribe="0"/>', timeout=3).attrib
            now, spd = (a.get("active_filter"), a.get("active_shaper"), a.get("active_rate")), float(a.get("process_speed", "0") or 0)
        except Exception:
            continue
        if a.get("state") != "2" or (f and now != f):          # stopped, or changed meanwhile: start again
            _SPD["key"], f = None, None
        elif 0 < spd < 90:
            f = now
            _speed_add(spd)


# ---------------------------------------------------------------- what the filters are
# filters.json explains HQPlayer's filters and modulators to the page (names, focus, score, music)
# and lists names that changed ("alias": {old: new}), so that saved combinations keep working.
FILTER_FILE = os.path.join(HERE, "filters.json")
_FINFO = {"at": None, "alias": {}}


def _alias(name: str, known) -> str:
    """The name HQPlayer uses now for a filter or modulator that was renamed."""
    if name in known:
        return name
    try:
        at = os.path.getmtime(FILTER_FILE)
        if _FINFO["at"] != at:
            d = _read_json(FILTER_FILE, {}).get("alias", {})
            _FINFO.update(at=at, alias=d if isinstance(d, dict) else {})
    except Exception:
        pass
    a = _FINFO["alias"]
    return next((n for n in [a.get(name)] + [o for o, n in a.items() if n == name] if n in known), name)


# A fixed rate belongs to one family (44.1 or 48 kHz) and HQPlayer keeps it for every source; only its "auto"
# follows the source. The page shows one button per multiple when the profile has auto_family on, so the
# service changes to the same multiple of the other family when the source needs it.
FAMILY = {"on": None, "pair": {}, "mode": "", "at": 0.0}


def _family(rate: int) -> int:
    return 44 if rate % 11025 == 0 else 48


def _family_pick(rate: int, rates: list, mode: str) -> str | None:
    """The index to set for this rate, in the family of the source now playing."""
    FAMILY.update(on=None, pair={}, mode=mode)
    i = next((r["i"] for r in rates if r["rate"] == rate), None)
    if i is None or not rate or not _engine_flag("auto_family"):
        return i
    pair = {_family(r["rate"]): r["i"] for r in rates if r["rate"] and _octave(r["rate"]) == _octave(rate)}
    if len(pair) == 2:
        try:
            src = _now_playing(hqp('<Status subscribe="0"/>', timeout=3)).get("input_rate")
        except Exception:
            src = None
        i = pair[_family(src)] if src else i
        FAMILY.update(on=i, pair=pair, at=time.time())
    return i


def _family_follow(st: dict, now: dict) -> None:
    on, src = FAMILY["on"], now.get("input_rate")
    if on is None or not src or BLIND["active"] or SWITCHING["to"]:
        return
    if str(st.get("rate")) != str(on) or st.get("mode") != FAMILY["mode"]:       # changed elsewhere: no longer ours
        if time.time() - FAMILY["at"] > 15:              # (or our own command is still under way)
            FAMILY["on"] = None
        return
    want = FAMILY["pair"][_family(src)]
    if want != on:
        FAMILY.update(on=want, at=time.time())
        r = hqp(f'<SetRate value="{want}"/>', timeout=9)
        log(f"rate: changed to the family of the source ({src} Hz): {r.get('result')}")


def set_dsp(d: dict) -> dict:
    """Any of 1x filter (f1), Nx filter (fn), modulator (sh) - by name - and rate (Hz, 0 = auto), in the
    mode in use. Only what differs is sent: HQPlayer starts its processing again on every command."""
    if BLIND["active"] and BLIND["a"].startswith("dsp:"):
        return {"ok": False, "error": "blind"}
    o = options(True)
    cur, now = o["cur"], {}
    for k, lst, field in (("f1", "filters", "filter1x"), ("fn", "filters", "filterNx"), ("sh", "shapers", "shaper")):
        names = {x["name"]: x["i"] for x in o[lst]}
        now[k] = cur[field] if d.get(k) is None else names.get(_alias(str(d[k]), names))
    now["rate"] = cur["rate"] if d.get("rate") is None else _family_pick(int(d["rate"]), o["rates"], str(cur["mode"]))
    if None in now.values():
        return {"ok": False, "error": "no_combo"}
    cmds = []
    if now["rate"] != cur["rate"]:
        cmds.append(f'<SetRate value="{now["rate"]}"/>')
    if now["sh"] != cur["shaper"]:
        cmds.append(f'<SetShaping value="{now["sh"]}"/>')
    if (now["f1"], now["fn"]) != (cur["filter1x"], cur["filterNx"]):
        i = now["f1"] if now["f1"] != cur["filter1x"] else now["fn"]
        CALC.update(asked=next((x["name"] for x in o["filters"] if x["i"] == i), ""), asked_at=time.time())
        cmds.append(f'<SetFilter value="{now["fn"]}" value1x="{now["f1"]}"/>')
    for c in cmds:
        try:
            r = hqp(c, timeout=9)
        except TimeoutError:
            busy = calc_now()
            if not busy:
                raise
            return {"ok": False, "error": "calc", "calc": busy}
        if r.get("result") != "OK":
            return {"ok": False, "error": "refused", "detail": (r.text or r.get("result") or "")}
    return dict(options(), ok=True, sent=len(cmds))


# The lists of the mode not in use can't be read from HQPlayer, so the last ones seen are kept.
SLOW_FILE = os.path.join(HERE, "slow_filters.json")
MODE_LISTS_FILE = os.path.join(HERE, "mode_lists.json")
MODE_LISTS = {}


_LISTS_LOADED = [False]


def _load_lists():
    if not _LISTS_LOADED[0]:
        d = _read_json(MODE_LISTS_FILE, {})
        MODE_LISTS.update(d if isinstance(d, dict) else {})
        _LISTS_LOADED[0] = True


def _remember_lists(mval: str, filters: list, shapers: list, rates: list):
    _load_lists()
    new = {"filters": filters, "shapers": shapers, "rates": rates}
    if MODE_LISTS.get(mval) != new:
        MODE_LISTS[mval] = new
        with _FILE_LOCK:
            _write_json(MODE_LISTS_FILE, MODE_LISTS)


def pcm_gain():
    """HQPlayer's "PCM gain compensation" (dB) in the profile in use: HQPlayer lowers PCM output by
    this much so PCM and SDM (DSD) play equally loud on the DAC."""
    for f in (os.path.join(cfgs_dir(), (load_last() or "?") + ".xml"),
              os.path.join(CFG["settings_dir"], "settings.xml")):
        try:
            e = ET.parse(f).getroot().find(".//engine")
            if e is not None and e.get("gain_comp") is not None:
                return round(float(e.get("gain_comp")), 2)
        except Exception:
            pass
    return None


# A combination is written "dsp:<1x filter>|<Nx filter>|<modulator or noise shaper>|<mode>|<rate>":
# names (HQPlayer's list indexes can change), the mode value (0 = PCM, 1 = SDM) and the output rate
# in Hz (0 = auto). It is switched live, without restarting HQPlayer. Older 3-part items have no
# mode and rate: those stay as they are.
def _combo_parse(item: str):
    if not item.startswith("dsp:"):
        return None
    p = item[4:].split("|")
    if len(p) == 3 and all(p):
        return p + ["", ""]
    if len(p) == 5 and all(p[:3]) and p[3] in ("0", "1") and p[4].isdigit():
        return p
    return None


def _combo_of(cur: dict, mval: str, filters: list, shapers: list, rates: list) -> str:
    name = lambda lst, i: next((x["name"] for x in lst if x["i"] == i), "")
    p = [name(filters, cur.get("filter1x")), name(filters, cur.get("filterNx")), name(shapers, cur.get("shaper"))]
    rate = next((r["rate"] for r in rates if r["i"] == cur.get("rate")), None)
    if not all(p) or mval not in ("0", "1") or rate is None:
        return ""
    return "dsp:" + "|".join(p + [mval, str(rate)])


def _combo_check(p) -> bool:
    """Whether a parsed combination exists in the lists known for its mode."""
    lists = MODE_LISTS.get(p[3]) if p[3] else None
    if p[3] and not lists:
        return False
    if not lists:
        return True                  # an old 3-part item: checked against the current lists when set
    names_f, names_s = {x["name"] for x in lists["filters"]}, {x["name"] for x in lists["shapers"]}
    return (_alias(p[0], names_f) in names_f and _alias(p[1], names_f) in names_f and _alias(p[2], names_s) in names_s
            and int(p[4]) in {r["rate"] for r in lists["rates"]})


def set_combo(item: str, force: bool = False) -> dict:
    """Set output mode, rate, 1x filter, Nx filter and modulator together. HQPlayer restarts its
    processing on every Set command, even to the same value, so only what differs is sent
    (force: the rate is sent anyway, which makes the DAC lock again)."""
    p = _combo_parse(item)
    if not p:
        return {"ok": False, "error": "bad_request"}
    o = options(True)
    have = _combo_parse(o["combo"]) if o.get("combo") else None
    same_mode = bool(have and p[3] and have[3] == p[3])
    if p[3] and not _combo_check(p):
        return {"ok": False, "error": "no_combo"}
    if p[3] and not same_mode:
        m = next((x["i"] for x in o["modes"] if x["value"] == p[3]), None)
        if m is None:
            return {"ok": False, "error": "no_combo"}
        r = hqp(f'<SetMode value="{m}"/>', timeout=20)
        if r.get("result") != "OK":
            return {"ok": False, "error": "refused", "detail": (r.text or r.get("result") or "")}
        o = options(True)                 # the lists of the new mode
    p = [_alias(n, {x["name"] for x in o[k]}) for n, k in zip(p, ("filters", "filters", "shapers"))] + list(p[3:])
    idx = lambda lst, n: next((x["i"] for x in lst if x["name"] == n), None)
    f1, fn, sh = idx(o["filters"], p[0]), idx(o["filters"], p[1]), idx(o["shapers"], p[2])
    rt = next((r["i"] for r in o["rates"] if r["rate"] == int(p[4])), None) if p[3] else -1
    if None in (f1, fn, sh, rt):
        return {"ok": False, "error": "no_combo"}
    cmds = []
    if p[3] and (force or not same_mode or have[4] != p[4]):
        cmds.append(f'<SetRate value="{rt}"/>')
    if not same_mode or list(have[:2]) != list(p[:2]):
        cmds.append(f'<SetFilter value="{fn}" value1x="{f1}"/>')
    if not same_mode or have[2] != p[2]:
        cmds.append(f'<SetShaping value="{sh}"/>')
    for cmd in cmds:
        r = hqp(cmd, timeout=20)
        if r.get("result") != "OK":
            return {"ok": False, "error": "refused", "detail": (r.text or r.get("result") or "")}
    out = options(True)
    out["ok"] = True
    return out


def probe_lists() -> dict:
    """Read the lists of the other output mode: switch to it, read them, switch everything back.
    While music plays this drops out twice."""
    if BLIND["active"]:
        return {"ok": False, "error": "busy"}
    o = options()
    orig = o["combo"]
    mval = orig[4:].split("|")[3] if orig else ""
    other = {"0": "1", "1": "0"}.get(mval)
    m = next((x["i"] for x in o["modes"] if x["value"] == other), None)
    if not orig or m is None:
        return {"ok": False, "error": "hqp_down"}
    try:
        r = hqp(f'<SetMode value="{m}"/>', timeout=20)
        if r.get("result") != "OK":
            return {"ok": False, "error": "refused"}
        options()                     # remembers the other mode's lists
    finally:
        back = set_combo(orig)
    log(f"probe: lists for mode {other} read, back to {orig}")
    return back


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
        CALC.update(asked=next((f.get("name") for f in _items("GetFilters", "FiltersItem") if int(f.get("index")) == index), ""),
                    asked_at=time.time())
    else:
        return {"ok": False, "error": "bad_request"}
    try:
        r = hqp(cmd, timeout=9)
    except TimeoutError:
        c = calc_now()
        if not c:
            raise
        return {"ok": False, "error": "calc", "calc": c}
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
    """Switch the matrix profile; the chosen EQ goes with it when that profile has slots.
    A copy made by an older version ("<base> +warm") selects the base with that EQ."""
    mlist, _ = matrix_info()
    base, suf = split_eq(name)
    if base not in mlist:
        return {"ok": False, "error": "no_matrix"}
    if suf in eqlab.LEGACY and suf not in eqlab.SLOTS:
        _save_eq(eqlab.LEGACY[suf])
    return eq_go(base, wanted_eq(), mlist)


# ---------------------------------------------------------------- scenes

SCENES_FILE = os.path.join(HERE, "scenes.json")
SCHED_FILE = os.path.join(HERE, "schedules.json")
_FILE_LOCK = threading.Lock()


def _read_json(path, default):
    """default when there is no such file or it is damaged. When it is only locked for a moment, wait:
    taking the default then would lose what is in it with the next save."""
    for i in range(60):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:
            if i == 59:
                raise
            time.sleep(0.025)
        except Exception:
            return default


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    eqlab.replace(tmp, path)


# The user's own listening plans: two filters and a modulator under a name, shown as cards next to the built-in ones.
PLANS_FILE = os.path.join(HERE, "my_plans.json")


def my_plans() -> list:
    p = _read_json(PLANS_FILE, [])
    return [x for x in p if isinstance(x, dict) and x.get("name")] if isinstance(p, list) else []


FILTERS_URL = "https://raw.githubusercontent.com/masa17188/hqplayer-remote/main/filters.json"


def filters_update() -> dict:
    """Fetch the newest descriptions of HQPlayer's filters. Only when asked to, never by itself."""
    fn = os.path.join(HERE, "filters.json")
    try:
        with urllib.request.urlopen(CFG.get("filters_url") or FILTERS_URL, timeout=15) as r:
            raw = r.read(2_000_000)
    except Exception as e:
        return {"ok": False, "error": "no_net", "detail": str(e)[:120]}
    try:
        new = json.loads(raw.decode("utf-8"))
        good = all(isinstance(new[k], t) and new[k] for k, t in
                   (("version", str), ("filters", dict), ("shapers", dict), ("families", list), ("plans", list)))
    except (ValueError, KeyError, TypeError):
        good = False
    if not good:
        return {"ok": False, "error": "no_net", "detail": "not a filter list"}
    have = str(_read_json(fn, {}).get("version", ""))
    if new["version"] > have:
        with _FILE_LOCK:
            with open(fn + ".tmp", "wb") as f:
                f.write(raw)
            eqlab.replace(fn + ".tmp", fn)
        log(f"filters.json: {have or '-'} -> {new['version']}")
    return {"ok": True, "version": max(new["version"], have), "new": new["version"] > have}


def plans_cmd(d: dict) -> dict:
    """do: save (what is in use now; replace: also over one with this name), edit (f1, fn, sh), rename (to), delete."""
    name, do, sdm = str(d.get("name", "")).strip()[:24], d.get("do"), bool(d.get("sdm"))
    if not name:
        return {"ok": False, "error": "bad_request"}
    if do == "save":
        o = options(True)
        if BLIND["active"]:
            return {"ok": False, "error": "blind"}
        p = _combo_parse(o.get("combo") or "")
        if not p or not p[3]:
            return {"ok": False, "error": "no_combo"}
        new = {"name": name, "f1": p[0], "fn": p[1], "sh": p[2], "sdm": o["sdm"]}
        sdm = o["sdm"]
    elif do == "edit":                                         # other filters / modulator for a plan of the mode in use
        o = options(True)
        new = {k: str(d.get(k, "")) for k in ("f1", "fn", "sh")}
        known = {x["name"] for x in o["filters"]}
        if o["sdm"] != sdm or new["f1"] not in known or new["fn"] not in known or new["sh"] not in {x["name"] for x in o["shapers"]}:
            return {"ok": False, "error": "no_combo"}
    with _FILE_LOCK:
        L = my_plans()
        at = lambda n: next((i for i, x in enumerate(L) if x["name"] == n and bool(x.get("sdm")) == sdm), None)
        i = at(name)
        if do == "save":
            if i is not None and not d.get("replace"):
                return {"ok": False, "error": "plan_used"}
            if i is None and len(L) >= 60:
                return {"ok": False, "error": "bad_request"}
            if i is None:
                L.append(new)
            else:
                L[i] = new
        elif i is None:
            return {"ok": False, "error": "bad_request"}
        elif do == "edit":
            L[i].update(new)
        elif do == "rename":
            to = str(d.get("to", "")).strip()[:24]
            if not to:
                return {"ok": False, "error": "bad_request"}
            if to != name and at(to) is not None:
                return {"ok": False, "error": "plan_used"}
            L[i]["name"] = to
        elif do == "delete":
            del L[i]
        else:
            return {"ok": False, "error": "bad_request"}
        _write_json(PLANS_FILE, L)
    return {"ok": True, "plans": L}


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
    if "eq" in sc:                      # older scenes have no EQ: leave it as it is
        if sc.get("matrix"):
            _save_eq(eq_spec(sc["eq"]) or "")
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
        target, eff, d = eq_target(base, mlist, wanted_eq())   # and the chosen EQ, where it has slots
        if target != cur or d or eq_store()["applied"]:
            r = eq_go(base, wanted_eq(), mlist)
            log(f"restore {target}: {'OK' if r.get('ok') else r.get('error')}")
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
    if split_eq(cur)[0] != matrix:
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
    hide = BLIND["active"] and BLIND["a"].startswith("dsp:")
    return {"ok": True,
            "state": {"0": "stopped", "1": "paused", "2": "playing"}.get(st.get("state", ""), "unknown"),
            "speed": num("process_speed"), "fill": num("output_fill"), "clips": int(num("clips") or 0),
            "output": {"kind": "blind"} if hide else describe_rate(st.get("active_mode", ""), int(float(st.get("active_rate", "0") or 0)),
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
    "dac_off": ("网桥“{n}”上没有找到解码器：可能已自动关机，请打开电源；还不行就拔插一次 USB 线",
                'No DAC found on bridge "{n}": it may have switched itself off. Turn it on; if that does not help, replug its USB cable'),
    "dac_busy": ("网桥“{n}”上的解码器正被别的程序占用（比如 Roon 或 DLNA）",
                 'The DAC on bridge "{n}" is in use by another program (e.g. Roon or DLNA)'),
}
_MON = {"track": None, "clips": 0, "clip_track": None, "slow": 0, "slow_track": None, "t_track": 0.0,
        "out_since": 0.0, "out_said": "", "dac_said": False, "skip": 0}


# What was heard: apodizing places, clipping and speed of every track (one entry per track).
HIST_FILE = os.path.join(HERE, "history.json")
_HIST = {"cur": None, "apod": 0, "clips": 0}


def _hist_note(now: dict, spd: float):
    if BLIND["active"]:
        _HIST["cur"] = None
        return
    z = _loop_zone() or _pick_zone() if ROON_ON and ROON["paired"] else None
    if z and z.get("title"):
        key = [z["title"], z["artist"], z.get("album", "")]
        img, length = z.get("image", ""), z.get("length") or 0
    else:
        key = [now.get("song") or now.get("title") or "", now.get("artist", ""), now.get("album", "")]
        img, length = "", now.get("length", 0)
    if not key[0]:
        return
    c = _HIST["cur"]
    a0, c0 = _HIST["apod"], _HIST["clips"]
    if not c or c["key"] != key:
        _hist_flush()
        c = _HIST["cur"] = {"key": key, "image": img, "len": round(length), "sec": 0, "apod": 0, "clips": 0, "speed": 0, "fmt": ""}
    # HQPlayer's counters start again now and then: add up what is new
    c["apod"] += now["apod"] - a0 if now["apod"] >= a0 else now["apod"]
    c["clips"] += now["clips"] - c0 if now["clips"] >= c0 else now["clips"]
    _HIST.update(apod=now["apod"], clips=now["clips"])
    c["sec"] = round(c["sec"] + min(6, max(0, time.time() - _HIST.get("at", 0))))
    _HIST["at"] = time.time()
    c["fmt"], c["dsd"] = now.get("input", ""), bool(now.get("input_dsd"))
    if c["sec"] > 20 and spd > 0:
        c["speed"] = min(c["speed"] or 99, round(spd, 2))


def _hist_flush():
    c, _HIST["cur"] = _HIST["cur"], None
    if not c or c["sec"] < 20:
        return
    with _FILE_LOCK:
        h = _read_json(HIST_FILE, [])
        old = next((x for x in h if x["key"] == c["key"]), None)
        c["n"], c["t"] = 1, round(time.time())
        if old:
            h.remove(old)
            soon = c["t"] - old["t"] < c["sec"] + 900          # paused and resumed: the same listening
            c["n"] = old["n"] + (0 if soon else 1)
            if soon:
                c["sec"] += old["sec"]
                c["apod"] += old["apod"]
                c["clips"] += old["clips"]
            else:
                c["apod"] = max(c["apod"], old["apod"])
        h.insert(0, c)
        _write_json(HIST_FILE, h[:1500])


def history(data: dict = None) -> dict:
    """The record, album by album, latest first."""
    if data and data.get("do") == "clear":
        with _FILE_LOCK:
            _write_json(HIST_FILE, [])
    out = {}
    for x in _read_json(HIST_FILE, []):
        title, artist, album = x["key"]
        a = out.setdefault(album or title, {"album": album or title, "artist": artist, "image": x["image"], "t": x["t"], "tracks": []})
        a["tracks"].append({"title": title, "artist": artist, **{k: x.get(k) for k in ("apod", "clips", "speed", "fmt", "dsd", "n", "sec", "len")}})
    return {"ok": True, "limit": APOD_LIMIT, "albums": list(out.values())[:150]}


def _monitor_once():
    m = _MON
    if _DAC_WAIT["active"]:
        if not m["dac_said"]:
            m["dac_said"] = True
            add_alert("dac", "HQPlayer 在等解码器开机：打开解码器后会自动启动",
                      "HQPlayer is waiting for the DAC: switch it on and HQPlayer starts by itself")
    else:
        m["dac_said"] = False
    pid = proc_running(_image())
    if not pid:
        cores_step(0, False)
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
            _SPD["key"] = None
            _hist_flush()
            cores_step(pid, False)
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
    _hist_note(now, spd)
    _speed_note(st.attrib, now, spd)
    fast = _speeds().get(_SPD["key"] or "")
    cores_step(pid, True, (stt.get("active_filter"), stt.get("active_shaper"), stt.get("active_rate"), now.get("input_rate"), st.get("matrix_profile")),
               spd, fast[0] if fast and len(fast) == 2 else None)
    _family_follow(st.attrib, now)
    if time.time() - m["t_track"] > 20 and 0 < spd < 1.1 and not _ECO["trying"]:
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
        _speed_wait(5)
        try:
            _monitor_once()
        except Exception as e:
            log(f"monitor: {e}")


# ---------------------------------------------------------------- A/B blind comparison
# The phone picks two matrix profiles (convolutions) A and B. Each round they are randomly
# named X and Y; the listener plays both and picks the one they like better, then sees what
# it was. The switch is always reloaded, even to the one already playing, so the short
# dropout of a switch gives nothing away.

BLIND = {"active": False, "a": "", "b": "", "orig": "", "map": {}, "picks": [], "heard": [], "playing": "",
         "gap": False, "gap_vol": None, "gap_len": None, "lat": {}, "last": "", "timed": False,
         "timed_zone": False, "abx": False, "late": True, "shown": False, "used": 0.0}
BLIND_FILE = os.path.join(HERE, "blind_results.json")


def _blind_round():
    x = random.choice([BLIND["a"], BLIND["b"]])
    if BLIND["abx"]:                               # A and B are known, X is secretly one of them
        BLIND.update(map={"A": BLIND["a"], "B": BLIND["b"], "X": x}, heard=[], playing="")
        return
    BLIND.update(map={"X": x, "Y": BLIND["b"] if x == BLIND["a"] else BLIND["a"]}, heard=[], playing="")


def blind_p(k: int, n: int) -> float:
    """Chance of a split at least this one-sided if the listener only guessed (two-sided)."""
    if n <= 0:
        return 1.0
    k = max(k, n - k)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n)


def abx_p(k: int, n: int) -> float:
    """Chance of getting at least this many right by guessing (one-sided)."""
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n if n > 0 else 1.0


def blind_state():
    if not BLIND["active"]:
        return None
    if BLIND["abx"]:
        out = {"abx": True, "a": BLIND["a"], "b": BLIND["b"], "round": len(BLIND["picks"]) + 1, "heard": BLIND["heard"],
               "playing": BLIND["playing"], "late": BLIND["late"], "shown": BLIND["shown"]}
        if BLIND["shown"] or not BLIND["late"]:    # otherwise the score stays secret until the end
            k, n = sum(BLIND["picks"]), len(BLIND["picks"])
            out.update(right=k, n=n, p=abx_p(k, n))
        return out
    if BLIND["late"] and not BLIND["shown"]:       # votes stay secret until the end
        return {"a": BLIND["a"], "b": BLIND["b"], "round": len(BLIND["picks"]) + 1, "heard": BLIND["heard"],
                "playing": BLIND["playing"], "late": True, "shown": False}
    na = sum(1 for p in BLIND["picks"] if p == BLIND["a"])
    return {"a": BLIND["a"], "b": BLIND["b"], "round": len(BLIND["picks"]) + 1, "a_votes": na,
            "b_votes": len(BLIND["picks"]) - na, "heard": BLIND["heard"], "playing": BLIND["playing"],
            "late": BLIND["late"], "shown": BLIND["shown"]}


def blind_history() -> list:
    d = _read_json(BLIND_FILE, [])
    return d if isinstance(d, list) else []


# An EQ in a comparison is written "eq:<setting>" ("eq:" = natural). Its headroom makes it quieter,
# and the louder one tends to win a blind test, so during an EQ blind test the HQPlayer volume is
# moved so that both sound equally loud; it is put back at the end.
def _eq_comp(item: str) -> float:
    d = eq_effective(BLIND["base"], item[3:]) if BLIND.get("base") else eqlab.parse(item[3:])
    return -eqlab.levels(d)["loud"] if d else 0.0


GAP_MIN = 1.0   # shortest gap in a blind test; the real one is measured when the test starts
GAP_END = 0.35  # the volume comes back this long after the music has started again


def _blind_set(item: str) -> dict:
    if item.startswith("dsp:"):
        # With different formats the DAC locks again on every change. Make it do so even when the
        # same side comes twice, or a missing click would tell.
        return set_combo(item, bool(BLIND["active"] and BLIND.get("gap")))
    if not item.startswith("eq:"):
        return set_matrix(item)
    mlist, cur = matrix_info()
    return eq_go(split_eq(cur)[0], item[3:], mlist)


AB_LOCK = threading.Lock()     # one switch at a time; the loop does not jump during a switch


def _hqp_state() -> str:
    try:
        return hqp("<State/>").get("state", "")
    except Exception:
        return ""


def _hqp_pos():
    """(playing, position) from HQPlayer; position None when it cannot be read."""
    try:
        a = hqp('<Status subscribe="0"/>').attrib
        return a.get("state") == "2", float(a.get("position", "0") or 0)
    except Exception:
        return False, None


def _wait_music(before: float, seconds: float) -> float:
    """After "play": wait until HQPlayer's position moves, return when the music started (0 = it
    did not). The position is only updated about once a second, so count back from it. It goes on
    from `before` (the paused position), or from 0 when Roon opened the stream anew."""
    end = time.time() + seconds
    while time.time() < end:
        playing, pos = _hqp_pos()
        if playing and pos and pos != before:
            return time.time() - (pos - before if pos > before else pos)
        time.sleep(0.05)
    return 0.0


SWITCHING = {"to": "", "t0": 0.0, "dur": 0.0}     # shown on the page as a countdown
AB_TOOK = {}                                      # kind of comparison -> how long the last open switch took


def _until(t: float):
    time.sleep(max(0.0, t - time.time()))


def _blind_apply(item: str, setter=None, label: str = "") -> dict:
    """One switch: silence, change the setting, music again.
    Open A/B: as quick as it goes. Blind test: _calibrate has measured both sides first; every
    switch then comes back at the same moment, whichever side it is and however quick it was.
    When Roon feeds HQPlayer it is paused for the change; with a loop on it then starts again
    from the loop's start."""
    setter = setter or _blind_set
    blind = BLIND["active"]
    with AB_LOCK:
        zone = _switch_zone()
        timed = bool(blind and BLIND["timed"])
        gap = (BLIND["gap_len"] or 0.0) if blind else 0.0
        key = (item, item != BLIND.get("last"))    # a real change takes longer
        kind = item[:3]
        t0 = time.time()
        try:
            vol = float(hqp("<State/>").get("volume", "0") or 0)
            vmin = float(hqp("<VolumeRange/>").get("min", "-60") or -60)
        except Exception:
            return {"ok": False, "error": "hqp_down"}
        if item.startswith("eq:") and BLIND.get("vol_base") is not None:
            vol = BLIND["vol_base"] + _eq_comp(item)
        BLIND["gap_vol"] = BLIND["vol"] if BLIND.get("vol") is not None else vol
        SWITCHING.update(to=label, t0=t0, dur=gap + GAP_END if timed else 0.0 if blind else AB_TOOK.get(kind, 0.0))
        r = {"ok": False, "error": "refused"}
        paused = False
        # The profile's own minimum volume may be loud; then a small random part has to cover
        # what is left of the difference between the two sides.
        jit = random.uniform(0, 0.4) if timed and vmin > -40 else 0.0
        try:
            hqp(f'<Volume value="{vmin:.1f}"/>')
            here = _zone_pos(zone) if zone else 0.0
            if zone:
                paused = not _roon_cmd("control", zone["id"], "pause")
                _wait_for(lambda: ROON["zones"].get(zone["id"], {}).get("state") != "playing", 1.5)
            VOL_HOLD["v"] = vol                    # an EQ may move the volume: keep it for the end
            try:
                r = setter(item)
            finally:
                vol, VOL_HOLD["v"] = VOL_HOLD["v"], None
            if paused:
                lat = BLIND["lat"].get(key, 0.2) if timed else 0.0
                if timed:
                    late = time.time() - t0 + lat - gap
                    if late > 0.1:
                        gap += late
                        BLIND["gap_len"] = gap
                        log(f"blind: gap now {gap:.1f} s")
                    _until(t0 + gap - lat + jit)
                before = (_hqp_pos()[1] or 0.0) if blind and not timed else 0.0
                if LOOP["on"]:
                    _roon_seek(zone["id"], LOOP["start"])
                else:
                    CLOCK["resume"] = (here + HEARD, time.time())
                _roon_cmd("control", zone["id"], "play")
                paused = False
                t1 = time.time()
                if timed:
                    CLOCK["start"] = t0 + gap
                if blind and not timed and kind == "dsp":
                    began = _wait_music(before, 10.0)
                else:
                    began = time.time() if _wait_for(lambda: _hqp_state() == "2", 6.0) else 0.0
                if not began:
                    log("switch: HQPlayer did not start again in time")
                elif blind and not timed:
                    BLIND["lat"][key] = max(0.0, began - t1)
                    BLIND["gap_len"] = max(gap, began - t0)
            elif blind and not timed:
                BLIND["gap_len"] = max(gap, time.time() - t0)
            if timed:
                _until(t0 + gap + GAP_END)
            elif zone:
                time.sleep(0.15)
        finally:
            if paused:
                _roon_cmd("control", zone["id"], "play")
            try:
                hqp(f'<Volume value="{vol:.1f}"/>')
            except Exception:
                pass
            BLIND["gap_vol"] = None
            SWITCHING["to"] = ""
            LOOP["used"] = time.time()
        if not blind:
            AB_TOOK[kind] = time.time() - t0
    BLIND["last"] = item if r.get("ok") else ""
    return {"ok": True} if r.get("ok") else r


def _switch_zone() -> dict:
    """The Roon zone to pause during a switch, or {} when Roon is not playing to HQPlayer."""
    zone = _loop_zone() or (_pick_zone() if BLIND["active"] else {})
    return zone if zone and zone["state"] == "playing" and _hqp_state() == "2" else {}


def _calibrate() -> dict:
    """Measure both sides: A (not counted), B, A. The slower one sets the gap of the whole test."""
    BLIND.update(timed=False, gap_len=None, lat={}, last="")
    for i, it in enumerate((BLIND["a"], BLIND["b"], BLIND["a"])):
        r = _blind_apply(it, label="?")
        if not r.get("ok"):
            return r
        if i == 0:
            BLIND.update(lat={}, gap_len=None)
    BLIND.update(timed=True, gap_len=max(GAP_MIN, (BLIND["gap_len"] or 0) + 0.2), timed_zone=bool(_switch_zone()))
    log(f"blind: gap {BLIND['gap_len'] + GAP_END:.1f} s")
    return {"ok": True}


def _blind_play(which: str) -> dict:
    if bool(_switch_zone()) != BLIND["timed_zone"]:     # the music was started or stopped meanwhile
        r = _calibrate()
        if not r.get("ok"):
            return r
    r = _blind_apply(BLIND["map"][which], label=which)
    if r.get("ok"):
        BLIND["playing"] = which
        BLIND["used"] = time.time()
        if which not in BLIND["heard"]:
            BLIND["heard"].append(which)
    return r


def ab_switch(item: str, label: str = "") -> dict:
    """Open A/B comparison: a plain switch, or pause - change - back to the start with a loop on."""
    setter = (lambda i: set_eq(i[3:])) if item.startswith("eq:") else _blind_set
    if BLIND["active"]:
        return {"ok": False, "error": "bad_request"}
    if _loop_zone():
        return _blind_apply(item, setter, label)
    with AB_LOCK:
        t0 = time.time()
        SWITCHING.update(to=label, t0=t0, dur=AB_TOOK.get(item[:3], 0.0))
        try:
            return setter(item)
        finally:
            SWITCHING["to"] = ""
            AB_TOOK[item[:3]] = time.time() - t0


# Automatic turns: both sides twice, one loop (or 20 s) each, then wait for the listener.
AUTO = {"on": False, "token": 0, "step": 0, "of": 4, "a": "", "b": ""}
AUTO_SECONDS = 20


def auto_cmd(data: dict) -> dict:
    AUTO["token"] += 1
    AUTO["on"] = False
    if not data.get("on"):
        return {"ok": True}
    a, b = str(data.get("a", "")), str(data.get("b", ""))
    if not BLIND["active"] and (not a or not b or a == b):
        return {"ok": False, "error": "bad_request"}
    AUTO.update(on=True, step=0, a=a, b=b)
    threading.Thread(target=_auto_run, args=(AUTO["token"], BLIND["active"]), daemon=True).start()
    return {"ok": True}


def _auto_run(token: int, blind_mode: bool):
    alive = lambda: AUTO["token"] == token and BLIND["active"] == blind_mode
    turns = "ABXX" if BLIND["abx"] and blind_mode else "XYXY"
    try:
        for i in range(AUTO["of"]):
            if not alive():
                return
            AUTO["step"] = i + 1
            r = _blind_play(turns[i]) if blind_mode else ab_switch(AUTO["ab"[i % 2]], "AB"[i % 2])
            if not r.get("ok"):
                log(f"auto: stopped ({r.get('error')})")
                return
            end = time.time() + AUTO_SECONDS
            while alive():
                z = _loop_zone()
                if z:                       # change just before the loop would jump back
                    if _zone_pos(z) >= _loop_end() - 0.3 and time.time() > LOOP["quiet"]:
                        break
                elif time.time() >= end:
                    break
                time.sleep(0.1)
    except Exception as e:
        log(f"auto: {e}")
    finally:
        if AUTO["token"] == token:
            AUTO["on"] = False


# ---------------------------------------------------------------- Roon (optional)
# HQPlayer cannot rewind music that Roon streams to it, so the comparison loop asks Roon.
# roon-ext/roon.js is a small Roon extension; it runs as a child process and talks over pipes.

ROON_DIR = os.path.join(HERE, "roon-ext")
LOOP_IDLE = 30 * 60   # a forgotten loop ends by itself
ROON = {"proc": None, "seen": False, "paired": False, "browse": False, "core": "", "addr": "", "zones": {}, "seq": 0, "wait": {},
        "queue": {"zone": "", "items": []}}
LOOP = {"on": False, "zone": "", "start": 0.0, "len": 20, "title": "", "length": None, "used": 0.0, "quiet": 0.0}
ROON_LOCK = threading.Lock()


def _node_exe() -> str:
    # the release brings its own copy; a git clone uses the installed one
    for c in (os.path.join(HERE, "runtime", "node", "node.exe"), shutil.which("node"), os.path.join(os.environ.get("ProgramFiles", ""), "nodejs", "node.exe")):
        if c and os.path.isfile(c):
            return c
    return ""


def roon_available() -> bool:
    return bool(CFG.get("roon")) and bool(_node_exe()) and all(
        os.path.isdir(os.path.join(ROON_DIR, "node_modules", m)) for m in ("node-roon-api", "node-roon-api-transport"))


ROON_ON = roon_available()


def _wait_for(cond, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def _roon_loop():
    while True:
        try:
            args = [_node_exe(), os.path.join(ROON_DIR, "roon.js")]
            if CFG.get("roon_core"):
                args.append(str(CFG["roon_core"]))
            proc = subprocess.Popen(args, cwd=ROON_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
                                    encoding="utf-8", errors="replace", bufsize=1)
            ROON["proc"] = proc
            for line in proc.stdout:
                try:
                    _roon_msg(json.loads(line))
                except Exception as e:
                    log(f"roon: bad message ({e})")
        except Exception as e:
            log(f"roon: {e}")
        ROON.update(proc=None, seen=False, paired=False, core="", zones={})
        LOOP["on"] = False
        time.sleep(15)


def _roon_msg(m: dict):
    now = time.time()
    if m.get("t") == "state":
        if m["paired"] != ROON["paired"]:
            log("roon: " + (f"connected to {m['core']}" if m["paired"] else "not connected"))
        ROON.update(seen=bool(m.get("seen")), paired=bool(m["paired"]), browse=bool(m.get("browse")), core=m.get("core", ""),
                    addr=f"{m['host']}:{m['port']}" if m.get("host") else "",
                    zones={z["id"]: dict(z, at=now) for z in m["zones"]})
    elif m.get("t") == "seek":
        z = ROON["zones"].get(m["zone"])
        if z:
            z.update(seek=m["seek"], at=now)
    elif m.get("t") == "queue":
        ROON["queue"] = {"zone": m["zone"], "items": m["items"]}
    elif m.get("t") == "reply":
        w = ROON["wait"].pop(m.get("id"), None)
        if w:
            w["data"] = m.get("data")
            w["error"] = m.get("error")
            w["done"].set()


def _roon_cmd(cmd: str, zone: str, arg=None, wait: float = 4):
    """False when Roon accepted the command, otherwise an error text."""
    return _roon_ask(cmd, zone, arg, wait)[0]


def _roon_ask(cmd: str, zone: str, arg=None, wait: float = 10) -> tuple:
    """(error or False, what Roon answered)"""
    w = {"done": threading.Event(), "error": "timeout", "data": None}
    with ROON_LOCK:
        proc = ROON["proc"]
        if not proc:
            return "not_running", None
        ROON["seq"] += 1
        n = ROON["seq"]
        ROON["wait"][n] = w
        try:
            proc.stdin.write(json.dumps({"id": n, "cmd": cmd, "zone": zone, "arg": arg}) + "\n")
            proc.stdin.flush()
        except OSError as e:
            ROON["wait"].pop(n, None)
            return str(e), None
    w["done"].wait(wait)
    ROON["wait"].pop(n, None)
    if w["error"]:
        log(f"roon: {cmd} {arg} failed: {w['error']}")
    return w["error"], w["data"]


def _roon_seek(zone: str, sec: float):
    LOOP["quiet"] = time.time() + 2.0
    _clock_jump(round(sec))
    err = _roon_cmd("seek", zone, round(sec))
    if err:
        CLOCK["target"] = None
    return err


# Where the music really is. Roon reports a position that runs a few seconds behind, because it
# does not know how much HQPlayer has buffered, and it is wrong for a while after every jump.
# HQPlayer's own position is exact, but counts from the start of the stream. So: after a jump made
# here the place in the track is known (base) and HQPlayer's position is added to it. Without such
# a jump Roon's position is used, corrected by the lead learned from earlier jumps.
CLOCK = {"base": None, "pos": 0.0, "at": 0.0, "reset": 0.0, "target": None, "start": 0.0, "title": "", "lead": None}
HEARD = 0.5           # HQPlayer's position is this far ahead of what the DAC plays


def _roon_pos(z: dict) -> float:
    p = float(z.get("seek") or 0)
    return p + (time.time() - z["at"] if z["state"] == "playing" else 0)


def _clock_jump(target: float, start: float = 0.0):
    """The track goes on from `target`; the music is expected to be heard at the time `start`."""
    now = time.time()
    CLOCK.update(target=float(target), base=None, reset=now, start=start or now + 0.7, title="")


def _clock_feed(pos: float, z: dict):
    """Take in HQPlayer's position (it moves about once a second)."""
    c, now = CLOCK, time.time()
    if c["lead"] is None:
        c["lead"] = float(prefs().get("roon_lead", 0) or 0)
    if z.get("title") != c["title"]:
        if c["title"]:                                    # next track in the same stream
            c.update(base=None, target=None, reset=now)
        c["title"] = z.get("title", "")
    if pos == c["pos"]:
        return
    if pos < c["pos"]:                                    # a new stream
        if c["target"] is None:
            r = c.get("resume")                           # paused here for a switch: goes on from there
            c.update(base=r[0] if r and now - r[1] < 12 else None, reset=now, resume=None)
        c.update(pos=pos, at=now)
        if not pos:
            return
    c.update(pos=pos, at=now)
    if c["target"] is not None:
        if now - c["reset"] > 12 or pos < now - c["reset"] + 2:       # really the new stream
            c.update(base=c["target"], target=None)
        return
    if z["state"] != "playing" or now - c["reset"] < 8 or now - z["at"] > 2.5:
        return
    lead = (c["base"] or 0) + pos - _roon_pos(z)
    if c["base"] is None:
        c["base"] = _roon_pos(z) + c["lead"] - pos
    elif 0 <= lead < 8 and abs(lead - c["lead"]) < (8 if not c["lead"] else 2.5):
        c["lead"] = lead if not c["lead"] else 0.8 * c["lead"] + 0.2 * lead
    elif abs(lead - c["lead"]) > 3:                       # somebody jumped in Roon itself
        c["base"] = None


def _zone_pos(z: dict) -> float:
    c = CLOCK
    playing = z["state"] == "playing"
    if c["target"] is not None:
        return c["target"] + (max(0.0, time.time() - c["start"]) if playing else 0.0)
    if c["base"] is not None:
        run = min(1.6, time.time() - c["at"]) if playing else 0.0
        return max(0.0, c["base"] + c["pos"] + run - HEARD)
    return max(0.0, _roon_pos(z) + max(0.0, (c["lead"] or 0) - HEARD))


def _named_zone() -> dict:
    """The one zone with HQPlayer in its name (or its output's name); {} when that is not clear."""
    named = [z for z in list(ROON["zones"].values()) if any("hqp" in s.lower() for s in [z["name"]] + z["outputs"])]
    if len(named) > 1:
        named = [z for z in named if z["state"] == "playing"]
    return named[0] if len(named) == 1 else {}


def _vst_zone(other: dict) -> dict:
    """The zone of the Analog Workshop while Roon plays to it (its sound reaches HQPlayer too)."""
    if not VSTW["up"] or other.get("state") in ("playing", "loading"):
        return {}
    z = next((z for z in list(ROON["zones"].values()) if z["name"] == VSTW["zone"]), {})
    return z if z.get("state") in ("playing", "loading", "paused") else {}


def _vst_other() -> bool:
    """True while Roon plays to HQPlayer directly, past the workshop."""
    return bool(VSTW["up"]) and _named_zone().get("state") in ("playing", "loading")


def vst_take():
    """Moves the music from Roon's HQPlayer zone to the workshop's zone (a button on its page)."""
    src = _named_zone()
    dst = next((z for z in list(ROON["zones"].values()) if z["name"] == VSTW["zone"]), None)
    if not src or src.get("state") not in ("playing", "paused", "loading"):
        return {"ok": False, "error": "Roon 的 HQPlayer 区现在没有在放歌"}
    if not dst:
        return {"ok": False, "error": f"Roon 里没看到“{VSTW['zone']}”区，请等几秒再试"}
    if BLIND["active"]:
        return {"ok": False, "error": "正在盲听，先结束盲听"}
    go = src["state"] != "paused"
    err = _roon_cmd("transfer", src["id"], dst["id"], 8)
    if err:
        return {"ok": False, "error": f"Roon 没有接受：{err}"}
    log("workshop: music moved from Roon's HQPlayer zone")
    if go:                                  # Roon normally plays on by itself
        time.sleep(2.5)
        if (ROON["zones"].get(dst["id"]) or {}).get("state") in ("paused", "stopped"):
            _roon_cmd("control", dst["id"], "play")
    return {"ok": True}


def _pick_zone(song: str = "") -> dict:
    """The zone that feeds HQPlayer: the one chosen on the page, else one with HQPlayer in its
    name, else the only playing zone with the same track title. Never guesses beyond that."""
    zones = list(ROON["zones"].values())
    want = prefs().get("roon_zone", "")
    named = next((z for z in zones if want and z["name"] == want), None) or _named_zone()
    through = _vst_zone(named)
    if through or named:
        return through or named
    same = [z for z in zones if song and z["state"] == "playing" and z["title"].strip().lower() == song.strip().lower()]
    return same[0] if len(same) == 1 else {}


def _loop_zone() -> dict:
    z = ROON["zones"].get(LOOP["zone"]) if LOOP["on"] else None
    return z if z and ROON["paired"] else {}


def roon_state():
    if not ROON_ON:
        return None
    WATCHED[0] = time.time()
    z = _loop_zone() or _pick_zone()
    out = {"zone_sure": bool(z) and (z is _named_zone() or z["name"] == VSTW["zone"]), "seen": ROON["seen"], "paired": ROON["paired"], "zone": z.get("name", ""),
           "zones": sorted(x["name"] for x in ROON["zones"].values()), "loop": None, "now": None, "last": None,
           "can": {k: bool(z.get("can_" + k)) for k in ("play", "pause", "next", "prev")} if z else None}
    if z and z["title"]:
        busy = SWITCHING["to"] and LOOP["on"]
        out["now" if z["state"] != "stopped" else "last"] = {"title": z["title"], "artist": z["artist"], "album": z.get("album", ""), "image": z.get("image", ""),
                      "length": z.get("length") or 0, "can_seek": z["can_seek"],
                      "pos": LOOP["start"] if busy else round(_zone_pos(z), 1), "playing": z["state"] == "playing" and not busy}
    if LOOP["on"]:
        out["loop"] = {"start": LOOP["start"], "len": LOOP["len"], "end": _loop_end(), "title": LOOP["title"]}
    return out


COVERS = collections.OrderedDict()


def cover(key: str, size: int):
    """Album art from the Roon server, as (type, bytes) or None."""
    phone = re.fullmatch(r"cast(\d{1,12})t\d{1,12}", key)               # a phone's song: the picture its app named
    if not key.isalnum() or len(key) > 64 or not (phone or ROON["addr"]):
        return None
    size = 600 if size > 300 else 200
    if (key, size) not in COVERS:
        url = (f"http://127.0.0.1:{CAST_PORT}/art/{phone[1]}" if phone else
               f"http://{ROON['addr']}/api/image/{key}?scale=fit&width={size}&height={size}&format=image/jpeg")
        try:
            with urllib.request.urlopen(url, timeout=6) as r:
                ct = r.headers.get("Content-Type", "")
                if ct.split(";")[0] not in ("image/jpeg", "image/png", "image/webp"):
                    return None
                COVERS[(key, size)] = (ct, r.read(4_000_000))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            COVERS[(key, size)] = None        # Roon has no picture (some artists)
        while len(COVERS) > 150:
            COVERS.popitem(last=False)
    return COVERS[(key, size)]


def _loop_end() -> float:
    end = LOOP["start"] + LOOP["len"]
    return min(end, LOOP["length"] - 1) if LOOP["length"] else end


def _loop_set(z: dict, start: float):
    length = z.get("length")
    if length:
        start = max(0.0, min(start, length - 2 - LOOP["len"]))
    LOOP.update(start=float(int(start)), title=z["title"], length=length)


def play_cmd(cmd: str) -> dict:
    """Play, pause, next, previous - in Roon, which feeds HQPlayer."""
    if cmd not in ("play", "pause", "next", "previous"):
        return {"ok": False, "error": "bad_request"}
    if BLIND["active"] or SWITCHING["to"]:
        return {"ok": False, "error": "blind"}
    if not ROON_ON or not ROON["paired"]:
        return {"ok": False, "error": "roon_pair"}
    z = _loop_zone() or _pick_zone()
    if not z:
        return {"ok": False, "error": "roon_zone"}
    if cmd == "play" and _OUT["state"]:
        if not _PW["until"]:
            paused = z["state"] == "paused"
            _pw_start(z, z["title"] if paused else "", _zone_pos(z) if paused else 0.0)
        return {"ok": True, "waiting": play_wait_left()}
    if cmd == "pause":
        _OUT["broke"] = 0.0
    if cmd == "pause" and _PW["until"]:
        _pw_stop("cancelled")
        if z["state"] not in ("playing", "loading"):
            return {"ok": True}
    if cmd in ("next", "previous"):
        LOOP["on"] = False
        CLOCK.update(target=None, base=None)
    if cmd == "play":                                      # should the DAC turn out to be off: go on from here
        _PW["good"] = (z["title"], _zone_pos(z), time.time()) if z["state"] == "paused" else ("", 0.0, 0.0)
        _PW["hold"] = time.time() + 12
    err = _roon_cmd("control", z["id"], cmd)
    return {"ok": not err, "error": "refused", "detail": str(err or "")}


# ---------------------------------------------------------------- Roon's queue and library
# Only for the zone that feeds HQPlayer: nothing here can start music in another room.

def _music_zone():
    if not ROON_ON or not ROON["paired"]:
        return None, "roon_pair"
    z = _loop_zone() or _pick_zone()
    return (z, "") if z else (None, "roon_zone")


def queue_state() -> dict:
    z, err = _music_zone()
    if err:
        return {"ok": False, "error": err}
    if ROON["queue"]["zone"] != z["id"]:
        _roon_cmd("watch", z["id"])
        wait_for(lambda: ROON["queue"]["zone"] == z["id"], 3)
    q = ROON["queue"]
    return {"ok": True, "items": q["items"] if q["zone"] == z["id"] else [], "settings": z.get("settings") or {}, "browse": ROON["browse"],
            "others": sorted(x["name"] for x in ROON["zones"].values() if x["id"] != z["id"])}


def _music_session(data: dict) -> str:
    """Every device walks through the library on its own."""
    s = str(data.get("sid", ""))
    return "p" + s if s.isalnum() and len(s) <= 12 else "page"


def music_cmd(data: dict) -> dict:
    do = str(data.get("do", ""))
    if BLIND["active"] and do != "browse":
        return {"ok": False, "error": "blind"}
    z, err = _music_zone()
    if err:
        return {"ok": False, "error": err}
    if do == "browse":
        a = {k: data[k] for k in ("hierarchy", "item_key", "input", "pop_all", "pop_levels", "more", "offset", "level", "letters") if k in data}
        if BLIND["active"] and a.get("item_key"):
            return {"ok": False, "error": "blind"}
        if any(isinstance(v, str) and len(v) > 300 for v in a.values()):
            return {"ok": False, "error": "bad_request"}
        err, d = _roon_ask("browse", z["id"], dict(a, session=_music_session(data)))
        return {"ok": not err, "error": "roon_say", "detail": str(err or ""), **(d or {})}
    if do == "act":
        a = {k: data[k] for k in ("hierarchy", "item_key", "level", "name", "album") if k in data}
        if a.get("name") in ("play", "shuffle"):
            LOOP["on"] = False
            CLOCK.update(target=None, base=None)
        err = _roon_ask("act", z["id"], dict(a, session=_music_session(data)))[0]
    elif do == "from_here":
        LOOP["on"] = False
        CLOCK.update(target=None, base=None)
        err = _roon_cmd("from_here", z["id"], int(data.get("id", 0)))
    elif do == "settings":
        s = {k: bool(data[k]) for k in ("shuffle", "auto_radio") if k in data}
        if data.get("loop") in ("loop", "loop_one", "disabled"):
            s["loop"] = data["loop"]
        if not s:
            return {"ok": False, "error": "bad_request"}
        err = _roon_cmd("settings", z["id"], s)
    else:
        return {"ok": False, "error": "bad_request"}
    return {"ok": not err, "error": "roon_say", "detail": str(err or "")}


# Test tracks: a track and the passage that shows something ("voice", "deep bass"), one tap away.
TRACKS_FILE = os.path.join(HERE, "test_tracks.json")


def test_tracks() -> list:
    d = _read_json(TRACKS_FILE, [])
    return [t for t in d if isinstance(t, dict) and t.get("id") and t.get("title")] if isinstance(d, list) else []


def _plain(s: str) -> str:
    return re.sub(r"[\W_]+", "", str(s).lower())


def _find_track(z: dict, t: dict):
    """The library entry of a test track: (item key, "") or ("", error). Roon has no lasting ids, so
    search again; title must be the same, album or artist must fit."""
    ask = lambda **a: _roon_ask("browse", z["id"], dict(a, hierarchy="search", session="tracks"))
    want, names = _plain(t["title"]), [_plain(x) for x in re.split(r"[/,;&]", t.get("artist", "")) if _plain(x)]
    for text in (f"{t['title']} {t.get('artist', '').split('/')[0]}".strip(), t["title"]):
        err, d = ask(input=text, pop_all=True)
        if err:
            return "", str(err)
        lists = [i for i in d.get("items", []) if i["hint"] == "list" and re.search(r"(?i)track|曲目|歌曲|單曲|单曲", i["title"])]
        if not lists:
            continue
        err, d = ask(item_key=lists[0]["key"])
        if err:
            return "", str(err)
        hits = [i for i in d.get("items", []) if _plain(i["title"]) == want]
        good = [i for i in hits if t.get("album") and _plain(t["album"]) in _plain(i["subtitle"])] \
            or [i for i in hits if any(n in _plain(i["subtitle"]) for n in names)] or (hits if len(hits) == 1 else [])
        same = [i for i in good if i["image"] and i["image"] == t.get("image")]
        if good:
            return (same or good)[0]["key"], ""
    return "", "not_found"


def tracks_cmd(data: dict) -> dict:
    do, ts = str(data.get("do", "")), test_tracks()
    save = lambda x: _write_json(TRACKS_FILE, x[:200])
    if do == "add":
        z, err = _music_zone()
        if err:
            return {"ok": False, "error": err}
        if not z["title"]:
            return {"ok": False, "error": "roon_idle"}
        on = LOOP["on"] and LOOP["zone"] == z["id"]
        a = float(data.get("start", LOOP["start"] if on else _zone_pos(z)))
        b = float(data.get("end", _loop_end() if on else 0))
        ts.insert(0, {"id": str(int(time.time() * 1000)), "note": str(data.get("note", "")).strip()[:40], "title": z["title"], "artist": z["artist"],
                      "album": z.get("album", ""), "image": z.get("image", ""), "start": round(a), "end": round(b) if b > a + 4 else 0})
        with _FILE_LOCK:
            save(ts)
        return {"ok": True, "tracks": ts}
    t = next((x for x in ts if x["id"] == str(data.get("id", ""))), None)
    if not t:
        return {"ok": False, "error": "bad_request"}
    if do == "delete":
        ts.remove(t)
    elif do == "edit":
        for k in ("start", "end"):
            if k in data:
                t[k] = max(0, round(float(data[k])))
        if "note" in data:
            t["note"] = str(data["note"]).strip()[:40]
        if t["end"] and t["end"] < t["start"] + 5:
            return {"ok": False, "error": "bad_request"}
    elif do == "play":
        return _play_test_track(dict(t, end=t["end"] or t["start"] + 25) if data.get("blind") else t, bool(data.get("loop")))
    else:
        return {"ok": False, "error": "bad_request"}
    with _FILE_LOCK:
        save(ts)
    return {"ok": True, "tracks": ts}


def _play_test_track(t: dict, loop: bool) -> dict:
    if BLIND["active"]:
        return {"ok": False, "error": "blind"}
    z, err = _music_zone()
    if err:
        return {"ok": False, "error": err}
    LOOP["on"] = False
    if _plain(z["title"]) != _plain(t["title"]) or z["state"] == "stopped":
        key, err = _find_track(z, t)
        if err:
            return {"ok": False, "error": "no_track" if err == "not_found" else "roon_say", "detail": err}
        ask = lambda **a: _roon_ask("browse", z["id"], dict(a, hierarchy="search", session="tracks"))
        for _ in range(3):                         # track -> list of actions -> "Play Now"
            err, d = ask(item_key=key)
            if err or not d or "items" not in d:
                break
            acts = [i for i in d["items"] if i["key"] and i["hint"] in ("action", "action_list")]
            now = [i for i in acts if re.search(r"(?i)play now|立即播放|现在播放|現在播放", i["title"])] or acts
            if not now:
                err = "no action"
                break
            key = now[0]["key"]
        if err:
            return {"ok": False, "error": "roon_say", "detail": str(err)}
        CLOCK.update(target=None, base=None)
        if not wait_for(lambda: _plain(ROON["zones"].get(z["id"], {}).get("title", "")) == _plain(t["title"])
                        and ROON["zones"][z["id"]]["state"] == "playing", 15):
            return {"ok": False, "error": "roon_say", "detail": "timeout"}
    else:
        if z["state"] != "playing":
            _roon_cmd("control", z["id"], "play")
    z = ROON["zones"].get(z["id"], z)
    if t["start"]:
        time.sleep(0.4)
        _roon_seek(z["id"], t["start"])
    if loop and t["end"]:
        LOOP.update(on=True, zone=z["id"], start=float(t["start"]), len=max(5, t["end"] - t["start"]), title=z["title"], length=z.get("length"), used=time.time())
    return {"ok": True}


def loop_cmd(data: dict) -> dict:
    action = str(data.get("action", ""))
    if action == "stop":
        LOOP["on"] = False
        return {"ok": True, "roon": roon_state()}
    if not ROON_ON or not ROON["paired"]:
        return {"ok": False, "error": "roon_pair"}
    if action in ("range", "seek"):
        if BLIND["active"] and action == "seek":
            return {"ok": False, "error": "bad_request"}
        z = _loop_zone() or _pick_zone()
        if not z or not z["can_seek"]:
            return {"ok": False, "error": "roon_idle"}
        length = z.get("length") or 0
        start = max(0.0, float(data.get("start", 0)))
        if action == "seek":
            return {"ok": not _roon_seek(z["id"], min(start, max(0, length - 1))), "error": "refused"}
        n = float(data.get("end", 0)) - start
        if n < 5 or (length and start + n > length + 1):
            return {"ok": False, "error": "bad_request"}
        with AB_LOCK:
            moved = round(start) != round(LOOP["start"]) or not LOOP["on"]
            LOOP.update(on=True, zone=z["id"], start=float(round(start)), len=max(5, round(n)), title=z["title"],
                        length=z.get("length"), used=time.time())
            if moved and z["state"] == "playing":         # let the new start be heard at once
                _roon_seek(z["id"], LOOP["start"])
        return {"ok": True, "roon": roon_state()}
    if action == "zone":
        if name_ok(data.get("zone")):
            d = prefs()
            d["roon_zone"] = str(data["zone"])
            with _FILE_LOCK:
                _write_json(PREFS_FILE, d)
            LOOP["on"] = False
            return {"ok": True, "roon": roon_state()}
        return {"ok": False, "error": "bad_request"}
    if action == "start":
        n = int(data.get("len", LOOP["len"]))
        if not 5 <= n <= 3600:
            return {"ok": False, "error": "bad_request"}
        try:
            song = _now_playing(hqp('<Status subscribe="0"/>')).get("song", "")
        except Exception:
            song = ""
        z = _pick_zone(song)
        if not z:
            return {"ok": False, "error": "roon_zone"}
        if z["state"] != "playing" or not z["can_seek"]:
            return {"ok": False, "error": "roon_idle"}
        keep = LOOP["on"] and LOOP["zone"] == z["id"] and not data.get("here")
        LOOP["len"] = n
        _loop_set(z, LOOP["start"] if keep else _zone_pos(z))
        LOOP.update(on=True, zone=z["id"], used=time.time())
        log(f"loop: {LOOP['start']:.0f} s + {n} s in {z['name']}")
        return {"ok": True, "roon": roon_state()}
    return {"ok": False, "error": "bad_request"}


def name_ok(n) -> bool:
    return any(z["name"] == n for z in ROON["zones"].values())


WATCHED = [0.0]        # when a page last asked for the status


def _save_lead():
    d, lead = prefs(), CLOCK["lead"]
    if lead and abs(lead - float(d.get("roon_lead", 0) or 0)) > 0.3:
        d["roon_lead"] = round(lead, 2)
        with _FILE_LOCK:
            _write_json(PREFS_FILE, d)


def _loop_loop():
    while True:
        time.sleep(0.15 if LOOP["on"] else 0.5)
        z = _loop_zone() or _pick_zone()
        if z and z["state"] == "playing" and (LOOP["on"] or time.time() - WATCHED[0] < 6):
            pos = _hqp_pos()[1]
            if pos is not None:
                _clock_feed(pos, z)
        if not LOOP["on"]:
            continue
        z = _loop_zone()
        if not z or time.time() - LOOP["used"] > LOOP_IDLE:
            LOOP["on"] = False
            log("loop: ended")
            continue
        if z["state"] != "playing" or time.time() < LOOP["quiet"] or not AB_LOCK.acquire(blocking=False):
            continue
        try:
            if (z["title"], z.get("length")) != (LOOP["title"], LOOP["length"]):
                _loop_set(z, _zone_pos(z))          # another track: loop from where it is now
            pos = _zone_pos(z)
            if pos >= _loop_end() or pos < LOOP["start"] - 3:
                _save_lead()
                _roon_seek(z["id"], LOOP["start"])
        finally:
            AB_LOCK.release()


BLIND_ORIG = os.path.join(HERE, "blind_orig.json")
BLIND_IDLE = 30 * 60      # a forgotten blind test ends by itself and puts the setting back


def _keep_orig():
    """Remember the setting from before the test, in case this service stops in the middle."""
    try:
        vol = BLIND["vol"] if BLIND.get("vol") is not None else float(hqp("<State/>").get("volume", "0") or 0)
        with _FILE_LOCK:
            _write_json(BLIND_ORIG, {"orig": BLIND["orig"], "vol": vol, "time": time.time(), "profile": load_last()})
    except Exception as e:
        log(f"blind: {e}")


def _blind_guard():
    old = _read_json(BLIND_ORIG, None)
    while True:
        time.sleep(5)
        try:
            if old and not BLIND["active"] and control_up():
                it = str(old.get("orig", ""))
                if time.time() - float(old.get("time", 0)) < 86400 and it and old.get("profile") == load_last():
                    hqp(f'<Volume value="{float(old["vol"]):.1f}"/>')
                    r = set_eq(it[3:]) if it.startswith("eq:") else _blind_set(it)
                    log(f"blind: put back the setting from before an interrupted test ({r.get('ok')})")
                old = None
                os.remove(BLIND_ORIG)
            if BLIND["active"]:
                old = None
                if time.time() - BLIND["used"] > BLIND_IDLE and not AUTO["on"]:
                    log("blind: nobody there for 30 minutes")
                    blind({"action": "end"})
                    LOOP["on"] = False
        except Exception as e:
            old = None
            log(f"blind guard: {e}")


def blind(data: dict) -> dict:
    action = str(data.get("action", ""))
    if action == "start":
        a, b = str(data.get("a", "")), str(data.get("b", ""))
        mlist, cur = matrix_info()
        if a == b:
            return {"ok": False, "error": "bad_request"}
        if a.startswith("eq:") and b.startswith("eq:"):
            base = split_eq(cur)[0]
            sides = []
            for it in (a, b):
                s = eqlab.clean(it[3:])
                if s is None:
                    return {"ok": False, "error": "bad_request"}
                eff = eq_target(base, mlist, s)[1]
                if s and not eff:
                    return {"ok": False, "error": "no_eq" if base + EQ_SEP + "ieq" not in mlist else "same_eq"}
                sides.append(eff)
            if sides[0] == sides[1]:
                return {"ok": False, "error": "same_eq"}
            orig = "eq:" + wanted_eq()
            BLIND.update(base=base, fx=any(eqlab.has_fx(eqlab.parse(s)) for s in sides))
            try:
                vol = float(hqp("<State/>").get("volume", "0"))
                vmax = float(hqp("<VolumeRange/>").get("max", "0"))
                base_v = min(vol - eq_store()["applied"], vmax - max(_eq_comp(a), _eq_comp(b)))
            except Exception:
                vol = base_v = None
            if BLIND["active"] and BLIND.get("vol") is not None:
                vol = BLIND["vol"]
            BLIND.update(vol=vol, vol_base=base_v)
        elif a.startswith("dsp:") and b.startswith("dsp:"):
            o = options()
            pa, pb = _combo_parse(a), _combo_parse(b)
            if not pa or not pb or not pa[3] or not pb[3] or not _combo_check(pa) or not _combo_check(pb):
                return {"ok": False, "error": "no_combo"}
            orig = BLIND["orig"] if BLIND["active"] else o["combo"]
            if not orig:
                return {"ok": False, "error": "hqp_down"}
            BLIND["gap"] = pa[3:] != pb[3:]
            if BLIND["active"] and BLIND.get("vol") is not None:
                try:
                    hqp(f'<Volume value="{BLIND["vol"]:.1f}"/>')
                except Exception:
                    pass
            BLIND.update(vol=None, vol_base=None, fx=False)
        elif a in mlist and b in mlist:
            orig = split_eq(cur)[0]
            if BLIND["active"] and BLIND.get("vol") is not None:
                try:
                    hqp(f'<Volume value="{BLIND["vol"]:.1f}"/>')
                except Exception:
                    pass
            BLIND.update(vol=None, vol_base=None, fx=False)
        else:
            return {"ok": False, "error": "bad_request"}
        if not a.startswith("dsp:"):
            BLIND["gap"] = False
        BLIND.update(active=True, a=a, b=b, orig=BLIND["orig"] if BLIND["active"] else orig, picks=[],
                     gap_len=None, lat={}, last="", timed=False)
        BLIND.update(abx=data.get("mode") == "abx", late=data.get("reveal") != "each", shown=False, used=time.time())
        _keep_orig()
        r = _calibrate()
        if not r.get("ok"):
            blind({"action": "end"})
            return r
        _blind_round()
        log(f"blind: start {a} / {b}")
        return {"ok": True, "blind": blind_state()}
    if not BLIND["active"]:
        return {"ok": False, "error": "no_blind"}
    which = str(data.get("which", ""))
    if action == "play":
        if which not in BLIND["map"]:
            return {"ok": False, "error": "bad_request"}
        auto_cmd({})
        r = _blind_play(which)
        if not r.get("ok"):
            return r
        return {"ok": True, "blind": blind_state()}
    if action == "vote" and BLIND["abx"]:          # which = what the listener takes X for
        if which not in ("A", "B"):
            return {"ok": False, "error": "bad_request"}
        if "X" not in BLIND["heard"]:
            return {"ok": False, "error": "listen_x"}
        auto_cmd({})
        BLIND["used"] = time.time()
        x = BLIND["map"]["X"]
        right = BLIND["map"][which] == x
        BLIND["picks"].append(right)
        _blind_round()
        return {"ok": True, "reveal": None if BLIND["late"] else {"x": x, "right": right}, "blind": blind_state()}
    if action == "vote":
        if which not in ("X", "Y"):
            return {"ok": False, "error": "bad_request"}
        if len(BLIND["heard"]) < 2:
            return {"ok": False, "error": "listen_both"}
        auto_cmd({})
        BLIND["used"] = time.time()
        picked = BLIND["map"][which]
        BLIND["picks"].append(picked)
        reveal = {"picked": picked, "x": BLIND["map"]["X"], "y": BLIND["map"]["Y"]}
        _blind_round()
        return {"ok": True, "reveal": None if BLIND["late"] else reveal, "blind": blind_state()}
    if action in ("result", "resume"):             # show the votes / go on listening
        auto_cmd({})
        BLIND.update(shown=action == "result", used=time.time())
        return {"ok": True, "blind": blind_state()}
    if action == "end":
        auto_cmd({})
        with AB_LOCK:                              # let a switch under way finish first
            BLIND["shown"] = True
        st = blind_state()
        n = len(BLIND["picks"])
        res = {"abx": True, "a": BLIND["a"], "b": BLIND["b"], "right": st["right"], "n": n, "p": round(st["p"], 4),
               "time": time.strftime("%Y-%m-%d %H:%M")} if BLIND["abx"] else {"a": BLIND["a"], "b": BLIND["b"], "a_votes": st["a_votes"], "b_votes": st["b_votes"], "n": n,
               "p": round(blind_p(st["a_votes"], n), 4), "time": time.strftime("%Y-%m-%d %H:%M")}
        if n:
            with _FILE_LOCK:
                _write_json(BLIND_FILE, (blind_history() + [res])[-20:])
        keep = str(data.get("keep", ""))
        target = keep if keep in (BLIND["a"], BLIND["b"]) else BLIND["orig"]
        vol = BLIND.get("vol")
        BLIND.update(active=False, abx=False, map={}, playing="", vol=None, vol_base=None, gap=False, gap_len=None)
        try:                                       # the chosen passage stays for the next test
            os.remove(BLIND_ORIG)
        except OSError:
            pass
        log(f"blind: end {res}, now {target}")
        try:
            if vol is not None:
                hqp(f'<Volume value="{vol:.1f}"/>')
            if target.startswith("eq:"):
                set_eq(target[3:])
            elif target.startswith("dsp:"):
                set_combo(target)
            elif target:
                set_matrix(target)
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


# ---------- Analog Workshop (folder vst): live VST effects between Roon and HQPlayer. A program of its own on this
# computer (127.0.0.1 only); the page /vst reaches it through here, with the same password as everything else.

VST_DIR = os.path.join(HERE, "vst")


def _vst_python() -> str:
    """The Python for the workshop: one of its own (vst\\env), else ours when the packages it needs are there."""
    own = os.path.join(VST_DIR, "env", "Scripts", "python.exe")
    if os.path.isfile(own):
        return own
    exe = os.path.join(os.path.dirname(sys.executable), "python.exe")
    packed = "pedalboard_native.cp%d%d-win_amd64.pyd" % sys.version_info[:2]
    have = os.path.isfile(os.path.join(VST_DIR, "packages", packed)) or \
        all(importlib.util.find_spec(x) for x in ("pedalboard_native", "numpy"))
    return exe if have and os.path.isfile(exe) else ""


VST_PY = _vst_python()
VST_PORT = int(CFG["vst_port"])
VST_URL = f"http://127.0.0.1:{VST_PORT}"
VST_OK = bool(VST_PY) and os.path.isfile(os.path.join(VST_DIR, "engine.py"))
VSTW = {"up": False, "zone": "VST", "t0": 0.0, "brief": None, "at": 0.0, "fails": 0}
VST_LOCK = threading.Lock()


def _vst_ask(path: str, data=None, timeout: float = 5) -> tuple:
    """(code, body) of the workshop's answer; OSError when it is not running."""
    req = urllib.request.Request(VST_URL + path, None if data is None else json.dumps(data).encode("utf-8"),
                                 {"Content-Type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _vst_port() -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", VST_PORT)) == 0
    finally:
        s.close()


def vst_start() -> dict:
    if not VST_OK:
        return {"ok": False, "error": "vst_missing"}
    with VST_LOCK:
        if not _vst_port() and time.time() - VSTW["t0"] > 8:
            VSTW["t0"] = time.time()
            ip = str(ROON.get("addr") or "").split(":")[0]
            env = dict(os.environ, HQPR_HQP_PORT=str(CFG["control_port"]))
            if CFG["vst3_folder"]:
                env["HQPR_VST3"] = str(CFG["vst3_folder"])
            subprocess.Popen([VST_PY, "-X", "utf8", "-s", os.path.join(VST_DIR, "engine.py"),
                              str(CFG["vst_roon"]) or "auto" + ("," + ip if ip else ""), str(VST_PORT)], env=env,
                             cwd=VST_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.ABOVE_NORMAL_PRIORITY_CLASS)
            log("workshop: started")
    return {"ok": True}


def vst_power(on: bool) -> dict:
    """The page's start and stop buttons; the choice also counts for the next start of the computer."""
    if on:
        VSTW["fails"] = 0
        r = vst_start()
    else:
        r = {"ok": True}
        try:
            _vst_ask("/set", {"do": "quit"})
        except OSError:
            pass
        VSTW.update(up=False, brief=None, t0=0.0)
        log("workshop: stopped")
    if r["ok"]:
        d = prefs()
        d["vst"] = bool(on)
        with _FILE_LOCK:
            _write_json(PREFS_FILE, d)
    return r


def vst_brief():
    """One line for the home page: None when the module is not installed."""
    return {"up": VSTW["up"], "on": VSTW["brief"], "other": _vst_other()} if VST_OK else None


def _vst_loop():
    if not VST_OK:
        return
    last = time.time()
    while True:
        try:
            up = False
            if _vst_port():
                d = json.loads(_vst_ask("/info", timeout=3)[1])
                up = True
                VSTW.update(zone=d.get("zone") or "VST", brief=[[q["st"], q["n"], q["v"], q["pic"]] for q in
                            (dict(v, st=k) for k, v in d["sel"].items() if v["on"])] if d["on"] else [])
                if VSTW["fails"] and time.time() - VSTW["t0"] > 120:
                    VSTW["fails"] = 0
            elif prefs().get("vst") is True and VSTW["fails"] < 4 and time.time() - VSTW["t0"] > 25:
                VSTW["fails"] += 1                 # after a start of the computer, or when it ended by itself
                vst_start()
            VSTW["up"] = up
        except Exception as e:
            VSTW["up"] = False
            if time.time() - last > 60:
                last = time.time()
                log(f"workshop: {type(e).__name__}: {e}")
        time.sleep(2 if VSTW["up"] or time.time() - VSTW["t0"] < 30 else 5)


# ---------- Phone casting (cast.py): lets QQ Music, NetEase, Bilibili and other DLNA apps find HQPlayer. Also a
# program of its own, so that a restart of the remote does not interrupt the music.

CAST_FILE = os.path.join(HERE, "cast.py")
CAST_PORT = int(CFG["cast_port"])
CAST_OK = os.path.isfile(CAST_FILE)
CAST = {"up": False, "hq": False, "ffmpeg": False, "other": False, "t0": 0.0, "fails": 0}
_CAST_WAKE = threading.Event()


def _cast_ask(path: str):
    """The answer of the casting program, None when it is not running."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CAST_PORT}{path}", timeout=3) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


CASTING = {"t": 0.0}                 # when a song from a phone was last playing


def phone_now(stt, now: dict):
    """The song a phone is casting, for the card on top; None when something else plays. Between two songs the card
    stays with the phone for a moment ("waiting"): its app sends the next song only when the last one is over."""
    m = CAST_OK and next((re.search(rf":{CAST_PORT}/m/(\d+)", c.get("uri", "")) for c in stt if c.get("uri")), None)
    over = lambda d: {"title": d["title"], "artist": d["artist"], "album": d["album"], "app": d["app"], "image": f"cast{d['no']}t{d['t']}" if d["art"] else "",
                      "length": 0, "pos": 0, "playing": False, "can_seek": False, "waiting": True}
    if stt.get("state") not in ("1", "2"):
        d = _cast_ask("/now") if time.time() - CASTING["t"] < 25 else None
        if not d or not d.get("no") or d.get("done"):
            CASTING["t"] = 0.0
            return None
        return over(d)
    CASTING["t"] = time.time() if m else 0.0
    if not m:
        return None
    d = _cast_ask("/now") or {}
    if str(d.get("no")) != m[1]:                               # the casting program was restarted meanwhile
        d = {}
    fx = d.get("fx")
    if fx:                                                     # through the workshop: HQPlayer's time is not the song's
        now = {**now, "length": fx["dur"], "position": min(fx["at"] + max(0.0, now["position"] - fx["v"]), fx["dur"])}
    if d.get("next"):                                          # "next" was pressed, the app is sending a new song
        return over(d)
    return {"title": d.get("title") or now.get("song") or "", "artist": d.get("artist") or now.get("artist") or "",
            "album": d.get("album") or now.get("album") or "", "app": d.get("app") or "", "image": f"cast{m[1]}t{d['t']}" if d.get("art") else "",
            "length": now["length"], "pos": now["position"], "playing": stt.get("state") == "2", "can_seek": now["length"] > 0,
            "no": int(m[1]), "file": d.get("file")}


def phone_cmd(data: dict) -> dict:
    """The card's buttons while a phone is casting. "next" ends the song: the app then sends its next one itself."""
    cmd = str(data.get("cmd", ""))
    if cmd == "curve":                                         # the treble curve for the page about the song's file
        return {"ok": True, **(_cast_ask("/curve") or {})}
    if cmd not in ("play", "pause", "seek", "next", "previous"):
        return {"ok": False, "error": "bad_request"}
    if BLIND["active"] or SWITCHING["to"]:
        return {"ok": False, "error": "blind"}
    stt = hqp('<Status subscribe="0"/>')
    p = phone_now(stt, _now_playing(stt))
    if not p or p.get("waiting") or (cmd in ("seek", "next") and not p["can_seek"]):
        return {"ok": False, "error": "phone_idle"}
    end = max(0, int(p["length"]) - 3)                         # the app needs a second to notice where the song is
    pos = {"next": int(p["length"]), "previous": 0}.get(cmd, max(0, min(float(data.get("pos") or 0), end)))
    for c in ["seek"] + ([] if p["playing"] else ["play"]) if cmd == "previous" else [cmd]:
        r = urllib.request.Request(f"http://127.0.0.1:{CAST_PORT}/do", json.dumps({"cmd": c, "pos": pos}).encode(),
                                   {"Content-Type": "application/json", "X-HQP": "1"})
        try:
            urllib.request.urlopen(r, timeout=8).read()
        except OSError as e:
            return {"ok": False, "error": "refused", "detail": str(e)[:100]}
    return {"ok": True}


def cast_brief():
    return {k: CAST[k] for k in ("up", "hq", "ffmpeg", "other")} if CAST_OK else None


def _cast_loop():
    if not CAST_OK:
        return
    while True:
        try:
            want, d = prefs()["cast"], _cast_ask("/info")
            other = bool(d) and os.path.normcase(d.get("home") or "") != os.path.normcase(HERE)
            if other:                              # another copy of HQP Remote is casting: leave it alone
                d = None
            if d and (not want or (d.get("code") != int(os.path.getmtime(CAST_FILE)) and d.get("idle"))):
                _cast_ask("/quit")                 # switched off, or updated
                log("casting: stopped")
                CAST.update(t0=0.0, fails=0)
                d = None
                time.sleep(4)
            if want and not d and not other and CAST["fails"] < 5 and time.time() - CAST["t0"] > 20:
                CAST.update(t0=time.time(), fails=CAST["fails"] + 1)
                subprocess.Popen([sys.executable, "-X", "utf8", "-I", CAST_FILE, str(CAST_PORT)], cwd=HERE,
                                 env=dict(os.environ, HQPR_HQP_PORT=str(CFG["control_port"]), HQPR_VST_PORT=str(VST_PORT)), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
                log("casting: started")
                time.sleep(2)
                d = _cast_ask("/info")
            if d and time.time() - CAST["t0"] > 120:
                CAST["fails"] = 0
            CAST.update(up=bool(d), hq=bool(d and d.get("hq")), ffmpeg=bool(d and d.get("ffmpeg")), other=other)
        except Exception as e:
            CAST.update(up=False, hq=False)
            log(f"casting: {type(e).__name__}: {e}")
            time.sleep(60)
        _CAST_WAKE.wait(5)
        _CAST_WAKE.clear()


def prefs() -> dict:
    d = _read_json(PREFS_FILE, {})
    d = d if isinstance(d, dict) else {}
    if d.get("ready_mode") not in READY_MODES:
        d["ready_mode"] = "phone"
    if not isinstance(d.get("ready_profile"), str):
        d["ready_profile"] = ""
    d["eco"] = d.get("eco") is True
    d["cast"] = d.get("cast") is True          # off until somebody wants it: it opens a port to the home network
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
    if "eco" in data:
        d["eco"] = data["eco"] is True
    if "cast" in data:
        d["cast"] = data["cast"] is True
        CAST["fails"] = 0
    with _FILE_LOCK:
        _write_json(PREFS_FILE, d)
    if "eco" in data:
        _ECO["key"] = None                                     # decide again
        _MON_WAKE.set()
    if "cast" in data:
        _CAST_WAKE.set()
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
    "/start": ("start.html", "text/html; charset=utf-8"),
    "/filters.json": ("filters.json", "application/json; charset=utf-8"),
    "/manifest.json": ("manifest.json", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/opra_logo.png": ("opra_logo.png", "image/png"),
    "/app.apk": ("HQPRemote.apk", "application/vnd.android.package-archive"),
}


# ---------------------------------------------------------------- the page that the installer opens

PHONE = {"seen": False}


def lan_ips() -> list[str]:
    """This PC's addresses in the home network, the one of the default route first."""
    out = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))        # sends nothing, only asks Windows for the route
            out.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        out += sorted(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return [a for a in dict.fromkeys(out) if not a.startswith(("127.", "169.254.", "0."))]


def start_info() -> dict:
    try:
        n = sum(f.lower().endswith(".xml") for f in os.listdir(os.path.join(CFG["settings_dir"], "cfgs")))
    except OSError:
        n = 0
    return {"ok": True, "urls": [f"http://{a}:{int(CFG['port'])}" for a in lan_ips()], "phone": PHONE["seen"], "profiles": n,
            "hqplayer": bool(EXE) and os.path.isfile(EXE), "roon": (2 if ROON["paired"] else 1) if ROON_ON else 0}


class Handler(BaseHTTPRequestHandler):
    server_version = "HQPRemote/" + VERSION

    def log_message(self, *a):
        pass

    def _send(self, code, body: bytes, ctype: str, cache: str = "no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _failed(self, e):
        """An error nobody expected: write down what and where, or it can never be found again."""
        c = calc_now()
        if c:
            return self._json({"ok": False, "error": "calc", "calc": c})
        at = traceback.extract_tb(e.__traceback__)[-1]
        log(f"error in {self.path.split('?')[0]}: {type(e).__name__}: {e} ({os.path.basename(at.filename)}:{at.lineno})")
        return self._json({"ok": False, "error": "server", "detail": f"{type(e).__name__}: {e}"}, 500)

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
        if path == "/api/start":               # for the page on this PC only
            if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                return self._send(403, b"forbidden", "text/plain")
            return self._json(start_info())
        if path == "/" and not PHONE["seen"] and self.client_address[0] not in ["127.0.0.1"] + lan_ips():
            PHONE["seen"] = True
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
        if path in ("/api/queue", "/api/tracks", "/api/history"):
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            try:
                return self._json(queue_state() if path == "/api/queue" else history() if path == "/api/history" else {"ok": True, "tracks": test_tracks()})
            except Exception as e:
                return self._failed(e)
        if path == "/api/eqcurve":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            q = parse_qs(urlsplit(self.path).query)
            return self._json(eq_curve((q.get("spec") or [""])[0]))
        if path == "/api/cover":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            q = parse_qs(urlsplit(self.path).query)
            try:
                img = cover((q.get("key") or [""])[0], int((q.get("s") or ["200"])[0]))
            except Exception as e:
                log(f"cover: {e}")
                return self._send(502, b"", "text/plain")
            return self._send(200, img[1], img[0], "private, max-age=604800") if img else self._send(404, b"", "text/plain", "private, max-age=3600")
        if path == "/api/alerts":
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            q = parse_qs(urlsplit(self.path).query)
            try:
                since = int((q.get("since") or ["-1"])[0])
            except ValueError:
                since = -1
            return self._json(alerts_since(since, (q.get("boot") or [""])[0]))
        if path == "/vst" and VST_OK:
            with open(os.path.join(VST_DIR, "page.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path.startswith("/api/vst/") and VST_OK:
            m = re.fullmatch(r"/api/vst/(photos/[a-z0-9]+\.jpg|photos/CREDITS\.txt|serif\.woff)", path)
            if m:                               # pictures of the page: nothing personal, and CSS cannot send a password
                fn = os.path.join(VST_DIR, *m.group(1).split("/"))
                if not os.path.isfile(fn):
                    return self._send(404, b"", "text/plain")
                with open(fn, "rb") as f:
                    return self._send(200, f.read(), {"g": "image/jpeg", "t": "text/plain; charset=utf-8", "f": "font/woff"}[fn[-1]], "private, max-age=86400")
            if not self._pin_ok():
                return self._json({"ok": False, "error": "pin"}, 401)
            if path in ("/api/vst/info", "/api/vst/unit"):
                try:
                    code, body = _vst_ask(self.path[8:]) if VSTW["up"] or _vst_port() else (0, b"")
                except OSError:
                    code = 0
                return self._send(code, body, "application/json; charset=utf-8") if code else \
                    self._json({"ok": False, "error": "vst_down", "starting": time.time() - VSTW["t0"] < 25})
        if path.startswith("/brand/"):          # logos of the makers and universities: only if the folder is there
            m = re.fullmatch(r"/brand/([a-z]+)", path)
            for ext, ct in (("svg", "image/svg+xml"), ("png", "image/png")) if m else ():
                fn = os.path.join(HERE, "brands", f"{m.group(1)}.{ext}")
                if os.path.isfile(fn):
                    with open(fn, "rb") as f:
                        return self._send(200, f.read(), ct, "private, max-age=86400")
            return self._send(404, b"", "text/plain", "private, max-age=3600")
        if path in ("/font/cinzel.woff", "/font/serif-sc.woff"):          # title letters of the white jade look
            fn = os.path.join(HERE, "fonts", path[6:])
            if os.path.isfile(fn):
                with open(fn, "rb") as f:
                    return self._send(200, f.read(), "font/woff", "private, max-age=604800")
            return self._send(404, b"", "text/plain")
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
                "/api/vst/start": lambda: vst_power(True),
                "/api/vst/stop": lambda: vst_power(False),
                "/api/vst/take": vst_take,
                "/api/vst/set": lambda: json.loads(_vst_ask("/set", data, 20)[1]),
                "/api/set": lambda: set_option(str(data.get("what", "")), int(data.get("index", -1))),
                "/api/volume": lambda: volume(data),
                "/api/matrix": lambda: set_matrix(name),
                "/api/plans": lambda: plans_cmd(data),
                "/api/filters_update": lambda: filters_update(),
                "/api/scenes/save": lambda: save_scene(name),
                "/api/scenes/delete": lambda: delete_scene(name),
                "/api/scenes/apply": lambda: apply_scene(name),
                "/api/schedules": lambda: save_schedules(data.get("schedules")),
                "/api/power": lambda: power(str(data.get("action", "")), data.get("minutes")),
                "/api/toggle": lambda: set_toggle(str(data.get("prefix", "")), str(data.get("matrix", "")),
                                                  data.get("on")),
                "/api/hqp": lambda: hqp_app(str(data.get("action", ""))),
                "/api/blind": lambda: blind(data),
                "/api/ab": lambda: (auto_cmd({}), ab_switch(name, str(data.get("tag", ""))[:1]))[1],
                "/api/auto": lambda: auto_cmd(data),
                "/api/loop": lambda: loop_cmd(data),
                "/api/play": lambda: play_cmd(str(data.get("cmd", ""))),
                "/api/phone": lambda: phone_cmd(data),
                "/api/restore": lambda: restore_profile(),
                "/api/save_as": lambda: save_as_profile(name),
                "/api/music": lambda: music_cmd(data),
                "/api/tracks": lambda: tracks_cmd(data),
                "/api/history": lambda: history(data),
                "/api/prefs": lambda: save_prefs(data),
                "/api/ready": lambda: ready("phone"),
                "/api/eq": lambda: eq_cmd(data),
                "/api/phones": lambda: phones_cmd(data),
                "/api/kind": lambda: set_kind(data),
                "/api/eq_install": lambda: eq_install(),
                "/api/combo": lambda: set_combo(name),
                "/api/dsp": lambda: set_dsp(data),
                "/api/combo_probe": lambda: probe_lists(),
            }
            if self.path in routes:
                r = routes[self.path]()
                if isinstance(r, dict) and r.get("error") == "bad_request" and not r.get("ok"):
                    log(f"bad request: {self.path} {json.dumps(data, ensure_ascii=False)[:200]}")
                    r["detail"] = self.path.rsplit("/", 1)[-1]
                return self._json(r)
        except Exception as e:
            return self._failed(e)
        self._json({"ok": False, "error": "unknown"}, 404)


def main():
    port = int(CFG["port"])
    try:                                       # for an HQPlayer that is started by hand
        _eq_files()
    except Exception as e:                     # the remote must start in any case
        print(f"eq files: {e}", file=sys.stderr)
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=_bridge_loop, daemon=True).start()
    threading.Thread(target=_sched_loop, daemon=True).start()
    threading.Thread(target=_power_loop, daemon=True).start()
    threading.Thread(target=_output_loop, daemon=True).start()
    threading.Thread(target=_pw_loop, daemon=True).start()
    threading.Thread(target=_monitor_loop, daemon=True).start()
    threading.Thread(target=_boot_ready, daemon=True).start()
    threading.Thread(target=_vst_loop, daemon=True).start()
    threading.Thread(target=_cast_loop, daemon=True).start()
    threading.Thread(target=_blind_guard, daemon=True).start()
    threading.Thread(target=conv_peaks, daemon=True).start()
    if roon_available():
        threading.Thread(target=_roon_loop, daemon=True).start()
        threading.Thread(target=_loop_loop, daemon=True).start()
    print(f"HQP Remote {VERSION} on port {port}; HQPlayer: {EXE or 'not found'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
