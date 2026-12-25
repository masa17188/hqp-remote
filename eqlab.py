"""Tone EQ for HQP Remote: settings -> filters, headroom, loudness, curves, HQPlayer files.
Author: Marcus17 (Toronto) - https://github.com/masa17188 - License: MIT

How it reaches HQPlayer: every matrix profile gets a few extra copies ("slots") whose pipelines
end with a small text file in the format of Room EQ Wizard. HQPlayer reads that file again each
time a matrix profile is selected, so any EQ can be used without a restart. The original matrix
profiles stay as they are: "natural" is simply the original one.

Slots of a profile "Room":   Room +eq     filters on left and right
                             Room +mix    the same, plus some of the other channel (mono, narrower)
                             Room +wide   the same, minus some of the other channel (wider)
                             Room +mono   like +mix with cross-feed off (only where it is on)
                             Room +ieq, +imix, +iwide, +imono   the same with inverted polarity
                             Room +fx     four impulse responses (virtual speakers, concert hall)
                             Room +fxh    the same with cross-feed off (only where it is on)

Standard library only.
"""
import functools
import array
import cmath
import json
import math
import os
import re
import struct
import threading
import time
import xml.etree.ElementTree as ET

SEP = " +"
SLOTS = ("eq", "mix", "wide", "mono", "ieq", "imix", "iwide", "imono", "fx", "fxh")
MAIN, CROSS = "main.txt", "cross.txt"
FX = ("fx_LL.wav", "fx_RR.wav", "fx_RL.wav", "fx_LR.wav")       # input X to output Y, in pipeline order
SPATIAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spatial")

# ---------------------------------------------------------------- settings
# A setting is a dict of the values that are not 0, written as "tilt=1,ess=-2" ("" = natural).

STEPS = {                       # dB for step 1..5
    "tilt": (0.5, 1, 1.5, 2.5, 4),
    "bass": (1, 2, 3.5, 5, 7),
    "body": (0.5, 1, 1.75, 2.75, 4),
    "pres": (0.5, 1, 1.75, 2.75, 4),
    "ess": (1, 2, 4, 6, 9),
    "air": (0.5, 1, 2, 3, 5),
}
LIMITS = {**{k: (-5, 5) for k in STEPS},
          "cd": (0, 1), "mono": (0, 1), "es": (0, 1), "sub": (0, 1),
          "night": (0, 3), "width": (-5, 5), "bbc": (0, 3), "analog": (0, 3),
          "vs": (0, 3), "hall": (0, 3), "inv": (0, 1), "head": (0, 12), "ctr": (0, 3), "raw": (0, 1)}
WIDE_FC, WIDE_Q = 150, 0.6       # wider only above this frequency: bass stays in the middle
HALL_DB = {1: -21.5, 2: -17.5, 3: -13.5}                 # reverberation about 14, 10, 6 dB below the music
# Clearer centre with two speakers: the sound of the far speaker reaches the ear 0.25 ms late and takes
# away a part around 2 kHz. All-pass filters, different left and right, move the phase of the two
# channels apart there by up to 25, 37, 53 degrees each way: (left, right), (frequency, Q).
CENTRE = {1: (((1750, 1), (4560, 1)), ((2520, 1), (3167, 1))),
          2: (((1500, .7), (5940, 1)), ((2940, .7), (3259, 1))),
          3: (((1400, 1), (6600, 1)), ((3150, 1), (2933, 1)))}
SIDE_DB = {-5: -12, -4: -7.5, -3: -4.5, -2: -2.5, -1: -1.2, 0: 0, 1: 1.2, 2: 2.2, 3: 3.2, 4: 4.5, 5: 6}

