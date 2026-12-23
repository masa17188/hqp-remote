"""Makes the impulse responses of the "virtual speakers" and "concert hall" effects (folder spatial/).
Author: Marcus17 (Toronto) - https://github.com/masa17188 - License: MIT

Only needed to change the effects:  python tools/make_spatial.py FOLDER_WITH_THE_SOFA_FILES
(needs numpy and h5py; without a folder only the calculated head is made).

vsN_H_XY.wav speaker X to ear Y, N = 1..3 (more and more of the room is heard), H = head, see HEADS
hall_XY.wav  reverberation only, input X to output Y, total power 1 per output
spatial.json what the page and the level calculation need, at eqlab.FREQS

The room is calculated. The heads: 0 is a formula, the others are measured dummy heads (spatial/CREDITS.txt).
11 and 12 are not calculated at all: real control rooms, recorded with a dummy head.
"""
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import eqlab  # noqa: E402

OUT = os.path.join(os.path.dirname(HERE), "spatial")
FS, C, A = 48000, 343.0, 0.0875            # sample rate, speed of sound, radius of the head (m)
N = 1 << 17
F = np.fft.rfftfreq(N, 1 / FS)
S = 2j * np.pi * F


def ear(cos_t):
    """Spherical head (Brown & Duda 1998): response and delay for a source at this angle from the ear."""
    th = math.degrees(math.acos(max(-1.0, min(1.0, cos_t))))
    al = 1.05 + 0.95 * math.cos(math.radians(th / 150 * 180))
    w0 = C / A
    r = math.radians(th)
    return (1 + al * S / (2 * w0)) / (1 + S / (2 * w0)), (-A / C * math.cos(r) if th < 90 else A / C * (r - math.pi / 2))


SCALE = 2                                  # the files are stored at half level
HEADS = {                                  # number: file at sofacoustics.org/data/database
    1: "mit_kemar_normal_pinna.sofa",      # mit/
    2: "D1_48K_24bit_256tap_FIR_SOFA.sofa",    # sadie/ (KU100)
    3: "HATS051123_1_processed.sofa",      # ss2 (mannequins)/
    4: "pp1_HRIRs_measured.sofa",          # hutubs/ (subject 1 is the dummy head FABIAN)
    5: "D2_48K_24bit_256tap_FIR_SOFA.sofa",    # sadie/ (KEMAR)
    6: "HMSII.sofa",                       # thk/
}
BARE = "KU100.sofa"                        # thk/: the same head without anything on it
WORN = {7: "KU100_K1000.sofa", 8: "KU100_Helmet.sofa", 9: "KU100_Cap.sofa", 10: "KU100_OculusRift.sofa"}
ROOMS = {11: "BRIR_CR1_KU_MICS_%s.sofa", 12: "BRIR_CR7_KU_MICS_%s.sofa"}


class Sphere:
    def ear(self, v, e):
        """v: unit vector to the source (right, front, up); e: "L" or "R"."""
        return ear(float(v[0]) * (-1 if e == "L" else 1))


