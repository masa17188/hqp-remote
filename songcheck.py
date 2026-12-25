"""What is really inside a song: format, dynamics, loudness, true peak and where its treble ends.

Runs as a small program of its own at the lowest priority, started by cast.py; reads the song from stdin ("-") or
from an address or file, decodes it with ffmpeg in pieces of 3 s (little memory, also for long hi-res files) and
prints one line of JSON.   Usage: songcheck.py FFMPEG - | ADDRESS
"""
import hashlib, json, os, re, subprocess, sys, threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vst"))
try:
    import boot                                  # finds the numpy that comes with the release
except ImportError:
    pass
import numpy as np

N = 4096                                         # points of one spectrum
STEP = 250                                       # Hz per point of the curve
QUIET = 0x08000000                               # no console window


def check(ffmpeg, src):
    data = sys.stdin.buffer.read() if src == "-" else None
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-i", "pipe:0" if data else src, "-filter_complex",
           "[0:a:0]asplit=2[a][b];[a]ebur128=peak=true:dualmono=true:framelog=quiet[x]", "-map", "[b]", "-f", "s32le", "pipe:1", "-map", "[x]", "-f", "null", "-"]
    if data:
        cmd.remove("-nostdin")
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE if data else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=QUIET)
    text, ready, info = [], threading.Event(), {}

    def feed():
        try:
            p.stdin.write(data)
            p.stdin.close()
        except OSError:
            pass

    def read():
        for x in p.stderr:
            x = x.decode("utf-8", "replace")
            text.append(x)
            m = re.search(r"Audio: (\w+).*? (\d+) Hz, ([\w.]+)", x)
            if m and "codec" not in info:
                info.update(codec=m[1], rate=int(m[2]))
                k = re.search(r"(\d+) kb/s", x)
                info["kbps"] = int(k[1]) if k else 0
            m = re.search(r"Audio: pcm_s32le.*? (\d+) Hz, (mono|stereo|[\w.()]+)", x)
            if m:
                info["ch"] = {"mono": 1, "stereo": 2}.get(m[2]) or (sum(int(n) for n in re.findall(r"\d", m[2])[:2]) or 2)
                ready.set()
        ready.set()
    if data:
        threading.Thread(target=feed, daemon=True).start()
    t = threading.Thread(target=read, daemon=True)
    t.start()
    ready.wait(30)
    if "ch" not in info:
        p.kill()
        raise ValueError("no sound found")
    sr, ch = info["rate"], info["ch"]
    size, bits, md5, frames = sr * 3 * ch * 4, 0, {16: hashlib.md5(), 24: hashlib.md5()}, 0
    rms, peak, spec, power = [], [], [], []
    win, f = np.hanning(N).astype("f4"), np.fft.rfftfreq(N, 1 / sr)
    pts = np.arange(0, sr / 2, STEP)
    at = np.minimum((f / STEP).astype(int), len(pts) - 1)
    many = np.bincount(at, minlength=len(pts))
    while True:
        b = p.stdout.read(size)
        b = b[:len(b) // (4 * ch) * 4 * ch]
        if not b:
            break
        x = np.frombuffer(b, "<i4")
        bits |= int(np.bitwise_or.reduce(x))
        y = np.frombuffer(b, "u1").reshape(-1, 4)
        md5[24].update(y[:, 1:].tobytes())
        md5[16].update(y[:, 2:].tobytes())
        x = x.reshape(-1, ch).astype("f4") / 2147483648
        frames += len(x)
        if len(b) < size and rms:                # the end is too short to be judged
            continue
        rms.append(np.sqrt(2 * np.mean(x.astype("f8") ** 2, 0)))
        peak.append(np.abs(x).max(0))
        m = x[:, :2].mean(1)
        m = m[:len(m) // N * N].reshape(-1, N) if len(m) >= N else np.pad(m, (0, N - len(m)))[None]
        e = (np.abs(np.fft.rfft(m * win, axis=1)) ** 2).mean(0)
        spec.append(np.bincount(at, e, len(pts)) / many)
        power.append(float(e.sum()))
    p.wait()
    t.join(5)
    if not rms:
        raise ValueError("no sound found")
    t = "".join(text)
    t = t[t.rfind("Summary"):]
    g = lambda r: float(m[1]) if (m := re.search(r, t)) else None
    r, k = np.sort(np.array(rms), 0)[::-1], np.sort(np.array(peak), 0)[::-1]
    top = np.sqrt((r[:max(1, len(r) // 5)] ** 2).mean(0))
    ok = top > 1e-6
    dr = float((20 * np.log10(k[min(1, len(k) - 1)][ok] / top[ok])).mean()) if ok.any() else None
    power = np.array(power)
    s = np.array(spec)[power >= np.median(power)].mean(0)
    curve = 10 * np.log10(s / max(s.max(), 1e-30) + 1e-18)
    real = 32 - next((i for i in range(32) if bits >> i & 1), 32)
    return {**info, "sec": round(frames / sr, 2), "real_bits": real, "md5": {str(n): h.hexdigest() for n, h in md5.items()},
            "lufs": g(r"I:\s+(-?[\d.]+)"), "lra": g(r"LRA:\s+([\d.]+)"), "tp": g(r"Peak:\s+(-?[\d.]+)"), "dr": None if dr is None else round(dr),
            "floor": round(float(10 * np.log10(s.sum() + 1e-30)), 1), "curve": [round(float(v), 1) for v in curve]}


if __name__ == "__main__":
    try:
        print(json.dumps(check(sys.argv[1], sys.argv[2])))
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {str(e)[:150]}"}))