BUILTIN = [                     # id, Chinese, English, setting: for a kind of recording or occasion
    ("early_cd", "早期 CD", "Early CD", "tilt=1,body=3"),
    ("historic", "历史录音", "Historic", "body=1,ess=-1,mono=1,sub=1"),
    ("night", "夜间", "Night", "night=2"),
]
# Kinds of music: id, Chinese, English, (light, medium, strong). Any two of them differ clearly at
# the same strength, and each strength from the one before; they only use the knobs and the width.
GENRES = [
    ("orchestra", "交响乐", "Orchestral", ("bass=1,air=2", "bass=2,air=3", "bass=3,air=4")),
    ("strings", "弦乐·室内乐", "Strings", ("body=1,pres=-1,ess=-1", "body=2,pres=-2,ess=-1", "body=3,pres=-3,ess=-2")),
    ("piano", "钢琴", "Piano", ("bass=1,body=1,pres=1", "bass=2,body=2,pres=2", "bass=3,body=3,pres=3")),
    ("opera", "歌剧·合唱", "Opera, choir", ("pres=-1,air=1,width=1", "pres=-2,air=2,width=2", "pres=-3,air=3,width=3")),
    ("chanson", "香颂·人声", "Vocal", ("body=-1,pres=2", "body=-2,pres=3", "body=-3,pres=4")),
    ("jazz", "爵士", "Jazz", ("tilt=2", "tilt=3,bass=1", "tilt=4,bass=2")),
    ("folk", "民谣·吉他", "Folk, guitar", ("bass=-1,body=1,air=1", "bass=-2,body=2,air=2", "bass=-3,body=3,air=3")),
    ("canto", "粤语老歌", "Canto oldies", ("bass=1,body=2,ess=-2", "bass=2,body=3,ess=-3", "bass=3,body=4,ess=-4")),
    ("mandopop", "中文流行", "Mandopop", ("bass=1,pres=1,ess=-2", "bass=1,pres=2,ess=-3", "bass=2,pres=3,ess=-4")),
    ("pop", "欧美流行", "Western pop", ("bass=2,body=-1,pres=1", "bass=3,body=-2,pres=2", "bass=4,body=-3,pres=3")),
    ("rock", "摇滚·电音", "Rock, electro", ("bass=2,body=-1,air=2", "bass=3,body=-2,air=3", "bass=4,body=-3,air=4")),
    ("live", "现场·演唱会", "Live", ("bass=1,body=-1,width=1", "bass=2,body=-2,width=2", "bass=3,body=-3,width=3")),
]
# the presets of versions before 1.1 and what they are now
LEGACY = {"warm": "tilt=3", "orch": "bass=2,air=2", "vocal": "body=-2,pres=3", "pop": "bass=2,air=2",
          "soft": "tilt=3", "bright": "tilt=-3", "full": "body=3", "mono": "mono=1", "stereo": "es=1",
          "night": "night=1", "bass1": "bass=-2", "bass2": "bass=-3", "ess1": "ess=-2", "ess2": "ess=-3"}


def parse(spec: str):
    """'tilt=1,ess=-2' -> {'tilt': 1, 'ess': -2}; None if it is not valid."""
    out = {}
    for part in str(spec or "").split(","):
        if not part:
            continue
        k, _, v = part.partition("=")
        if k not in LIMITS or not re.fullmatch(r"-?[0-9]{1,2}", v) or not LIMITS[k][0] <= int(v) <= LIMITS[k][1]:
            return None
        if int(v):
            out[k] = int(v)
    if not out.get("vs"):
        out.pop("head", None)           # which head: only for the virtual speakers
    return out


def fmt(d: dict) -> str:
    return ",".join(f"{k}={d[k]}" for k in LIMITS if d.get(k))


def clean(spec: str):
    """The one way to write a setting, or None."""
    d = parse(spec)
    return None if d is None else fmt(d)


def step_db(k: str, v: int) -> float:
    if not v:
        return 0.0
    g = STEPS[k][abs(v) - 1] * (1 if v > 0 else -1)
    return g / 2 if k == "ess" and v > 0 else float(g)       # raising sibilance as much would be harsh


def filters(d: dict) -> list:
    """[(type, frequency, gain dB, Q)], types LS HS PK HP."""
    f = []
    g = step_db("tilt", d.get("tilt", 0))
    if g:
        f += [("LS", 250, g, 0.5), ("HS", 4000, -g, 0.5)]
    for k, t, hz, q in (("bass", "LS", 80, 0.71), ("body", "PK", 250, 0.7), ("pres", "PK", 2500, 0.7),
                        ("ess", "PK", 7000, 2.0), ("air", "HS", 10000, 0.71)):
        g = step_db(k, d.get(k, 0))
        if g:
            f.append((t, hz, g, q))
    if d.get("cd"):             # 50/15 us de-emphasis, within 0.01 dB at 44.1 kHz
        f += [("HS", 5029.3, -9.559, 0.4754), ("PK", 8073.5, 0.236, 0.2106)]
    if d.get("night"):          # the ear hears less bass and a little less treble when it is quiet (ISO 226)
        n = d["night"]
        f += [("LS", 120, 3.5 * n, 0.4), ("HS", 10000, 1.0 * n, 0.7)]
    if d.get("bbc"):
        f.append(("PK", 3000, -1.0 * d["bbc"], 0.8))
    if d.get("analog"):
        f.append(("HS", 12000, -1.5 * d["analog"], 0.5))
    if d.get("sub"):            # 24 dB/octave below 20 Hz
        f += [("HP", 20, 0.0, 0.5412), ("HP", 20, 0.0, 1.3066)]
    return f + d.get("+", [])           # "+": the correction of the headphones, added by the server


def side(d: dict) -> float:
    """Gain of the left/right difference: 0 = mono, 1 = unchanged, above 1 = wider (above WIDE_FC)."""
    if d.get("mono"):
        return 0.0
    return 10 ** (SIDE_DB[d.get("width", 0)] / 20) * (0.6 if d.get("es") else 1.0)


def has_fx(d: dict) -> bool:
    return bool(d.get("vs") or d.get("hall") or d.get("ctr"))