class Measured:
    """Directional part of a measured head: the average over all directions is taken out, because
    headphones already have it. Each response is made minimum phase plus the measured delay."""

    def __init__(self, path, ref=None):
        """ref: take out the average of this head instead, so that what the head wears stays audible."""
        import h5py
        with h5py.File(path) as h:
            ir, fs, pos = h["Data.IR"][:], float(h["Data.SamplingRate"][0]), h["SourcePosition"][:]
        az, el = np.radians(pos[:, 0]), np.radians(pos[:, 1])
        self.dirs = np.stack([-np.sin(az) * np.cos(el), np.cos(az) * np.cos(el), np.sin(el)], 1)
        n = 1 << 12
        f = np.fft.rfftfreq(n, 1 / fs)
        self.f, self.H = f, np.fft.rfft(ir, n, axis=2)
        near = np.array([(self.dirs @ d > math.cos(math.radians(12))).sum() for d in self.dirs])
        w = 1 / near                                            # directions are not evenly spread
        self.diffuse = np.sqrt((w[:, None, None] * abs(self.H) ** 2).sum((0, 1)) / (2 * w.sum()))
        if ref:
            self.diffuse = ref.diffuse
        self.cache = {}
        self.delay = np.array([[self._delay(self.H[i, j], n) for j in (0, 1)] for i in range(len(ir))])
        self.delay -= (w[:, None] * self.delay).sum() / (2 * w.sum())

    def _delay(self, H, n):
        """What is left of the phase after the minimum phase part, as a time (300 to 1500 Hz)."""
        c = np.fft.irfft(np.log(np.maximum(abs(H), abs(H).max() * 1e-4)), n)
        c[1:n // 2] *= 2
        c[n // 2 + 1:] = 0
        ex = np.unwrap(np.angle(H * np.exp(-1j * np.imag(np.fft.rfft(c)))))
        k = (self.f > 300) & (self.f < 1500)
        return -np.polyfit(2 * np.pi * self.f[k], ex[k], 1)[0]

    def ear(self, v, e):
        i, j = int(np.argmax(self.dirs @ v)), "LR".index(e)
        if (i, j) not in self.cache:
            m = np.interp(F, self.f, np.clip(abs(self.H[i, j]) / self.diffuse, 0.05, 6))
            m = np.sqrt(smooth(m ** 2, 1 / 9))
            s = abs(Sphere().ear(v, e)[0])                      # small rooms and speakers: no measured bass
            x = np.clip(np.log2(np.maximum(F, 1) / 180) / math.log2(450 / 180), 0, 1)
            self.cache[i, j] = minimum_phase(m ** x * s ** (1 - x)), float(self.delay[i, j])
        return self.cache[i, j]


def one_pole(fc):
    return 1 / (1 + S / (2 * np.pi * fc))


def highpass(fc):
    s = S / (2 * np.pi * fc)
    return s * s / (s * s + math.sqrt(2) * s + 1)


def tail(n, rt, seed):
    """Noise that dies away; rt = [(frequency, seconds to -60 dB)]. Smooth between the bands."""
    rng = np.random.default_rng(seed)
    x = np.fft.rfft(rng.standard_normal(n), N)
    t, out = np.arange(n) / FS, np.zeros(n)
    lf = np.log2(np.maximum(F, 1))
    c = [math.log2(f) for f, _ in rt]
    for i, (f, sec) in enumerate(rt):
        w = np.interp(lf, c, [float(j == i) for j in range(len(rt))])
        out += np.fft.irfft(x * w, N)[:n] * 10 ** (-3 * t / sec)
    return out


def smooth(p, octaves):
    """Mean power in a band around each frequency."""
    cs = np.concatenate([[0], np.cumsum(p)])
    lo = np.floor(np.arange(len(p)) * 2 ** (-octaves / 2)).astype(int)
    hi = np.minimum(len(p) - 1, np.ceil(np.arange(len(p)) * 2 ** (octaves / 2)).astype(int)) + 1
    return (cs[hi] - cs[lo]) / (hi - lo)


def minimum_phase(mag):
    c = np.fft.irfft(np.log(np.maximum(mag, 1e-6)), N)
    c[1:N // 2] *= 2
    c[N // 2 + 1:] = 0
    return np.exp(np.fft.rfft(c))


def virtual_speakers(refl_db, tail_db, head, tone=None):
    """2 x 2 responses of a pair of speakers in a treated room, listener 2.3 m away, speakers at +-30 degrees.
    tone: the tone correction of another head; the correction that was used is returned as well."""
    room, me = np.array([5.2, 6.4, 2.8]), np.array([2.5, 2.4, 1.15])
    n = int(0.34 * FS)                      # below 2^14 samples: HQPlayer waits for whole blocks
    out = {}
    d0 = 2.3
    for x in "LR":
        s = me + d0 * np.array([(-1 if x == "L" else 1) * math.sin(math.radians(30)), math.cos(math.radians(30)), 0])
        t0 = d0 / C + min(head.ear((s - me) / d0, e)[1] for e in "LR")         # the near ear hears the direct sound first
        H = {"L": np.zeros(len(F), complex), "R": np.zeros(len(F), complex)}
        for ix in range(-2, 3):
            for iy in range(-2, 3):
                for iz in range(-2, 3):
                    k = np.array([ix, iy, iz])
                    p = np.where(k % 2 == 0, k * room + s, (k + 1) * room - s)
                    v = p - me
                    d, order = float(np.linalg.norm(v)), int(abs(k).sum())
                    if order > 4 or d / C > 0.075:
                        continue
                    g = d0 / d * 0.80 ** order * (10 ** (refl_db / 20) if order else 1)
                    wall = one_pole(5200) ** order
                    for e in "LR":
                        h, dt = head.ear(v / d, e)
                        dly = max(0, round((d / C + dt - t0) * FS))          # whole samples: nothing before the sound
                        H[e] += g * wall * h * np.exp(-S * dly / FS)
        for i, e in enumerate("LR"):
            h = np.fft.irfft(H[e], N)[:n]
            tl = np.fft.irfft(np.fft.rfft(tail(n, [(125, .38), (500, .32), (2000, .28), (8000, .20)], 10 + i + 2 * "LR".index(x)), N)
                              * highpass(180) * one_pole(7000), N)[:n]
            on = np.clip((np.arange(n) / FS - 0.012) / 0.03, 0, 1) ** 2      # the diffuse part grows in after the first echoes
            tl *= on
            h += tl * 10 ** (tail_db / 20) / math.sqrt(float((tl ** 2).sum()))
            out[x + e] = h
    fade = np.ones(n)
    m = n // 6
    fade[-m:] = np.cos(np.linspace(0, np.pi / 2, m)) ** 2
    # one tone correction for all four, so that music keeps its balance: centre 80 %, difference 20 %
    used = []
    for i, octaves in enumerate((1 / 2, 1 / 3, 1 / 3)):
        H = {k: np.fft.rfft(v, N) for k, v in out.items()}
        q = tone[i] if tone else minimum_phase(1 / np.sqrt(np.maximum(smooth(balance(H), octaves), 1e-3)))
        used.append(q)
        out = {k: np.fft.irfft(H[k] * q, N)[:n] * fade for k in H}
    return out, used


def balance(H):
    return sum(0.4 * abs(H["L" + e] + H["R" + e]) ** 2 + 0.1 * abs(H["L" + e] - H["R" + e]) ** 2 for e in "LR")


def control_room(pattern, refl_db):
    """2 x 2 responses recorded with a dummy head at the mixing desk of a real control room, looking ahead.
    refl_db: how much of the room is heard after the direct sound."""
    import h5py
    n, out = int(0.34 * FS), {}
    for x in "LR":
        with h5py.File(pattern % x) as h:
            assert float(h["Data.SamplingRate"][0]) == FS and abs(h["ListenerView"][0]).max() < 0.01
            ir = h["Data.IR"][0, :, 0, :]
        near = "LR".index(x)
        assert abs(ir[near]).max() > abs(ir[1 - near]).max()
        at = int(np.argmax(abs(ir[near]) > abs(ir[near]).max() * 0.1)) - 24      # both speakers start together
        t = (np.arange(n) - 24) / FS * 1000
        w = 1 + (10 ** (refl_db / 20) - 1) * np.clip((t - 2.5) / 2.5, 0, 1)
        direct = math.sqrt(float((ir[near][at:at + int(.0025 * FS)] ** 2).sum()))                # and equally loud
        for i, e in enumerate("LR"):
            out[x + e] = ir[i][at:at + n] / direct * w
    fade = np.ones(n)
    fade[-(n // 4):] = np.cos(np.linspace(0, np.pi / 2, n // 4)) ** 2
    low = np.clip(np.log2(np.maximum(F, 1) / 300), 0, 1)
    for _ in range(3):                      # even out the bass closely, above that only the broad balance
        H = {k: np.fft.rfft(v, N) for k, v in out.items()}
        p = balance(H)
        p = np.maximum(smooth(p, 1 / 3), 1e-9) ** (1 - low) * np.maximum(smooth(p, 1), 1e-9) ** low
        g = 1 / np.sqrt(p)
        m = math.sqrt(float((g[(F > 200) & (F < 4000)] ** 2).mean()))
        q = minimum_phase(np.clip(g, m / 3.2, m * 3.2))
        out = {k: np.fft.irfft(H[k] * q, N)[:n] * fade for k in H}
    return out


def hall():
    """Concert hall: 1.55 s in the middle, first echoes after 18 ms; no deep bass, so nothing gets muddy.
    Shorter than 2^16 samples, because HQPlayer starts later the longer a response is."""
    n, out = int(1.33 * FS), {}
    for i, k in enumerate(("LL", "LR", "RL", "RR")):
        rng = np.random.default_rng(100 + i)
        t = np.arange(n) / FS
        x = tail(n, [(125, 1.6), (500, 1.6), (2000, 1.45), (4000, 1.2), (8000, .8), (16000, .5)], 50 + i)
        x *= np.clip((t - 0.035) / 0.05, 0, 1)                 # diffuse sound builds up
        rms = math.sqrt(float((x[int(.08 * FS):int(.12 * FS)] ** 2).mean()))
        for _ in range(26):                                     # single early echoes, 18 to 90 ms
            j = int(FS * rng.uniform(.018, .09))
            x[j] += rng.choice((-1, 1)) * rms * 9 * math.exp(-(j / FS - .018) / .05)
        x = np.fft.irfft(np.fft.rfft(x, N) * highpass(160) * one_pole(5500), N)[:n]
        x[-n // 5:] *= np.cos(np.linspace(0, np.pi / 2, len(x[-n // 5:]))) ** 2
        out[k] = x
    for e in "LR":                                              # power 1 at each output
        g = 1 / math.sqrt(sum(float((out[x + e] ** 2).sum()) for x in "LR"))
        for x in "LR":
            out[x + e] *= g
    return out


def write(name, x):
    x = x / SCALE
    v = np.clip(np.round(x * 2 ** 23), -2 ** 23, 2 ** 23 - 1).astype("<i4")
    assert abs(x).max() < 1, name
    raw = v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with open(os.path.join(OUT, name + ".wav"), "wb") as f:
        f.write(b"RIFF" + (36 + len(raw)).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little")
                + (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + FS.to_bytes(4, "little")
                + (FS * 3).to_bytes(4, "little") + (3).to_bytes(2, "little") + (24).to_bytes(2, "little")
                + b"data" + len(raw).to_bytes(4, "little") + raw)


def curves(ir):
    """Power for the centre and for the left/right difference, and the most that can come out (both inputs full)."""
    H = {k: np.fft.rfft(v, N) for k, v in ir.items()}
    m = sum(abs(H["L" + e] + H["R" + e]) ** 2 for e in "LR") / 2
    s = sum(abs(H["L" + e] - H["R" + e]) ** 2 for e in "LR") / 2
    top = np.maximum(abs(H["LL"]) + abs(H["RL"]), abs(H["LR"]) + abs(H["RR"])) ** 2
    pick = lambda p, o: [round(float(v), 4) for v in np.interp(eqlab.FREQS, F, smooth(p, o))]
    return {"m": pick(m, 1 / 3), "s": pick(s, 1 / 3), "top": pick(top, 1 / 3)}


STRENGTH = ((-9, -21), (-4.5, -16), (0, -11.5))


def make(job):
    """All strengths of one head: writes the files, returns the numbers for spatial.json."""
    no, folder = job
    at = lambda f: os.path.join(folder, f)
    bare = Measured(at(BARE)) if no in WORN else None
    head = Sphere() if no == 0 else None if no in ROOMS else Measured(at(WORN[no]), bare) if no in WORN else Measured(at(HEADS[no]))
    meta, lines = {}, []
    for i, (r, t) in enumerate(STRENGTH, 1):
        ir = control_room(at(ROOMS[no]), r) if no in ROOMS else virtual_speakers(r, t, head, virtual_speakers(r, t, bare)[1] if bare else None)[0]
        for k, v in ir.items():
            write(f"vs{i}_{no}_{k}", v)
        meta[f"vs{i}_{no}"] = curves(ir)
        e = lambda a, b: 10 * math.log10(sum(float((v[int(a * FS):int(b * FS)] ** 2).sum()) for v in ir.values()))
        lines.append("head %2d room %d direct %.1f dB, 2-80 ms %.1f, later %.1f, peak %.2f" % (no, i, e(0, .002), e(.002, .08), e(.08, .34), max(abs(v).max() for v in ir.values())))
    return meta, lines


if __name__ == "__main__":
    from concurrent.futures import ProcessPoolExecutor
    os.makedirs(OUT, exist_ok=True)
    meta = {"rate": FS, "scale": SCALE}
    folder = sys.argv[1] if len(sys.argv) > 1 else None
    jobs = [(no, folder) for no in ([0, *HEADS, *WORN, *ROOMS] if folder else [0])]
    with ProcessPoolExecutor(min(5, len(jobs))) as pool:
        for m, lines in pool.map(make, jobs):
            meta.update(m)
            print(*lines, sep="\n")
    ir = hall()
    for k, v in ir.items():
        write("hall_" + k, v)
    meta["hall"] = curves(ir)
    print("hall peak %.3f" % max(abs(v).max() for v in ir.values()))
    with open(os.path.join(OUT, "spatial.json"), "w", encoding="ascii") as f:
        json.dump(meta, f, separators=(",", ":"))
    print(sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT)) // 1024, "KB")