def slot(d: dict, crossfeed: bool = False, fx: bool = False) -> str:
    """Which copy of the matrix profile can do this; "" = the profile itself. fx: one with impulse
    responses even if the setting does not need them (see write_files)."""
    if has_fx(d) or fx:
        return "fxh" if crossfeed and (d.get("vs") or d.get("mono")) else "fx"
    w = side(d)
    if d.get("mono"):
        k = "mono" if crossfeed else "mix"
    elif abs(w - 1) > 1e-6:
        k = "mix" if w < 1 else "wide"
    else:
        k = "eq" if filters(d) or d.get("inv") else ""
    return "i" + k if d.get("inv") else k


# ---------------------------------------------------------------- response

def _biquad(t, f0, g, q, fs):
    a = 10 ** (g / 40)
    w = 2 * math.pi * min(f0, fs * 0.49) / fs
    al, c = math.sin(w) / (2 * q), math.cos(w)
    s = 2 * math.sqrt(a) * al
    if t == "PK":
        return (1 + al * a, -2 * c, 1 - al * a), (1 + al / a, -2 * c, 1 - al / a)
    if t == "LS":
        return ((a * ((a + 1) - (a - 1) * c + s), 2 * a * ((a - 1) - (a + 1) * c), a * ((a + 1) - (a - 1) * c - s)),
                ((a + 1) + (a - 1) * c + s, -2 * ((a - 1) + (a + 1) * c), (a + 1) + (a - 1) * c - s))
    if t == "HS":
        return ((a * ((a + 1) + (a - 1) * c + s), -2 * a * ((a - 1) + (a + 1) * c), a * ((a + 1) + (a - 1) * c - s)),
                ((a + 1) - (a - 1) * c + s, 2 * ((a - 1) - (a + 1) * c), (a + 1) - (a - 1) * c - s))
    if t == "AP":
        return (1 - al, -2 * c, 1 + al), (1 + al, -2 * c, 1 - al)
    return ((1 + c) / 2, -(1 + c), (1 + c) / 2), (1 + al, -2 * c, 1 - al)       # HP


def response(flt: list, freqs, fs: float = 44100.0) -> list:
    """dB at each frequency."""
    qs = [_biquad(*f, fs) for f in flt]
    out = []
    for f in freqs:
        z = cmath.exp(-2j * math.pi * f / fs)
        h = 1.0
        for b, a in qs:
            h *= abs((b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z))
        out.append(20 * math.log10(max(h, 1e-6)))
    return out


FREQS = [20 * 1000 ** (i / 119) for i in range(120)]


def _weight(f: float) -> float:
    """How much a third-octave band counts for loudness: typical music x the K curve of ITU-R BS.1770."""
    music = -1.5 * max(0.0, math.log2(f / 1000)) - 6 * max(0.0, math.log2(60 / f))
    k = 4 / (1 + (1700 / f) ** 2) - 10 * math.log10(1 + (38 / f) ** 4)
    return 10 ** ((music + k) / 10)


_WF = [_weight(f) for f in FREQS]


_META = {}


def _meta() -> dict:
    if not _META:
        with open(os.path.join(SPATIAL, "spatial.json"), encoding="ascii") as f:
            _META.update(json.load(f))
    return _META


def _wide_filters(c: float) -> list:
    """1 + c x (the high-pass of the difference), exactly: a shelf, and a dip that corrects its lower corner."""
    a = (1 + c) ** 0.25
    return [("HS", WIDE_FC / a, 20 * math.log10(1 + c), WIDE_Q),
            ("PK", WIDE_FC / (a * a), -10 * math.log10(1 + c), WIDE_Q * a)]


def _matrix(d: dict):
    """How the channels are mixed, at FREQS: (gain of the difference, the most that can come out)."""
    w = side(d)
    if w <= 1:
        return [w] * len(FREQS), [1.0] * len(FREQS)
    c, sd, top = (w - 1) / 2, [], []
    for f in FREQS:
        s = 1j * f / WIDE_FC
        hp = s * s / (s * s + s / WIDE_Q + 1)
        sd.append(abs(1 + 2 * c * hp))
        top.append(abs(1 + c * hp) + abs(c * hp))
    return sd, top


def levels(d: dict) -> dict:
    """headroom: dB taken off so that nothing clips; loud: how much louder (+) or quieter (-) the
    result sounds, headroom included. d["peak"], set by the server: the gain of the room correction
    at FREQS. With it only as much is taken off as is really needed: a correction that turns down,
    and a volume limit below 0 dB, leave room of their own. Without it (not known yet): the full boost."""
    flt = filters(d)
    eq = [max(x, y) for x, y in zip(response(flt, FREQS), response(flt, FREQS, 352800.0))] if flt else [0.0] * len(FREQS)
    sd, top = _matrix(d)
    mid, dif = [1.0] * len(FREQS), [1.0] * len(FREQS)       # power
    if has_fx(d):
        m = _meta()
        if d.get("vs"):
            v = m[f"vs{d['vs']}_{d.get('head', 0)}"]
            mid, dif = v["m"], v["s"]
        if d.get("hall"):
            g, h = 10 ** (HALL_DB[d["hall"]] / 10), m["hall"]
            mid, dif = ([a + g * b for a, b in zip(x, h[k])] for x, k in ((mid, "m"), (dif, "s")))
    out = [e + 20 * math.log10(t) for e, t in zip(eq, top)]
    head = max([0.0] + out)
    need = max([0.0] + [o + p for o, p in zip(out, d["peak"])]) - SPARE["db"] if "peak" in d else head
    # Rooms do not lift one frequency, they make echoes meet: how much higher the peaks get was
    # calculated with loud, music-like signals (FX_PEAK). A volume limit below 0 dB leaves room for a
    # part of it, because HQPlayer does not clip before its volume control (measured).
    fx = [FX_PEAK[k][d[k]] for k in FX_PEAK if d.get(k)]
    if d.get("vs") and d.get("head", 0) in ROOMS:
        fx.append(ROOM_PEAK[d["vs"]])
    if fx:
        head = max(head, need, math.sqrt(head ** 2 + sum(x * x for x in fx)) - SPARE["db"])
    else:
        head = max(0.0, need)
    # the difference is a small part (20 %) of the power of most music
    tot = sum(k * 10 ** (e / 10) * (0.8 * a + 0.2 * b * s * s) for k, e, a, b, s in zip(_WF, eq, mid, dif, sd))
    return {"headroom": round(head, 2), "loud": 10 * math.log10(tot / sum(_WF)) - head}


# ---------------------------------------------------------------- the files HQPlayer reads

def _text(preamp: float, flt: list) -> str:
    out = [f"Preamp: {preamp:.2f} dB"]
    for i, (t, f, g, q) in enumerate(flt, 1):
        if t == "HP":
            out.append(f"Filter {i}: ON HPQ Fc {f:g} Hz Q {q:.4f}")
        else:
            out.append(f"Filter {i}: ON {({'LS': 'LSC', 'HS': 'HSC'}).get(t, t)} Fc {f:g} Hz Gain {g:.3f} dB Q {q:.4f}")
    return "\n".join(out) + "\n"


def replace(src: str, dst: str) -> None:
    """os.replace, but patient: Windows refuses while anybody (this service, HQPlayer, a virus
    scanner) has the old file open."""
    for i in range(60):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if i == 59:
                raise
            time.sleep(0.025)


def _put(folder: str, name: str, data: bytes) -> None:
    p = os.path.join(folder, name)
    with open(p + ".tmp", "wb") as f:
        f.write(data)
    replace(p + ".tmp", p)


def write_files(folder: str, d: dict, fx: bool = False, chained: bool = False) -> None:
    """fx: for the slot with impulse responses even if the setting needs none. Such a slot starts later
    after a switch, so in a blind test both sides have to use one of the same length.
    chained: the matrix profile has a convolution of its own. HQPlayer 6.4 plays two convolutions in
    one pipeline 6.02 dB too low (measured at its output), which is made up for here."""
    os.makedirs(folder, exist_ok=True)
    head, flt, w = levels(d)["headroom"], filters(d), side(d)
    if has_fx(d) or fx:
        write_fx(folder, d, fx)
        _put(folder, MAIN, _text(FX_DB - head + (6.02 if chained else 0.0), flt).encode("ascii"))
        return
    if w > 1:
        c = (w - 1) / 2
        a, b, fa, fb = 1.0, c, flt + _wide_filters(c), flt + [("HP", WIDE_FC, 0.0, WIDE_Q)]
    else:
        a, b, fa, fb = (1 + w) / 2, (1 - w) / 2, flt, flt
    _put(folder, MAIN, _text(20 * math.log10(a) - head, fa).encode("ascii"))
    _put(folder, CROSS, _text(20 * math.log10(b) - head if b > 1e-9 else -120.0, fb).encode("ascii"))


# ---------------------------------------------------------------- virtual speakers, concert hall
# Four impulse responses (each input to each output) hold the room, the width, mono and polarity.
# They are stored 12 dB down so that nothing clips in the file; the text file adds it back.

FX_DB = 12.0
FX_PEAK = {"vs": {1: 3.9, 2: 4.3, 3: 5.0}, "hall": {1: 1.8, 2: 3.2, 3: 4.6}, "ctr": {1: 3.4, 2: 3.8, 3: 3.8}}
ROOMS = (11, 12)                         # heads that are recordings of a real control room: a little more
ROOM_PEAK = {1: 3.2, 2: 3.3, 3: 1.5}     # (adds up as squares: +1.1, +1.1, +0.2 dB)
SPARE = {"db": 0.0}                      # set by the server from the volume limit of HQPlayer
# HQPlayer refuses a silent response ("loading of the convolution filters failed": the music stops)
# and cuts off silence at the end. This last sample, 110 dB down, prevents both.
MARK = int(10 ** (-122 / 20) * 2 ** 31)
_IR = {}
_FX_LOCK = threading.Lock()


def _ir(name: str) -> list:
    if name not in _IR:
        s = _meta()["scale"]
        _IR[name] = [s * v for v in _read_wav(os.path.join(SPATIAL, name + ".wav"))[0]]
    return _IR[name]


def _run(x: list, *biquad) -> list:
    (b0, b1, b2), (a0, a1, a2) = _biquad(*biquad, FX_RATE)
    b0, b1, b2, a1, a2 = b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0
    out, z1, z2 = [], 0.0, 0.0
    for v in x:
        y = b0 * v + z1
        z1, z2 = b1 * v - a1 * y + z2, b2 * v - a2 * y
        out.append(y)
    return out


FX_RATE = 48000


def fx_responses(d: dict) -> dict:
    """{"LL": [...], "LR": ...}, input X to output Y, at 48 kHz."""
    w, sign, pad = side(d), -1.0 if d.get("inv") else 1.0, [0.0] * int(0.1 * FX_RATE)
    dry = {k: _ir(f"vs{d['vs']}_{d.get('head', 0)}_{k}") if d.get("vs") else ([1.0] if k in ("LL", "RR") else [0.0]) + pad for k in ("LL", "LR", "RL", "RR")}
    wet = {k: _ir("hall_" + k) for k in dry} if d.get("hall") else None
    g = 10 ** (HALL_DB[d["hall"]] / 20) if wet else 0.0
    out = {}
    for k in dry:
        o = ("R" if k[0] == "L" else "L") + k[1]                # the other input to the same output
        if w > 1:
            c = (w - 1) / 2
            x = [a + c * h for a, h in zip(dry[k], _run([a - b for a, b in zip(dry[k], dry[o])], "HP", WIDE_FC, 0.0, WIDE_Q))]
        else:
            x = [(1 + w) / 2 * a + (1 - w) / 2 * b for a, b in zip(dry[k], dry[o])]
        if wet:                                                 # reverberation has no bass: no need to split it
            p, q = g * (1 + w) / 2, g * (1 - w) / 2
            y = [p * a + q * b for a, b in zip(wet[k], wet[o])]
            for i, v in enumerate(x):
                y[i] += v
            x = y
        for f, q in CENTRE[d["ctr"]]["LR".index(k[1])] if d.get("ctr") else ():
            x = _run(x, "AP", f, 0.0, q)
        out[k] = [sign * v for v in x] if sign < 0 else x
    return out


def write_fx(folder: str, d: dict, full: bool = False) -> None:
    """The result for a setting is kept in memory: the next time it takes no calculation.
    full: always as long as with the concert hall."""
    key = fmt({k: v for k, v in d.items() if k in ("vs", "head", "hall", "width", "mono", "es", "inv", "ctr")}) + ("|full" if full else "")
    with _FX_LOCK:
        if key not in _FXC:
            r, scale = fx_responses(d), 10 ** (-FX_DB / 20) * (2 ** 31 - 1)
            size, blob = len(_ir("hall_LL")) if full else 0, []
            for n in FX:
                x = array.array("i", [int(v * scale) for v in r[n[3:5]]])
                x.extend([0] * (size - len(x)))
                x[-1] = MARK
                raw = x.tobytes()
                blob.append(b"RIFF" + struct.pack("<I", 36 + len(raw)) + b"WAVEfmt "
                            + struct.pack("<IHHIIHH", 16, 1, 1, FX_RATE, FX_RATE * 4, 4, 32) + b"data" + struct.pack("<I", len(raw)) + raw)
            while len(_FXC) >= 12:
                _FXC.pop(next(iter(_FXC)))
            _FXC[key] = blob
        blob = _FXC[key]
    for n, b in zip(FX, blob):
        _put(folder, n, b)


_FXC = {}


# ---------------------------------------------------------------- slots in HQPlayer's settings files

_PROFILE = re.compile(r'[ \t]*<matrix_profile [^>]*?name="([^"]*)"[^>]*>.*?</matrix_profile>[ \t]*\r?\n?', re.S)
_OLD = "|".join(list(SLOTS) + list(LEGACY))
PIPELINES = 128                            # as many as HQPlayer writes itself
_INVERT = "iir:type=biquad;b0=-1;b1=0;b2=0;a0=1;a1=0;a2=0"


def _attr(tag: str, name: str) -> str:
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return m.group(1) if m else ""


def _set(tag: str, **kw) -> str:
    for k, v in kw.items():
        tag = re.sub(rf'(\b{k}=")[^"]*(")', lambda m: m.group(1) + v + m.group(2), tag, count=1)
    return tag


def _pipe(block: str, ch: int) -> str:
    m = re.search(rf'<pipeline channel="{ch}" [^>]*?/>', block)
    return m.group(0) if m else ""


def _join(*parts) -> str:
    return ",".join(p for p in parts if p)


_BAUER = re.compile(r'(<plugin enabled=")1("[^>]*type="bauer")')


def _make(block: str, name: str, kind: str, folder: str) -> str:
    esc = lambda s: s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    ref = lambda n: f'&quot;{esc(os.path.join(folder, n))}&quot;'
    b = block.replace(f'name="{name}"', f'name="{name}{SEP}{kind}"', 1)
    p = [_pipe(b, i) for i in range(4)]
    c = [_attr(t, "process") for t in p[:2]]
    fx, inv = kind.startswith("fx"), kind.startswith("i")
    k = kind[1:] if inv else kind
    # what each pipeline adds after the correction that is already there: left, right, right to left, left to right
    if fx:
        add = [_join(ref(n), ref(MAIN)) for n in FX]
    else:
        add = [_join(ref(MAIN), _INVERT if inv else "")] * 2
        if k != "eq":
            add += [_join(ref(CROSS), _INVERT if (k == "wide") != inv else "")] * 2
    new = [_set(p[i], process=_join(c[i], add[i])) for i in (0, 1)]
    for i in range(len(add) - 2):       # the other channel through this side's correction
        new.append(_set(p[2 + i], source=str(1 - i), mixdown=str(i), gain=_attr(p[i], "gain") or "0.00",
                        process=_join(c[i], add[2 + i])))
    for old, n in zip(p, new):
        b = b.replace(old, n, 1)
    return _BAUER.sub(r"\g<1>0\2", b) if k in ("mono", "fxh") else b


def _simple_convolution(xml: str) -> bool:
    """Is HQPlayer's simple convolution (the Convolution window) in use? Switched on without a file it does nothing."""
    m = re.search(r"<convolution\b[^>]*/>|<convolution\b.*?</convolution>", xml, re.S)
    return bool(m) and not re.match(r'<convolution\b[^>]*\benabled="0"', m.group(0)) \
        and bool(re.search(r'="[^"]*(?:[\\/]|\.wav)[^"]*"', m.group(0), re.I))


def _with_matrix(xml: str) -> str:
    """In a HQPlayer whose Matrix window was never used, the settings have no pipelines at all (for example
    just <matrix/>). Give them the neutral ones of that window: switched off, every channel to itself."""
    m = re.search(r"<matrix(?:\s[^>]*)?/>|<matrix(?:\s[^>]*)?>.*?</matrix>", xml, re.S)
    if m and (_attr(m.group(0).split(">")[0], "enabled") == "1" or "<pipeline " in m.group(0)):
        return xml
    nl = "\r\n" if "\r\n" in xml else "\n"
    at = m.start() if m else xml.find("</engine>")
    if at < 0:
        return xml
    tab = re.search(r"[ \t]*$", xml[:at]).group(0)
    inner = tab + ("\t" if m else "\t\t")
    rows = [f'<pipeline channel="{i}" gain="0.00" mixdown="{i}" process="" source="{i}"/>' for i in range(PIPELINES)]
    rows += ["<post_process>", '\t<plugin enabled="0" frequency="600" level="3" preset="default" type="bauer"/>', "</post_process>"]
    new = '<matrix enabled="0" engine="0" expand_hf="1" iir2fir="0">' + nl + "".join(inner + r + nl for r in rows)
    if m:
        return xml[:at] + new + tab + "</matrix>" + xml[m.end():]
    return xml[:at] + "\t" + new + tab + "\t</matrix>" + nl + tab + xml[at:]


def _named(xml: str) -> str:
    """HQPlayer can only switch between saved matrix profiles, and most people never saved one. Give
    the matrix in use a name: as it is ("My matrix"), or, if it is switched off, a neutral one that
    changes nothing ("Direct": left to left, right to right)."""
    xml, given = _with_matrix(xml), xml
    m = re.search(r'([ \t]*)<matrix ([^>]*[^/>])>(.*?)</matrix>[ \t]*\r?\n?', xml, re.S)
    if not m:
        return xml
    head, body = f"<matrix {m.group(2)}>", m.group(3)
    on, name = _attr(head, "enabled") == "1", _attr(head, "name")
    names = {p.group(1) for p in _PROFILE.finditer(xml)}
    if on and name in names or not all(_pipe(body, i) for i in (0, 1)):
        return given
    if not on:
        if _simple_convolution(xml):
            return given                   # HQPlayer's simple convolution is not meant to run beside the matrix
        body = re.sub(r"<pipeline [^>]*>", lambda t: _set(t.group(0), gain="0.00", process="", source=_attr(t.group(0), "channel"),
                                                          mixdown=_attr(t.group(0), "channel")), body)
        body = re.sub(r'(<plugin enabled=")1("[^>]*type="(?:bauer|loudness)")', r"\g<1>0\2", body)
        name = ""
    base = name or ("My matrix" if on else "Direct")
    name, n = base, 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    attrs = re.sub(r'\s*\b(enabled|name|ringlimit)="[^"]*"', "", m.group(2)).strip()
    nl, tab = "\r\n" if "\r\n" in m.group(0) else "\n", m.group(1)
    first = _PROFILE.search(xml)
    prof = f'{tab}<matrix_profile {attrs} name="{name}">{body}</matrix_profile>{nl}'
    head = f'<matrix enabled="1" name="{name}" ' + re.sub(r'\s*\b(enabled|name)="[^"]*"', "", m.group(2)).strip() + ">"
    at = first.start() if first else xml.index("</engine>", m.end())
    if not first:
        at = xml.rindex("\n", 0, at) + 1
    return xml[:m.start()] + tab + head + body + "</matrix>" + nl + xml[m.end():at] + prof + xml[at:]


def add_slots(xml: str, folder: str, skip=()) -> tuple:
    """Settings text -> (new text, number of base profiles that have slots now). Copies made
    before (these slots, and the fixed presets of older versions) are replaced."""
    xml = _named(xml)
    blocks = [(m.group(1), m.group(0)) for m in _PROFILE.finditer(xml)]
    names = {n for n, _ in blocks}
    is_copy = lambda n: SEP in n and n.rpartition(SEP)[0] in names and re.fullmatch(_OLD, n.rpartition(SEP)[2])
    done = 0
    for n, b in blocks:
        if is_copy(n):
            xml = xml.replace(b, "", 1)
    for n, b in blocks:
        p = [_pipe(b, i) for i in range(4)]
        if is_copy(n) or n in skip or not all(p[:2]):
            continue
        # only plain stereo: left to left, right to right, and pipelines 3 and 4 not in use
        if [(_attr(t, "source"), _attr(t, "mixdown")) for t in p[:2]] != [("0", "0"), ("1", "1")]:
            continue
        wide = all(p[2:]) and not any(_attr(t, "process") for t in p[2:])
        if not b.endswith("\n"):
            b2 = b + "\n"
        else:
            b2 = b
        kinds = ("eq", "ieq") + (("mix", "imix", "wide", "iwide", "fx") if wide else ())
        kinds += ("mono", "imono", "fxh") if wide and _BAUER.search(b) else ()
        xml = xml.replace(b, b2 + "".join(_make(b2, n, k, folder) for k in kinds), 1)
        done += 1
    # The matrix in use is stored apart. If it is one of the copies replaced above, use its base.
    m = re.search(r'(<matrix [^>]*?name=")([^"]*)("[^>]*>)(.*?)(</matrix>)', xml, re.S)
    if m and is_copy(m.group(2)) and m.group(2).rpartition(SEP)[2] not in SLOTS:
        base = m.group(2).rpartition(SEP)[0]
        body = next(b for n, b in blocks if n == base)
        body = body[body.index(">") + 1:body.index("</matrix_profile>")]
        xml = xml[:m.start()] + m.group(1) + base + m.group(3) + body + m.group(5) + xml[m.end():]
    ET.fromstring(xml.encode("utf-8"))                       # must still be valid
    return xml, done


def base_info(xml: str, name: str) -> dict:
    """What the page wants to know about a base profile: its impulse response files, cross-feed."""
    for m in _PROFILE.finditer(xml):
        n = m.group(1).replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
        if n == name:
            b, wavs = m.group(0), []
            for i in (0, 1):
                w = re.search(r"&quot;([^&]*\.wav)&quot;|^([^,;]*\.wav)$", _attr(_pipe(b, i), "process"), re.I)
                if w:
                    wavs.append((w.group(1) or w.group(2)).replace("&amp;", "&"))
            gains = [float(_attr(_pipe(b, i), "gain") or 0) for i in (0, 1)]
            dac = next((_attr(t, "dac") for t in re.findall(r"<plugin [^>]*>", b)
                        if _attr(t, "type") == "correction" and _attr(t, "enabled") == "1"), "")
            return {"wavs": wavs, "crossfeed": bool(_BAUER.search(b)), "dac": dac, "gain": max(gains)}
    return {"wavs": [], "crossfeed": False, "dac": "", "gain": 0.0}


# ---------------------------------------------------------------- curve of a convolution file

def _read_wav(path: str):
    with open(path, "rb") as f:
        b = f.read()
    i, fm = 12, None
    while i + 8 <= len(b):
        k, n = b[i:i + 4], struct.unpack("<I", b[i + 4:i + 8])[0]
        d = b[i + 8:i + 8 + n]
        if k == b"fmt ":
            fm = list(struct.unpack("<HHIIHH", d[:16]))
            if fm[0] == 0xFFFE:
                fm[0] = struct.unpack("<H", d[24:26])[0]
        elif k == b"data" and fm:
            step = fm[4]
            bits = fm[5]
            d = d[:len(d) // step * step]
            if fm[0] == 3:
                x = [v[0] for v in struct.iter_unpack("<" + ("f" if bits == 32 else "d") + f"{step - bits // 8}x", d)]
            else:
                w = bits // 8
                x = [int.from_bytes(d[j:j + w], "little", signed=True) / 2 ** (bits - 1) for j in range(0, len(d), step)]
            return x, fm[2]
        i += 8 + n + (n & 1)
    raise ValueError("no audio data")


def _fft(x):
    n = len(x)
    if n == 1:
        return x
    e, o = _fft(x[0::2]), _fft(x[1::2])
    r = -2j * math.pi / n
    t = [cmath.exp(r * k) * o[k] for k in range(n // 2)]
    return [a + b for a, b in zip(e, t)] + [a - b for a, b in zip(e, t)]


_CONV_LOCK = threading.Lock()


def conv_curve(wavs: list, cache: str):
    """Smoothed (1/3 octave) response of the correction files at FREQS, 0 dB = average 300-3000 Hz.
    The first time takes a few seconds; the result is kept in a file."""
    if not wavs:
        return None
    with _CONV_LOCK:
        key = "|".join(f"{w}@{int(os.path.getmtime(w))}" for w in wavs)
        try:
            with open(cache, encoding="utf-8") as f:
                mem = json.load(f)
        except Exception:
            mem = {}
        if key in mem:
            return mem[key]
        tot = [0.0] * len(FREQS)
        for w in wavs:
            x, sr = _read_wav(w)
            n = 1 << min(17, max(12, math.ceil(math.log2(len(x)))))
            x = [complex(v) for v in x[:n]] + [0j] * max(0, n - len(x))
            p = [abs(v) ** 2 for v in _fft(x)[:n // 2]]
            c = [0.0]
            for v in p:
                c.append(c[-1] + v)
            for i, f in enumerate(FREQS):
                lo = min(len(p) - 1, int(f * 2 ** (-1 / 6) * n / sr))
                hi = min(len(p), max(lo + 1, int(f * 2 ** (1 / 6) * n / sr) + 1))
                tot[i] += (c[hi] - c[lo]) / (hi - lo)
        db = [10 * math.log10(max(v, 1e-12)) for v in tot]
        m = [v for f, v in zip(FREQS, db) if 300 <= f <= 3000]
        m = sum(m) / len(m)
        mem[key] = [round(v - m, 2) for v in db]
        try:
            with open(cache + ".tmp", "w", encoding="utf-8") as f:
                json.dump(mem, f)
            replace(cache + ".tmp", cache)
        except OSError:
            pass
        return mem[key]


_PEAKS = {}


def conv_peak(wavs: list, gain: float, cache: str, wait: bool = False):
    """Highest gain of the correction files at FREQS in dB, nothing smoothed away: what the headroom
    is calculated from. None when it is not known yet and wait is off (it takes a few seconds)."""
    if not wavs:
        return [gain] * len(FREQS)
    key = "peak|" + "|".join(f"{w}@{int(os.path.getmtime(w))}" for w in wavs)
    if key not in _PEAKS:
        if not wait and _CONV_LOCK.locked():
            return None
        with _CONV_LOCK:
            try:
                with open(cache, encoding="utf-8") as f:
                    mem = json.load(f)
            except Exception:
                mem = {}
            if key not in mem:
                if not wait:
                    return None
                top = [1e-12] * len(FREQS)
                for w in wavs:
                    x, sr = _read_wav(w)
                    n = 1 << min(18, max(12, math.ceil(math.log2(len(x)))))
                    p = [abs(v) ** 2 for v in _fft([complex(v) for v in x[:n]] + [0j] * max(0, n - len(x)))[:n // 2]]
                    for i, f in enumerate(FREQS):               # up to the next frequency on both sides
                        lo = int(f / 1.06 * n / sr)
                        hi = int(f * 1.06 * n / sr) + 2
                        top[i] = max([top[i]] + p[min(lo, len(p) - 1):hi])
                mem[key] = [round(10 * math.log10(v), 2) for v in top]
                try:
                    with open(cache + ".tmp", "w", encoding="utf-8") as f:
                        json.dump(mem, f)
                    replace(cache + ".tmp", cache)
                except OSError:
                    pass
            _PEAKS[key] = mem[key]
    return [v + gain for v in _PEAKS[key]]


@functools.lru_cache(maxsize=16)
def boost(bands: tuple) -> list:
    """The most a headphone correction adds, dB: [20-80 Hz, above 6 kHz]. For the warning with speakers."""
    r = response(filters({"+": list(bands)}), FREQS)
    return [round(max([0.0] + [x for f, x in zip(FREQS, r) if a <= f <= b]), 1) for a, b in ((0, 81), (6000, 99999))]


def curve(d: dict, conv=None) -> dict:
    """Everything the page draws or says about a setting. conv: the room correction. A headphone
    correction takes its place, or is added to it (speakers: "hp")."""
    own = filters({k: v for k, v in d.items() if k != "+"})
    e = response(own, FREQS) if own else [0.0] * len(FREQS)
    lv, phones = levels(d), bool(d.get("+"))
    hp = phones and bool(conv)
    if phones:
        conv = [round(x + y, 2) for x, y in zip(response(d["+"], FREQS), conv or [0.0] * len(FREQS))]
        phones = not hp
    tot = [x + y for x, y in zip(e, conv or [0.0] * len(e))]
    avg = lambda v, a, b: (lambda s: sum(s) / len(s))([x for f, x in zip(FREQS, v) if a <= f <= b])
    return {"f": [round(f, 1) for f in FREQS], "eq": [round(x, 2) for x in e], "conv": conv,
            "headroom": round(lv["headroom"], 1), "loud": round(lv["loud"], 1),
            "phones": phones, "hp": hp, "bass": round(avg(e if phones else tot, 30, 80) - avg(e if phones else tot, 300, 3000), 1)}
