"""Phone casting (DLNA) for HQPlayer. A small program of its own, started and watched by server.py.

Some phone apps describe their songs incompletely (QQ Music leaves out the parentID, its servers label FLAC files as
audio/x-ogg), and HQPlayer's own renderer rightly refuses those. This program shows up as "HQPlayer Phone", puts the
description right and passes everything on to that renderer (port 8019):
  songs  - fetched here and handed over with the right label; videos, AAC and live programmes become WAV (ffmpeg)
  stop   - first a pause, the real stop follows after 5 s, so the next song starts without the DAC locking again
  volume - a phone can turn it down, and up again only to the level that was set elsewhere (remote, HQPlayer)
           apps get a small number of their own, never HQPlayer's: QQ Music copies it to the phone's own speaker.
           After every press the app is told that small number again; after the phone has gone, HQPlayer returns to
           the level that was set in the remote
  file   - what the song really is (format, dynamics, loudness, treble) is worked out by songcheck.py for the page
  effects - while the Analog Workshop (vst/engine.py) has an effect switched on, the sound of a song goes through it on
           its way to HQPlayer; otherwise HQPlayer gets the original file
  others - while something else plays (Roon), stop, pause, jump and volume from a phone are ignored
Local network only. State in cast_state.json, log in cast.log.   Usage: cast.py [port] [name] [folder]
"""
import html, ipaddress, itertools, json, os, re, shutil, socket, struct, subprocess, sys, threading, time, uuid
import urllib.error, urllib.request as U
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 18019
NAME = sys.argv[2] if len(sys.argv) > 2 else "HQPlayer Phone"
CONTROL = int(os.environ.get("HQPR_HQP_PORT") or 4321)       # HQPlayer's control port
WORK = sys.argv[3] if len(sys.argv) > 3 else HERE
VST = int(os.environ.get("HQPR_VST_PORT") or 8771)          # the workshop's port on this computer
LOG, STATE = os.path.join(WORK, "cast.log"), os.path.join(WORK, "cast_state.json")
CODE = int(os.path.getmtime(os.path.abspath(__file__)))      # server.py restarts this program after an update
FFMPEG = shutil.which("ffmpeg") or next((p for p in (os.path.join(HERE, "ffmpeg.exe"), os.path.join(HERE, "vst", "ffmpeg.exe"), os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "ffmpeg.exe")) if os.path.isfile(p)), "ffmpeg")
UDN = "uuid:" + str(uuid.uuid5(uuid.NAMESPACE_DNS, "hqp-remote-cast-" + socket.gethostname() + ("" if PORT == 18019 else str(PORT))))
V = ":1"
KIND = "urn:schemas-upnp-org:"
TYPES = ["upnp:rootdevice", UDN, KIND + "device:MediaRenderer:1"] + [KIND + f"service:{s}:1" for s in ("AVTransport", "RenderingControl", "ConnectionManager")]
SERVER = "Windows/10 UPnP/1.0 HQPRemote/1"
G = "239.255.255.250"
lock = threading.Lock()
state = {"ok": False, "stop": False, "join": 0, "phone": "", "at": 0.0}
seen = {}


def my_ip():
    """Address of this computer in the home network."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))              # nothing is sent, it only asks which network is used
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


IP = my_ip()


def hq():
    return f"http://{IP}:8019"


def loc():
    return f"http://{IP}:{PORT}/root.xml"


def local(a):
    """Only devices of the home network."""
    try:
        a = ipaddress.ip_address(a)
        return a.is_private or a.is_loopback
    except ValueError:
        return False


def log(*a):
    with lock:
        try:
            if os.path.getsize(LOG) > 1_000_000:
                os.replace(LOG, LOG + ".old")
        except OSError:
            pass
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(time.strftime("%m-%d %H:%M:%S") + f".{int(time.time() * 10) % 10} " + " ".join(str(x) for x in a) + "\n")
        except OSError:
            pass


def alive():
    s = socket.socket()
    s.settimeout(1.5)
    try:
        return s.connect_ex((IP, 8019)) == 0
    finally:
        s.close()


# ---- what is kept over a restart: the volume limit and where the apps want their events
try:
    keep = json.load(open(STATE, encoding="utf-8"))
    keep = {"cap": keep.get("cap"), "mine": keep.get("mine"), "apps": dict(keep.get("apps") or {}),
            "told": dict(keep.get("told") or {})}
except Exception:
    keep = {"cap": None, "mine": None, "apps": {}, "told": {}}
callbacks = keep["apps"]
LOW = 2                                      # of 100: the volume an app is told when it connects
told = keep["told"]                          # per phone: the number its app shows now
heard = {}                                   # per phone: when its app last said something
rcs = {}                                     # per phone: its newest subscription to the volume {to, sid, n}
again = {}                                   # per phone: timer that sends the small number again
sent = set()                                 # phones that got it since their last press
follows = {}                                 # per phone: does its app take that number over?
nlock = threading.Lock()


def save():
    while len(callbacks) > 40:
        callbacks.pop(next(iter(callbacks)))
    with lock:
        try:
            with open(STATE + ".new", "w", encoding="utf-8") as f:
                json.dump(keep, f)
            os.replace(STATE + ".new", STATE)
        except OSError:
            pass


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


def playing():
    """(state, is it a song from a phone?) - state: 0 stopped, 1 paused, 2 playing; asked at HQPlayer's control port."""
    with dial(CONTROL, .7) as s:      # a closed port takes 2 s to say so
        s.settimeout(3)
        s.sendall(b'<?xml version="1.0" encoding="UTF-8"?><Status subscribe="0"/>\n')
        b = b""
        while not b.endswith(b"\n"):
            d = s.recv(65536)
            if not d:
                break
            b += d
    t = b.decode("utf-8", "replace")
    m = re.search(r'<Status\b[^>]*? state="(\d)"', t)
    return int(m[1]) if m else 0, f":{PORT}/m/" in t


def occupied():
    try:
        return playing()[0] != 0
    except (OSError, ValueError):
        return False


def other():
    """True while something that no phone started is playing or paused (Roon, the workshop, HQPlayer's own list)."""
    try:
        s, ours = playing()
        return s in (1, 2) and not ours
    except (OSError, ValueError):
        return False


# ---- songs: fetched here, passed on with the right label -------------------------------------------------
MIME = {"flac": "audio/flac", "mp3": "audio/mpeg", "ogg": "application/ogg", "wav": "audio/wav"}
songs, order, number = {}, [], itertools.count(int(time.time()) % 100000 * 10)
UA = {"User-Agent": "Mozilla/5.0 (Linux; Android) HQPRemote/1", "Accept": "*/*", "Accept-Encoding": "identity"}


def fetch(url, start=0, end=None):
    """Open url from byte start; returns (response, total size or None)."""
    r = U.urlopen(U.Request(url, headers={**UA, "Range": f"bytes={start}-{'' if end is None else end}"}), timeout=12)
    m = re.search(r"/(\d+)", r.headers.get("Content-Range") or "")
    if r.status == 206:
        return r, int(m[1]) if m else None
    n = r.headers.get("Content-Length")
    left = start
    while left:                                  # the server ignored the range
        d = r.read(min(left, 65536))
        if not d:
            break
        left -= len(d)
    return r, int(n) if n else None


def kind_of(d):
    if d[:4] == b"fLaC": return "flac"
    if d[:4] == b"OggS": return "ogg"
    if d[:4] == b"RIFF" and d[8:12] == b"WAVE": return "wav"
    if d[4:8] == b"ftyp": return "m4a"
    if len(d) > 1 and d[0] == 0xFF and d[1] & 0xF6 == 0xF0: return "aac"
    if len(d) > 1 and d[0] == 0xFF and d[1] & 0xE0 == 0xE0 and d[1] & 6: return "mp3"
    return ""


RATES = {1: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0), 2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)}


def facts(d, kind, size):
    """What the first bytes of a file say about it, for the page: format, bits, rate, average bit rate."""
    f = {"fmt": kind.upper(), "lossy": kind in ("mp3", "ogg"), "state": "wait"}
    try:
        if kind == "flac" and d[4] & 127 == 0:
            x = int.from_bytes(d[18:26], "big")
            n = x & (1 << 36) - 1
            f.update(rate=x >> 44, bits=(x >> 36 & 31) + 1, ch=(x >> 41 & 7) + 1, sum=d[26:42].hex())
            if n and size:
                f["kbps"] = round(size * 8 / (n / f["rate"]) / 1000)
        elif kind == "wav":
            k = d.index(b"fmt ")
            c, r, b = struct.unpack("<HI", d[k + 10:k + 16]) + struct.unpack("<H", d[k + 22:k + 24])
            f.update(rate=r, bits=b, ch=c, kbps=round(r * b * c / 1000))
        elif kind == "mp3":
            v = {3: 1, 2: 2, 0: 4}[d[1] >> 3 & 3]
            r = (44100, 48000, 32000)[d[2] >> 2 & 3] // v
            f.update(rate=r, kbps=RATES[min(v, 2)][d[2] >> 4])
            k = d.find(b"Xing", 0, 200)          # variable bit rate: the average counts
            if k > 0 and d[k + 7] & 1 and size:
                f.update(kbps=round(size * 8 / (int.from_bytes(d[k + 8:k + 12], "big") * (1152 if v == 1 else 576) / r) / 1000), vbr=True)
        elif kind == "ogg":
            k = d.find(b"\x01vorbis", 0, 200)
            f["fmt"] = "Vorbis" if k > 0 else "Opus" if b"OpusHead" in d[:200] else "OGG"
            if k > 0:
                f["rate"] = int.from_bytes(d[k + 12:k + 16], "little")
            elif b"\x7fFLAC" in d[:200]:
                f.update(fmt="FLAC", lossy=False)
    except (KeyError, IndexError, ValueError, ZeroDivisionError, struct.error):
        pass
    return f


class Stream:
    """Sound of a video, an AAC file or a live programme, converted while it is being loaded.

    ffmpeg opens the address itself (it can jump inside the file). The first seconds are kept, so HQPlayer may
    open the song several times; a jump far ahead starts a second ffmpeg at that place.
    """
    KEEP = 12_000_000                            # bytes kept from the beginning, about 45 s
    FB = 6                                       # 24 bit stereo

    def __init__(self, url):
        self.url, self.lock, self.keep, self.pos, self.dead = url, threading.Lock(), bytearray(), 0, False
        self.dur = None
        self.main, info = self.spawn(0, True)
        self.rate = info["rate"]
        self.dur = info["dur"]
        self.src = info["src"] or ""
        self.pcm = min(int(self.dur * self.rate) * self.FB, 4_294_000_000 // 6 * 6) if self.dur else None

    @property
    def size(self):
        return self.pcm + 44 if self.pcm else None

    def spawn(self, sec, ask=False):
        cmd = [FFMPEG, "-hide_banner", "-nostdin", "-nostats", "-protocol_whitelist", "http,https,tcp,tls,crypto,httpproxy",
               "-user_agent", UA["User-Agent"], "-reconnect", "1", "-reconnect_on_network_error", "1", "-reconnect_delay_max", "4", "-rw_timeout", "15000000"]
        if sec:
            cmd += ["-ss", f"{sec:.6f}"]
        cmd += ["-i", self.url, "-map", "0:a:0", "-f", "s24le", "-acodec", "pcm_s24le", "-ac", "2"] + (["-ar", str(self.rate)] if sec or not ask else []) + ["pipe:1"]
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000)
        info, ready, tail = {"dur": None, "rate": None, "src": None}, threading.Event(), []

        def read():
            out = False
            for x in p.stderr:
                x = x.decode("utf-8", "replace")
                tail.append(x.strip())
                del tail[:-6]
                m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", x)
                if m and not out:
                    info["dur"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
                out = out or x.startswith("Output #0")
                if not out and not info["src"] and "Audio: " in x:
                    info["src"] = x[x.index("Audio: ") + 7:]
                m = re.search(r"Audio: pcm_s24le.*? (\d+) Hz", x)
                if out and m:
                    info["rate"] = int(m[1])
                    ready.set()
            ready.set()
        threading.Thread(target=read, daemon=True).start()
        if ask:
            ready.wait(25)
            if not info["rate"]:
                p.kill()
                raise ValueError("no sound found: " + re.sub(r"https?://\S+", "(address)", " / ".join(tail))[-200:])
        return p, info

    def head(self):
        n = self.pcm if self.pcm else 0xFFFFFFFF
        return (b"RIFF" + struct.pack("<I", min(n + 36, 0xFFFFFFFF)) + b"WAVEfmt "
                + struct.pack("<IHHIIHH", 16, 1, 2, self.rate, self.rate * self.FB, self.FB, 24) + b"data" + struct.pack("<I", n))

    def sound(self, pos):
        """Sound bytes from position pos on (without end marks)."""
        while pos < len(self.keep):
            d = bytes(self.keep[pos:pos + 65536])
            pos += len(d)
            yield d
        if self.pos == pos and self.main.poll() is None and self.lock.acquire(blocking=False):
            try:
                if self.pos == pos:
                    while not self.dead:
                        d = self.main.stdout.read1(65536)
                        if not d:
                            break
                        if self.pos == len(self.keep) < self.KEEP:
                            self.keep += d
                        self.pos += len(d)
                        pos += len(d)
                        yield d
            finally:
                self.lock.release()
        elif self.pcm is None and self.lock.locked():
            return                               # a live programme can be heard only once
        tries = 0
        while self.pcm and self.pcm - pos > self.rate * self.FB and tries < 6 and not self.dead:
            tries += 1                           # a jump, or the connection broke
            at = pos // self.FB
            p = self.spawn(at / self.rate)[0]
            skip, got = pos - at * self.FB, 0
            try:
                while not self.dead:
                    d = p.stdout.read1(65536)
                    if not d:
                        break
                    if skip:
                        d, skip = d[skip:], max(0, skip - len(d))
                    got += len(d)
                    pos += len(d)
                    yield d
            finally:
                p.kill()
            if got:
                tries = 1
            time.sleep(.5)

    def read(self, a, b):
        """Bytes a..b of the whole WAV file (b None: until the programme ends)."""
        h = self.head()
        if a < 44:
            yield h[a:44 if b is None else b + 1]
        pos = max(0, a - 44)
        left = None if b is None else b - 43 - pos
        g = self.sound(pos)
        try:
            for d in g:
                if left is not None:
                    d = d[:max(0, left)]
                    left -= len(d)
                if d:
                    yield d
                if left is not None and left <= 0:
                    return
        finally:
            g.close()
        while left:                              # the sound is a little shorter than the picture
            if self.dead:
                return
            d = bytes(min(left, 65536))
            left -= len(d)
            yield d

    def rest(self):
        """Nothing has been playing for a while: let ffmpeg go; a new start opens it again at the right place."""
        self.main.kill()

    def close(self):
        self.dead = True
        self.main.kill()


class Song:
    def __init__(self, url):
        t0 = time.time()
        self.url, self.stream = url, None
        r, self.total = fetch(url, 0, 65535)
        with r:
            self.label = r.headers.get("Content-Type")
            d = r.read(65536)
        self.off = 0
        if d[:3] == b"ID3":
            self.off = ((d[6] & 127) << 21 | (d[7] & 127) << 14 | (d[8] & 127) << 7 | d[9] & 127) + 10
            if self.off + 16 > len(d):
                with fetch(url, self.off, self.off + 4095)[0] as r:
                    d = r.read(4096)
            else:
                d = d[self.off:]
            pad = len(d) - len(d.lstrip(b"\0"))
            self.off += pad
            d = d[pad:]
        self.real = kind_of(d)
        self.kind = self.real
        self.tee, self.curve, self.guard = bytearray() if self.total and self.total < 400_000_000 else None, None, threading.Lock()
        self.hop = threading.Lock()
        self.file = facts(d, self.real, self.total and self.total - self.off)
        self.first = d[:4]
        self.mem, self.loading, self.fx, self.seg, self.meta = None, False, None, (0, 0.0), ""
        if self.real in ("m4a", "aac") or not self.real:
            self.decode()
        self.no = next(number)
        self.took = time.time() - t0
        songs[self.no] = self
        order.append(self.no)
        while len(order) > 4:
            old = songs.pop(order.pop(0), None)
            if old:
                old.loading, old.mem = False, None
                if old.stream:
                    old.stream.close()

    def decode(self):
        self.stream = Stream(self.url)
        self.kind, self.tee, x = "wav", None, self.stream.src
        m, k = re.search(r"(\d+) Hz", x), re.search(r"(\d+) kb/s", x)
        c = x[:4].lower().strip(" ,(")
        self.file = {"fmt": {"vorb": "Vorbis"}.get(c, c.upper()) or "?", "lossy": c not in ("alac", "flac") and c[:3] != "pcm", "state": "no", "conv": True,
                     "rate": int(m[1]) if m else self.stream.rate, "kbps": int(k[1]) if k else 0}

    def keep(self, pos, d):
        """Bytes on their way to HQPlayer, collected for songcheck.py."""
        with self.guard:
            if self.tee is not None and 0 <= len(self.tee) - pos < len(d):
                self.tee += d[len(self.tee) - pos:]

    @property
    def size(self):
        return self.stream.size if self.stream else self.total - self.off if self.total else None

    @property
    def local(self):
        return f"http://{IP}:{PORT}/m/{self.no}.{'fx.wav' if self.fx else self.kind}"

    @property
    def mime(self):
        return MIME["wav" if self.fx else self.kind]

    # -- through the Analog Workshop
    def effects(self, at=0.0):
        """Ask the workshop to play this song through its effects; False: it is off, HQPlayer gets the original."""
        self.fx = None
        if not shop["up"] or self.stream and not self.stream.pcm:
            return False
        if self.tee is not None and self.mem is None:
            self.mem, self.loading = self.tee, True
            threading.Thread(target=self.load, daemon=True).start()
        try:
            r = workshop({"do": "open", "src": f"http://127.0.0.1:{PORT}/m/{self.no}.{self.kind}", "tag": f":{PORT}/m/{self.no}.", "at": at}, 25)
        except (OSError, ValueError) as e:
            r = {"ok": False, "error": type(e).__name__}
        if r.get("ok"):
            self.fx, self.seg = r, (0, float(r["at"]))
        elif not r.get("off"):
            log(f"song {self.no}: not through the workshop,", r.get("error"))
        return bool(self.fx)

    def load(self):
        """The whole file at once, so that a jump inside the song does not have to wait for the network."""
        tries = 0
        while self.loading and len(self.mem) < self.size and tries < 5 and not state["stop"]:
            try:
                with fetch(self.url, self.off + len(self.mem), self.off + self.size - 1)[0] as r:
                    while self.loading:
                        d = r.read(65536)
                        if not d:
                            break
                        with self.guard:
                            if self.mem is None:
                                return
                            self.mem += d
            except Exception as e:
                log("source:", type(e).__name__, getattr(e, "code", ""))
            tries += 1
            time.sleep(.3)
        self.loading = False

    def time_of(self, p):
        """HQPlayer's position in the long WAV -> position in the song."""
        v, at = self.seg                         # before that second HQPlayer is still on its way to the new place
        return min(at + max(0, p - v), self.fx["dur"]) if self.fx else p

    def jump(self, sec, end=False):
        """Go on at this second; the workshop writes the place behind the music that is on its way, HQPlayer goes there."""
        with self.hop:
            f = self.fx
            r = workshop({"do": "seek", "id": f["id"], "to": sec, "end": end}, 20)
            if not r.get("ok"):
                return False
            self.seg = r["seam"], float(sec)
            soap("Seek", clock(r["seam"]))
            return True


def original(t, twice=False):
    """Answers name the song by the address that the app knows."""
    for s in list(songs.values()):
        one = html.escape(s.url, quote=False)
        mine = re.escape(f"http://{IP}:{PORT}/m/{s.no}.") + r"[a-z0-9.]+"
        if s.fx and (f"/m/{s.no}.fx.wav" in t or s is current() and "TrackURI" not in t):
            n = clock_(s.fx["dur"])
            t = re.sub(r"(<(?:TrackDuration|MediaDuration|CurrentMediaDuration)>)\d+:\d+:\d+[^<]*", rf"\g<1>{n}", t)
            t = re.sub(r"((?:CurrentTrackDuration|CurrentMediaDuration) val=(?:&quot;|\"))\d+:\d+:\d+[\d.]*", rf"\g<1>{n}", t)
            t = re.sub(r"(<(?:RelTime|AbsTime)>|(?:RelativeTimePosition|AbsoluteTimePosition) val=(?:&quot;|\"))(\d+:\d+:\d+[\d.]*)", lambda m: m[1] + clock_(s.time_of(seconds(m[2]))), t)
        t = re.sub(r"(<(?:TrackURI|CurrentURI|NextURI)[^>]*>)" + mine + "<", lambda m: m[1] + one + "<", t)
        t = re.sub(mine, lambda m: html.escape(html.escape(s.url)), t)
    return t


def clock_(x):
    return f"{int(x) // 3600}:{int(x) // 60 % 60:02}:{int(x) % 60:02}"


def clock(x):
    return f"<Unit>REL_TIME</Unit><Target>{clock_(x)}</Target>"


def seconds(v):
    try:
        return sum(float(n) * k for n, k in zip(v.split(":"), (3600, 60, 1))) if v.count(":") == 2 else 0.0
    except ValueError:
        return 0.0


# ---- the Analog Workshop ------------------------------------------------------------------------------------
shop = {"up": False}


def workshop(q, wait=3):
    r = U.Request(f"http://127.0.0.1:{VST}/phone", json.dumps(q).encode(), {"Content-Type": "application/json"})
    with U.urlopen(r, timeout=wait) as x:
        return json.loads(x.read())


def leave(keep=None):
    """HQPlayer waits for the rest of the last song before it takes a new one or stops: end it."""
    for s in list(songs.values()):
        if s is not keep:
            let_go(s.fx)
            if keep:
                s.loading, s.mem = False, None


def let_go(f):
    if f and not f.get("left"):
        f["left"] = True
        try:
            workshop({"do": "close", "id": f["id"]})
        except (OSError, ValueError):            # it was switched off
            pass


def current():
    """The song that HQPlayer has from a phone."""
    return songs.get(track.get("no"))


def goto(sec, end=False):
    """Jump inside the song; end: it is skipped, its last seconds are silent."""
    s = current()
    if not s or not s.fx:
        return soap("Seek", clock(sec))
    if not s.jump(sec, end):                     # its WAV is already finished
        change(s, sec)


def change(s, at, fx=True):
    """The song that is playing once more from this second on: through the workshop, or (fx False) as the original file."""
    old = s.fx
    if fx and not s.effects(at):
        return False
    if not fx:
        s.fx = None
    state["calm"] = time.time() + 7              # the app must not take the short gap for a stop
    body = H.with_song(None, "", "SetAVTransportURI", s.meta, s)
    let_go(old)
    r = U.Request(hq() + "/control/av-transport", body, {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{KIND}service:AVTransport:1#SetAVTransportURI"'})
    U.urlopen(r, timeout=20).read()
    soap("Play", "<Speed>1</Speed>")
    if not fx and at > 1:
        soap("Seek", clock(at))
    state["last"] = body
    log(f"song {s.no}: goes on at {at:.0f} s", "through the workshop" if fx else "as the original file")
    return True


def where(s):
    """(position in the song, its length), from HQPlayer."""
    t = soap("GetPositionInfo")
    return s.time_of(seconds(value("RelTime", t))), s.fx["dur"] if s.fx else seconds(value("TrackDuration", t))


def shopkeeper():
    """Is the workshop there, and has somebody switched an effect on in the middle of a song?"""
    n = 0
    while not state["stop"]:
        time.sleep(1)
        n += 1
        s, ours = current(), False
        if n % 3 and not (s and shop["up"]):
            continue
        c = socket.socket()
        c.settimeout(.3)
        up = c.connect_ex(("127.0.0.1", VST)) == 0
        c.close()
        if up != shop["up"]:
            shop["up"] = up
            log("workshop:", "here" if up else "not running")
        try:
            if not up or not s or s.fx or s.stream and not s.stream.pcm or time.time() - state.get("song", 0) < 4 or hold["t"] or track.get("next"):
                continue
            if not workshop({"do": "active"}).get("active") or playing() != (2, True):
                continue
            at, end = where(s)
            if 1 < at < end - 12:
                change(s, at + 1)
        except Exception as e:
            log("workshop:", type(e).__name__, str(e)[:120])
            time.sleep(10)


# ---- "Stop" ------------------------------------------------------------------------------------------------
# Apps send Stop before every new song. A real stop closes HQPlayer's output and the DAC has to lock again
# (3 s more until the song starts), so HQPlayer is only paused at first; the real stop follows after HOLD
# seconds if no new song arrives.
HOLD = 5
hold = {"t": None}
hlock = threading.RLock()


def soap(act, args=""):
    st = KIND + "service:AVTransport:1"
    b = (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
         f'<u:{act} xmlns:u="{st}"><InstanceID>0</InstanceID>{args}</u:{act}></s:Body></s:Envelope>').encode()
    r = U.Request(hq() + "/control/av-transport", b, {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{st}#{act}"'})
    return U.urlopen(r, timeout=20).read().decode("utf-8", "replace")


def release():
    """Forget a waiting stop; True if there was one."""
    with hlock:
        t, hold["t"] = hold["t"], None
        if t:
            t.cancel()
        return bool(t)


def real_stop(t=None):
    with hlock:
        if t is not None and hold["t"] is not t:
            return                               # a new song came in the meantime
        hold["t"] = None
        if other():                              # Roon has taken over in the meantime
            return
        track["done"] = True
        try:
            leave()
            soap("Stop")
            state["at"] = time.time()
            log("stopped for good")
            threading.Thread(target=home, args=(10,), daemon=True).start()
        except Exception as e:
            log("stop:", type(e).__name__)


def soft_stop(wait=HOLD):
    """Silence at once, output stays open. False if HQPlayer is not playing."""
    with hlock:
        if hold["t"]:
            return True
        try:
            s = value("CurrentTransportState", soap("GetTransportInfo"))
            if s not in ("PLAYING", "PAUSED_PLAYBACK"):
                return False
            t = threading.Timer(wait, lambda: real_stop(t))
            t.daemon = True
            hold["t"] = t                        # before the pause: its notice must already say "stopped"
            if s == "PLAYING":
                soap("Pause")
        except Exception:
            hold["t"] = None
            return False
        t.start()
        return True


def answer(act, svc, inner=""):
    return (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{act}Response xmlns:u="{KIND}service:{svc}:1">{inner}</u:{act}Response></s:Body></s:Envelope>').encode()



FAULT = (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
         '<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail><UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
         '<errorCode>401</errorCode><errorDescription>Invalid Action</errorDescription></UPnPError></detail></s:Fault></s:Body></s:Envelope>').encode()


def usn(t):
    return UDN if t == UDN else f"{UDN}::{t}"


def ssdp():
    while not state["stop"]:
        s, n, t0 = None, state["join"], time.time()
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", 1900))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton(G), socket.inet_aton(IP)))
            s.settimeout(1)
            while not state["stop"] and n == state["join"] and time.time() - t0 < 900:    # joins again now and then
                try:
                    d, a = s.recvfrom(4096)
                except OSError:
                    continue
                reply(s, d.decode("latin1"), a)
        except OSError as e:
            if time.time() - seen.get("ssdp", 0) > 600:
                seen["ssdp"] = time.time()
                log("search port:", e)
            time.sleep(5)
        finally:
            if s:
                s.close()


def reply(s, d, a):
    if not d.startswith("M-SEARCH") or not state["ok"] or not local(a[0]):
        return
    st = (re.search(r"(?im)^ST:\s*(.*?)\s*$", d) or [0, ""])[1]
    for t in TYPES if st == "ssdp:all" else [st] if st in TYPES else []:
        m = (f"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=300\r\nDATE: {time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime())}\r\nEXT:\r\n"
             f"LOCATION: {loc()}\r\nSERVER: {SERVER}\r\nST: {t}\r\nUSN: {usn(t)}\r\n\r\n").encode()
        try:
            s.sendto(m, a)
        except OSError:
            pass


def notify(kind):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 4)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(IP))
        for t in TYPES:
            m = f"NOTIFY * HTTP/1.1\r\nHOST: {G}:1900\r\n"
            if kind == "alive":
                m += f"CACHE-CONTROL: max-age=300\r\nLOCATION: {loc()}\r\nSERVER: {SERVER}\r\n"
            m += f"NT: {t}\r\nNTS: ssdp:{kind}\r\nUSN: {usn(t)}\r\n\r\n"
            s.sendto(m.encode(), (G, 1900))
    except OSError:                              # the network is just changing
        pass
    finally:
        s.close()


def down(t):
    return re.sub(r"(urn:schemas-upnp-org:(?:device|service):\w+):[23]\b", r"\g<1>" + V, t)


def value(tag, t):
    m = re.search(rf"(?s)<{tag}[^>]*>(.*?)</{tag}>", t)
    return html.unescape(m[1]) if m else ""


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "HQPRemote/1"

    def log_message(self, *a):
        pass

    def parse_request(self):
        if super().parse_request() and local(self.client_address[0]):
            return True
        self.close_connection = True
        return False

    def out(self, code, body=b"", head=()):
        self.send_response(code)
        for k, v in head:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def ask(self, method, body=None, head=None):
        r = U.Request(hq() + self.path, body, head or {}, method=method)
        try:
            with U.urlopen(r, timeout=20) as x:
                return x.status, x.read(), dict(x.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)
        except OSError:                          # HQPlayer is not running
            return 503, b"", {}

    def song(self):
        m = re.match(r"/m/(\d+)\.", self.path)
        s = songs.get(int(m[1])) if m else None
        if not s or self.client_address[0] not in (IP, "127.0.0.1"):
            return self.out(404)
        if ".fx." in self.path:
            return self.through(s)
        n = s.size
        a, b, code = 0, (n - 1 if n else None), 200
        g = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if g and n and (g[1] or g[2]):
            a = int(g[1]) if g[1] else max(0, n - int(g[2]))
            b = min(int(g[2]), n - 1) if g[1] and g[2] else n - 1
            if a >= n:
                return self.out(416, b"", [("Content-Range", f"bytes */{n}")])
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", MIME[s.kind])
        self.send_header("Accept-Ranges", "bytes" if n else "none")
        if n:
            self.send_header("Content-Length", str(b - a + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {a}-{b}/{n}")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.command == "HEAD":
            return
        if s.stream:
            g, t0, sent = s.stream.read(a, b), time.time(), 0
            try:
                for d in g:
                    self.wfile.write(d)
                    if not sent:
                        log(f"song {s.no}: bytes {a}- on their way after {time.time() - t0:.1f}s")
                    sent += len(d)
            except OSError:
                pass
            finally:
                g.close()
                log(f"song {s.no}: bytes {a}- closed after {sent / 1e6:.1f} MB, {time.time() - t0:.1f}s")
            return
        pos, tries = a, 0
        while s.mem is not None and b is not None and pos <= b and not state["stop"]:
            m = s.mem
            if pos < len(m):
                d = bytes(m[pos:min(pos + 65536, b + 1)])
                try:
                    self.wfile.write(d)
                except OSError:
                    return
                pos += len(d)
            elif s.loading and pos - len(m) < 3_000_000:
                time.sleep(.03)
            else:
                break
        while (b is None or pos <= b) and tries < 6 and not state["stop"]:
            try:
                r = fetch(s.url, s.off + pos, None if b is None else s.off + b)[0]
            except Exception as e:
                tries += 1
                log("source:", type(e).__name__, getattr(e, "code", ""), "at", pos)
                time.sleep(min(tries, 3))
                continue
            with r:
                while True:
                    try:
                        d = r.read(65536)
                    except Exception:
                        d = b""
                    if not d:
                        break
                    try:
                        self.wfile.write(d)
                    except OSError:
                        return                   # HQPlayer closed the stream
                    s.keep(pos, d)
                    pos += len(d)
            if b is None:
                break
            if pos <= b:
                tries += 1
                log("source ended early at", pos, "of", b + 1)

    def through(self, s):
        """HQPlayer fetches a song that goes through the workshop."""
        if s.fx and s.fx.get("left") and self.command != "HEAD":
            s.effects()                          # stopped, now played again
        f = s.fx
        if not f:
            return self.out(404)
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Accept-Ranges", "none")
        self.send_header("Content-Length", str(f["size"]))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.command == "HEAD":
            return
        t0, n = time.time(), 0
        try:
            with U.urlopen(f"http://127.0.0.1:{VST}/p/{f['id']}.wav", timeout=30) as r:
                s.seg = 0, float(r.headers.get("X-At") or 0)
                r.fp.raw._sock.settimeout(None)      # it pauses whenever the music pauses
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
                while True:
                    d = r.read1(65536)
                    if not d:
                        break
                    try:
                        self.wfile.write(d)
                    except OSError:
                        return
                    if not n:
                        log(f"song {s.no}: through the workshop, first sound after {time.time() - t0:.2f} s")
                    n += len(d)
        except Exception as e:
            log("workshop:", type(e).__name__, str(e)[:120])
        try:
            if workshop({"do": "active", "id": f["id"]}, 1).get("over"):
                return
        except (OSError, ValueError):
            shop["up"] = False
        if s.fx is f and not f.get("left") and current() is s and not state["stop"]:       # the workshop was switched off or broke down
            threading.Thread(target=self.alone, args=(s,), daemon=True).start()

    @staticmethod
    def alone(s):
        try:
            if playing() == (2, True):
                change(s, where(s)[0], False)
        except Exception as e:
            log("workshop:", type(e).__name__, str(e)[:120])

    def do_GET(self):
        if self.path.startswith("/m/"):
            return self.song()
        if self.path in ("/info", "/quit"):      # for server.py
            if self.client_address[0] != "127.0.0.1":
                return self.out(404)
            if self.path == "/quit":
                state["stop"] = True
            return self.out(200, json.dumps({"ok": True, "code": CODE, "hq": state["ok"], "phone": state["phone"],
                                             "ip": IP, "home": os.path.dirname(os.path.abspath(__file__)), "cap": keep["cap"], "ffmpeg": os.path.isfile(FFMPEG), "idle": time.time() - state["at"] > 60 and not occupied()}).encode(), [("Content-Type", "application/json")])
        if self.path == "/curve" and self.client_address[0] == "127.0.0.1":
            s = songs.get(track.get("no"))
            return self.out(200, json.dumps({"no": track.get("no"), "step": 250, "curve": s.curve if s else None}).encode(), [("Content-Type", "application/json")])
        if (self.path == "/now" or self.path.startswith("/art/")) and self.client_address[0] == "127.0.0.1":
            img = track.get("img")
            if self.path != "/now":
                return self.out(200, img[1], [("Content-Type", img[0])]) if img and self.path == f"/art/{track['no']}" else self.out(404)
            s = current()
            fx = {"dur": s.fx["dur"], "v": s.seg[0], "at": s.seg[1]} if s and s.fx else None
            return self.out(200, json.dumps({**{k: v for k, v in track.items() if k != "img"}, "art": bool(img), "fx": fx}).encode(), [("Content-Type", "application/json")])
        c, b, h = self.ask("GET")
        t = down(b.decode("utf-8", "replace"))
        if self.path == "/root.xml":
            if time.time() - seen.get(("root", self.client_address[0]), 0) > 600:
                log("description read by", self.client_address[0], "|", self.headers.get("User-Agent", "")[:80])
            seen[("root", self.client_address[0])] = time.time()
            t = re.sub(r"<friendlyName>.*?</friendlyName>", f"<friendlyName>{NAME}</friendlyName>", t)
            t = re.sub(r"<UDN>.*?</UDN>", f"<UDN>{UDN}</UDN>", t)
            t = re.sub(r"<URLBase>.*?</URLBase>", "", t)
        elif "rendering-control" in self.path:   # HQPlayer's range ends at its own limit, so its level looks like "full"
            t = re.sub(r"(<name>Volume</name>.*?<maximum>)\d+", r"\g<1>100", t, count=1, flags=re.S)
        self.out(c, t.encode(), [("Content-Type", 'text/xml; charset="utf-8"')])

    do_HEAD = do_GET

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/do":                   # from server.py; the header keeps web pages out
            if self.client_address[0] != "127.0.0.1" or self.headers.get("X-HQP") != "1":
                return self.out(404)
            try:
                d = json.loads(body)
                return self.out(200 if control(str(d.get("cmd")), float(d.get("pos") or 0)) else 409)
            except Exception as e:
                log("card:", type(e).__name__, str(e)[:120])
                return self.out(502)
        t = body.decode("utf-8", "replace")
        act = self.headers.get("SOAPACTION", "").strip('"').split("#")[-1]
        info = ""
        state["at"] = time.time() if act in ("Play", "SetAVTransportURI", "GetPositionInfo", "Seek") else state["at"]
        if act in ("SetAVTransportURI", "SetNextAVTransportURI"):
            u = urlsplit(value("CurrentURI" if act.startswith("SetAV") else "NextURI", t))
            meta = value("CurrentURIMetaData" if act.startswith("SetAV") else "NextURIMetaData", t)
            info = f"host={u.hostname} file=*{u.path[-6:]} type={(re.search(r'protocolInfo=.([^\" ]*)', meta) or [0, '-'])[1][:70]} title={html.unescape(value('dc:title', meta))[:40]!r} meta={len(meta)}"
        s = None
        own = None
        who = self.client_address[0]
        quiet, heard[who] = time.time() - heard.get(who, 0), time.time()
        if quiet > 60 and act in ("GetVolume", "SetAVTransportURI") and who not in rcs:
            fresh(who)                           # a new connection, also from apps that do not subscribe
        if act == "GetVolume":
            own = answer(act, "RenderingControl", f"<CurrentVolume>{shown(who)}</CurrentVolume>")
        elif act in ("GetVolumeDB", "SetVolumeDB"):      # optional in the standard; would give the real level away
            return self.out(500, FAULT, [("Content-Type", 'text/xml; charset="utf-8"')])
        elif act in ("Stop", "Pause", "Seek", "SetVolume", "SetMute") and other():
            own = answer(act, "RenderingControl" if act[:3] == "Set" else "AVTransport")
            info = "ignored, something else is playing"
        elif act == "SetVolume":
            try:
                body, info = level(t, who)
            except (OSError, ValueError):        # HQPlayer is just closing
                return self.out(503)
            low_soon(who)
        elif act == "SetMute" and value("DesiredMute", t).lower() in ("0", "false", "no"):
            own = answer(act, "RenderingControl")            # HQPlayer has no mute, so it is never muted
        elif act == "Stop" and soft_stop():
            state["ended"] = True
            own = answer(act, "AVTransport")
        elif act == "GetMute":
            own = answer(act, "RenderingControl", "<CurrentMute>0</CurrentMute>")
        elif act == "Play" and release():        # stop, then play the same song again: from the beginning
            try:
                goto(0)
            except Exception as e:
                log("back to the start:", type(e).__name__)
        elif act == "Seek" and value("Unit", t) in ("REL_TIME", "ABS_TIME") and current() and current().fx:
            try:
                n = seconds(value("Target", t))
                goto(n)
                state["jump"] = (time.time(), n)
                own = answer(act, "AVTransport")
                info = f"to {n:.0f} s"
            except Exception as e:
                log("jump:", type(e).__name__, str(e)[:120])
                return self.out(500, FAULT, [("Content-Type", 'text/xml; charset="utf-8"')])
        if own:
            if act != "GetMute" and (act != "GetVolume" or (who, act) not in seen):
                log(act, "from", who, "-> answered here", info)
            seen[(who, act)] = 1
            return self.out(200, own, [("Content-Type", 'text/xml; charset="utf-8"'), ("EXT", ""), ("Server", SERVER)])
        if act in ("SetAVTransportURI", "SetNextAVTransportURI") and u.scheme in ("http", "https") and outside(u.hostname):
            try:
                s = Song(u.geturl())
                info += f" | label={s.label} real={s.real or s.first!r} tag={s.off} size={s.total} -> {s.kind}{f" {s.stream.rate} Hz, {s.stream.dur} s" if s.stream else ""} in {s.took:.1f}s"
                s.meta = meta
                if act == "SetAVTransportURI" and s.effects():
                    info += f" | through the workshop, {s.fx['dur']:.0f} s"
                body = self.with_song(t, act, meta, s)
                if act == "SetAVTransportURI":
                    leave(s)
                    release()
            except Exception as e:
                log("song:", type(e).__name__, str(e)[:200])
        c, b, h = self.ask("POST", body, {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": self.headers.get("SOAPACTION", "")})
        if act == "SetAVTransportURI" and c == 200:
            state.update(last=body, phone=self.client_address[0])
            if s:
                show(meta, s, who)
        if act == "Stop" and c != 200:           # nothing was playing: fine
            c, b = 200, answer(act, "AVTransport")
        if act == "Play" and c != 200 and state.get("last"):      # stopped earlier: load the last song again
            head = {"Content-Type": 'text/xml; charset="utf-8"'}
            for wait in (0, .7, 1.2):            # it also refuses for a moment while it is still stopping
                time.sleep(wait)
                if wait and other():
                    break
                c, b, h = self.ask("POST", state["last"], {**head, "SOAPACTION": f'"{KIND}service:AVTransport:1#SetAVTransportURI"'})
                if c == 200:
                    c, b, h = self.ask("POST", body, {**head, "SOAPACTION": self.headers.get("SOAPACTION", "")})
                log("last song loaded again ->", c)
                if c == 200:
                    break
        if c != 200 and s and not s.stream and not s.fx:
            why = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", b.decode("utf-8", "replace")))[:120]
            log("HQPlayer refused the", s.kind, "|", why, "| converting it here")
            try:
                s.decode()
                body = self.with_song(t, act, meta, s)
                c, b, h = self.ask("POST", body, {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": self.headers.get("SOAPACTION", "")})
                if c == 200 and act == "SetAVTransportURI":
                    state.update(last=body, phone=self.client_address[0])
                    show(meta, s, who)
            except Exception as e:
                log("song:", type(e).__name__, str(e)[:200])
        r = original(down(b.decode("utf-8", "replace")))
        if act == "GetTransportInfo" and hold["t"]:
            r = r.replace("PAUSED_PLAYBACK", "STOPPED")
        if act == "GetTransportInfo":
            r = calm(r)
        j = state.get("jump")
        if act == "GetPositionInfo" and j and time.time() - j[0] < 5:        # just after a jump HQPlayer's answer is 2 s behind
            n = int(min(j[1] + time.time() - j[0], seconds(value("TrackDuration", r)) or 1e9))
            r = re.sub(r"(<(?:RelTime|AbsTime)>)\d+:\d+:\d+[^<]*", rf"\g<1>{n // 3600}:{n // 60 % 60:02}:{n % 60:02}", r)
        if act == "GetPositionInfo" and time.time() - state.get("song", 0) < 12:
            log("app asks for the position:", value("RelTime", r), "of", value("TrackDuration", r))
        if act == "SetAVTransportURI":
            state.update(song=time.time(), jump=None)
        poll = act in ("GetPositionInfo", "GetTransportInfo", "GetVolume", "GetMute", "GetMediaInfo")
        if not poll or c != 200 or (self.client_address[0], act) not in seen:
            log(act, "from", self.client_address[0], "->", c, info, "" if c == 200 else re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r))[:160])
        seen[(self.client_address[0], act)] = 1
        self.out(c, r.encode(), [("Content-Type", 'text/xml; charset="utf-8"'), ("EXT", ""), ("Server", SERVER)])
        if act == "GetPositionInfo" and state.get("ask"):
            state["ask"].set()

    def with_song(self, t, act, meta, s):
        """The same command with the local address and tidy song details."""
        g = lambda k: html.escape(value(k, meta), quote=False)
        did = ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
               f'<item id="{s.no}" parentID="0" restricted="1"><dc:title>{g("dc:title") or "Phone"}</dc:title>'
               + "".join(f"<{k}>{g(k)}</{k}>" for k in ("dc:creator", "upnp:artist", "upnp:album", "upnp:albumArtURI") if g(k))
               + f'<upnp:class>object.item.audioItem.musicTrack</upnp:class><res protocolInfo="http-get:*:{s.mime}:*">{s.local}</res></item></DIDL-Lite>')
        k = "Current" if act == "SetAVTransportURI" else "Next"
        st = KIND + "service:AVTransport:1"
        return (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                f'<u:{act} xmlns:u="{st}"><InstanceID>0</InstanceID><{k}URI>{s.local}</{k}URI><{k}URIMetaData>{html.escape(did)}</{k}URIMetaData></u:{act}></s:Body></s:Envelope>').encode()

    def do_NOTIFY(self):
        """An event from HQPlayer: pass it on to the app with the app's own song address."""
        t = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
        self.out(200)
        to = callbacks.get(self.path)
        if not to or self.client_address[0] not in (IP, "127.0.0.1"):
            return
        head = {k: self.headers[k] for k in ("NT", "NTS", "SID", "SEQ") if self.headers.get(k)}
        t = original(down(t))
        t = re.sub(r"(Volume channel=(?:&quot;|\")Master(?:&quot;|\") val=(?:&quot;|\"))-?\d+", rf"\g<1>{shown(urlsplit(to).hostname)}", t)
        t = re.sub(r"(?:&lt;|<)VolumeDB .*?/(?:&gt;|>)", "", t)
        if hold["t"]:
            t = t.replace("PAUSED_PLAYBACK", "STOPPED")
        t = calm(t)
        who = urlsplit(to).hostname
        try:
            r = None
            if "metadata-1-0/RCS/" in t:
                with nlock:
                    if head.get("SEQ") == "0":
                        rcs[who] = {"to": to, "sid": head.get("SID", ""), "n": -1, "lock": threading.Lock()}
                    r = rcs.get(who)
            if r and r["sid"] == head.get("SID"):
                with r["lock"]:                  # one after the other, but never waiting for another phone
                    r["n"] += 1
                    head["SEQ"] = str(r["n"])
                    tell(to, t, head)
            else:
                tell(to, t, head)
        except Exception as e:
            if (to, "bad") not in seen:
                log("event not delivered:", type(e).__name__)
            seen[(to, "bad")] = 1

    def events(self):
        keep = {k: self.headers[k] for k in ("CALLBACK", "NT", "SID", "TIMEOUT") if self.headers.get(k)}
        m = re.search(r"<(http://[^>]+)>", keep.get("CALLBACK", ""))
        if m:
            if urlsplit(m[1]).hostname != self.client_address[0]:
                return self.out(412)
            k = "/ev/" + uuid.uuid5(uuid.NAMESPACE_URL, m[1] + self.path).hex
            callbacks[k] = m[1]
            if "rendering-control" in self.path:
                fresh(self.client_address[0])
            save()
            keep["CALLBACK"] = f"<http://{IP}:{PORT}{k}>"
        c, b, h = self.ask(self.command, None, keep)
        if self.command == "UNSUBSCRIBE":
            c = 200
        if m:
            log(self.command, self.path, "from", self.client_address[0], "->", c)
        self.out(c, b"", [(k, h[x]) for x in h for k in ("SID", "TIMEOUT") if x.upper() == k])

    do_SUBSCRIBE = do_UNSUBSCRIBE = events


def calm(t):
    """While the same song is handed over again, the app hears that it plays on."""
    return re.sub(r"\b(STOPPED|TRANSITIONING|NO_MEDIA_PRESENT|PAUSED_PLAYBACK)\b", "PLAYING", t) if time.time() < state.get("calm", 0) and not hold["t"] else t


def volume():
    st = KIND + "service:RenderingControl:1"
    b = (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
         f'<u:GetVolume xmlns:u="{st}"><InstanceID>0</InstanceID><Channel>Master</Channel></u:GetVolume></s:Body></s:Envelope>').encode()
    r = U.urlopen(U.Request(hq() + "/control/rendering-control", b, {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{st}#GetVolume"'}), timeout=5).read().decode()
    return int(value("CurrentVolume", r))


vlock = threading.Lock()


def shown(who):
    """The number an app is told: during quick presses its own, otherwise the small one."""
    return LOW if who in sent else told.get(who, LOW)


def tell(to, t, head):
    U.urlopen(U.Request(to, t.encode(), {"Content-Type": 'text/xml; charset="utf-8"', **head}, method="NOTIFY"), timeout=5).read()


def fresh(who):
    """A phone connects: its app starts at the small number, HQPlayer at the user's own level."""
    told.pop(who, None)
    sent.discard(who)
    home()


def home(wait=0):
    """What a phone did to the volume ends with its connection. Only while nothing plays, never while it is heard."""
    try:
        end = time.time() + wait                             # HQPlayer needs a moment to stop
        while playing()[0] and time.time() < end:
            time.sleep(.5)
        with vlock:
            if keep["cap"] is None or keep["mine"] in (None, keep["cap"]) or playing()[0] or volume() != keep["mine"]:
                return
            n = keep["cap"]
            st = KIND + "service:RenderingControl:1"
            b = (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                 f'<u:SetVolume xmlns:u="{st}"><InstanceID>0</InstanceID><Channel>Master</Channel><DesiredVolume>{n}</DesiredVolume></u:SetVolume></s:Body></s:Envelope>').encode()
            U.urlopen(U.Request(hq() + "/control/rendering-control", b, {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{st}#SetVolume"'}), timeout=5).read()
            log("volume back to the user's own level:", keep["mine"], "->", n)
            keep["mine"] = n
            save()
    except (OSError, ValueError) as e:
        log("volume not put back:", type(e).__name__)


def low_soon(who):
    """Half a second after the last press the app gets the small number again, so the phone's speaker stays quiet."""
    old = again.pop(who, None)
    if old:
        old.cancel()
    again[who] = x = threading.Timer(.5, low_now, (who,))
    x.daemon = True
    x.start()


def low_now(who):
    if told.get(who, LOW) == LOW or who not in rcs:
        return
    ev = html.escape(f'<Event xmlns="urn:schemas-upnp-org:metadata-1-0/RCS/"><InstanceID val="0"><Volume channel="Master" val="{LOW}"/></InstanceID></Event>')
    try:
        r = rcs[who]
        with r["lock"]:
            r["n"] += 1
            tell(r["to"], f'<?xml version="1.0" encoding="utf-8"?><e:propertyset xmlns:e="urn:schemas-upnp-org:event-1-0"><e:property><LastChange>{ev}</LastChange></e:property></e:propertyset>',
                   {"NT": "upnp:event", "NTS": "upnp:propchange", "SID": r["sid"], "SEQ": str(r["n"])})
        sent.add(who)
        log("small number sent to", who, "again")
    except Exception as e:
        log("small number not delivered:", type(e).__name__)


def counted(who, v):
    """The number the app counted from: the small one if it took it over, else its own last one."""
    own = told.get(who, LOW)
    if who not in sent:
        return own
    sent.discard(who)
    step = lambda b: v in (b + 10, max(b - 10, 0))           # QQ Music and Bilibili go in steps of ten
    if step(LOW) != step(own):
        if follows.get(who) != step(LOW):
            log("the app of", who, "takes the small number over" if step(LOW) else "keeps its own number")
        follows[who] = step(LOW)
    return LOW if follows.get(who, True) else own


def level(t, who):
    """A phone's volume command. The app counts from its own small number, so only the change matters: one press is
    5 dB, a slider moved further goes further. Never louder than the level set in the remote or in HQPlayer."""
    try:
        v = int(value("DesiredVolume", t))
    except ValueError:
        v = None
    with vlock:
        now = volume()
        was = told.get(who, LOW) if v is None else counted(who, max(v, 0))
        if keep["cap"] is None or now != keep["mine"]:       # not where a phone left it: set elsewhere
            keep["cap"] = now
        d = 0 if v is None else v - was
        if v is not None and v <= 0 and was <= 10:           # at the bottom of the app's scale: still one press down
            d = -5
        elif abs(d) <= 10:
            d = max(-5, min(5, d))
        n = max(0, min(now + d, keep["cap"]))
        keep["mine"] = n
        if v is not None:
            told[who] = max(0, min(v, 100))
        save()
    return re.sub(r"(<DesiredVolume[^>]*>)[^<]*", rf"\g<1>{n}", t).encode(), f"app {was} -> {v}, HQPlayer {now} -> {n} (limit {keep['cap']})"


# ---- the song from the phone, for the card in the remote ------------------------------------------------------
track = {}                                   # no, title, artist, album, app, phone, img
APPS = (("QQ", r"qqmusic|\.qq\.com|gtimg\."), ("NetEase", r"\.126\.net|\.163\.com|netease"), ("Bilibili", r"bilivideo|hdslb|bilibili"),
        ("Kugou", r"kugou"), ("Kuwo", r"kuwo"))


busy = threading.Lock()                      # one song is looked at after the other


def treble(c, rate):
    """Does the treble end like a cut? Returns (verdict, kHz of the cut). c: dB in steps of 250 Hz.

    MP3 up to 192k and AAC 128k end in a cut at 16-18.5 kHz, MP3 320k near 20 kHz. Some masters are filtered near
    20 kHz too, so a cut there is only a doubt. AAC 256k and MP3 V0 leave no cut and are not recognised.
    A fall of 30 dB counts as a cut. Quiet music has less treble than that above the noise of 16 bit: up to 19 kHz a
    fall of 20 dB is enough when only even noise follows.
    """
    if rate >= 88200:                            # a hi-res file with nothing above the range of a CD: converted upwards
        top = max(c[72:83])
        if top - max(c[108:]) >= 30:
            return "up", max(i for i in range(72, 108) if c[i] > top - 18) / 4 + .25
    at = list(range(52, min(len(c) - 6, 82)))    # 13 to 20.25 kHz
    fall = {i: c[i] - max(c[i + 3:]) for i in at}
    hit = [i for i in at if fall[i] >= (20 if i < 76 and max(c[i + 3:]) - min(c[i + 3:]) < 4 else 30)]
    if not hit:
        return "clean", 0
    big = max(fall[i] for i in hit)
    i = next(i for i in hit if fall[i] >= big - 3)
    i = max(j for j in hit if j >= i and c[i] - c[j] < 12)                       # the last point before the fall
    k = i / 4 + .25
    return "lossy" if k <= 19 else "doubt", k


def inside(s):
    """Dynamics, loudness, true peak and treble of the song that is playing, calculated by songcheck.py at the lowest
    priority. The bytes are those that HQPlayer has just fetched; only what it left out is loaded here."""
    mine = lambda: track.get("no") == s.no and not state["stop"]
    new = {"state": "no"}
    try:
        if s.stream or s.tee is None:
            return
        time.sleep(3)
        n, still = -1, 0
        while mine() and len(s.tee) < s.size and still < 6:
            time.sleep(1)
            still = still + 1 if len(s.tee) == n else 0
            n = len(s.tee)
        while mine() and len(s.tee) < s.size:
            with fetch(s.url, s.off + len(s.tee), s.off + s.size - 1)[0] as r:
                d = r.read(1 << 20)
                while d and mine():
                    s.keep(len(s.tee), d)
                    d = r.read(1 << 20)
        with busy:
            if not mine():
                return
            t0 = time.time()
            p = subprocess.run([sys.executable, "-X", "utf8", "-I", os.path.join(HERE, "songcheck.py"), FFMPEG, "-"], input=bytes(s.tee),
                               capture_output=True, timeout=120, creationflags=0x08000000 | 0x40)
        r = json.loads(p.stdout or b"{}")
        if "curve" not in r:
            log(f"song {s.no}: not analysed,", r.get("error") or p.stderr.decode("utf-8", "replace").strip()[-160:])
            return
        f = s.file
        look, cut = treble(r["curve"], r["rate"])
        given = f.get("sum")
        new = {"state": "ok", "dr": r["dr"], "lufs": r["lufs"], "lra": r["lra"], "tp": r["tp"], "look": "" if f["lossy"] else look, "cut": cut, "real_bits": r["real_bits"],
               "md5": None if not given or not int(given, 16) else given == r["md5"].get(str(f.get("bits"))), "rate": f.get("rate") or r["rate"]}
        n = round(s.size * 8 / r["sec"] / 1000) if r["sec"] else 0
        if not f.get("kbps") or f["fmt"] == "MP3" and abs(n / f["kbps"] - 1) > .08:        # variable bit rate: the average counts
            new.update(kbps=n, vbr=f["fmt"] == "MP3")
        s.curve = r["curve"]
        log(f"song {s.no}: {f['fmt']} {f.get('bits', '')}/{new['rate']} {new.get('kbps') or f.get('kbps')} kbit/s, DR {r['dr']}, {r['lufs']} LUFS, peak {r['tp']} dB, "
            f"treble {look} {cut or ''}, checksum {new['md5']}, {r['real_bits']} real bits, calculated in {time.time() - t0:.1f}s")
    except Exception as e:
        log(f"song {s.no}: not analysed,", type(e).__name__, str(e)[:160])
    finally:
        s.tee = None
        s.file = {**s.file, **new}
        if track.get("no") == s.no:
            track["file"] = s.file


def show(meta, s, who):
    """Remember what the app said about its song; the picture is fetched meanwhile."""
    g = lambda *k: next((v for v in (re.sub(r"<[^>]+>", "", value(x, meta)).strip() for x in k) if v), "")
    art = g("upnp:albumArtURI")
    app = next((n for n, x in APPS if re.search(x, f"{urlsplit(s.url).hostname} {urlsplit(art).hostname}")), "")
    track.clear()
    track.update(no=s.no, title=g("dc:title")[:200], artist=g("upnp:artist", "dc:creator")[:200], album=g("upnp:album")[:200], app=app, phone=who, t=int(time.time()), img=None, file=s.file)
    threading.Thread(target=inside, args=(s,), daemon=True).start()
    threading.Thread(target=picture, args=(s.no, art), daemon=True).start()


def picture(no, url):
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not outside(u.hostname):
        log("picture: none named by the app")
        return
    try:
        with U.urlopen(U.Request(url, headers=UA), timeout=8) as r:
            d = r.read(4_000_001)
        kind = ("image/jpeg" if d[:3] == b"\xff\xd8\xff" else "image/png" if d[:8] == b"\x89PNG\r\n\x1a\n"
                else "image/webp" if d[:4] == b"RIFF" and d[8:12] == b"WEBP" else "")
        if kind and len(d) <= 4_000_000 and track.get("no") == no:
            track["img"] = (kind, d)
        log("picture:", kind or "unknown type", len(d), "bytes from", u.hostname)
    except Exception as e:
        log("picture:", type(e).__name__)


slow = {}                                    # phone: how often in a row its app did not take the short way


def skip(s, length):
    """The end of the song at once: the app sends the next one when it knows that the last one is over.

    It is told that the music plays, asks for the position and hears "at the end"; then the song is stopped. An app
    that does not take it gets the last 3 seconds after all.
    """
    no, who = track.get("no"), track.get("phone")
    short = slow.get(who, 0) < 2
    if s == 2:
        soap("Pause")
    goto(max(0, length - 3), True)
    if s == 2:
        time.sleep(.4)
    ask = threading.Event()
    state.update(song=time.time(), jump=(time.time(), length if short else max(0, length - 3)), ask=ask, ended=False)
    soap("Play", "<Speed>1</Speed>")
    if not short or not ask.wait(2):
        return
    time.sleep(.15)                              # let the app read the answer first
    if track.get("no") != no or not soft_stop(12):
        return
    track["next"] = True                         # the card waits for the next song
    t = hold["t"]

    def look():
        time.sleep(4)
        with hlock:
            if state["ended"] or t is None or hold["t"] is not t or track.get("no") != no:
                slow.pop(who, None)
                return
            release()
            try:
                still = playing() == (1, True)
            except (OSError, ValueError):
                still = False
            if not still:                        # stopped from somewhere else in the meantime: leave it so
                track["done"] = True
                return
            slow[who] = slow.get(who, 0) + 1
            state["jump"] = None
            log("the app of", who, "waits for the end of the song")
            try:
                soap("Play", "<Speed>1</Speed>")
            except Exception as e:
                log("next:", type(e).__name__)
    threading.Thread(target=look, daemon=True).start()


def control(cmd, pos):
    """The card's buttons. The app hears of it through HQPlayer's own notices."""
    s, ours = playing()
    if not ours or not s:
        return False
    if cmd == "pause":
        soap("Pause")
    elif cmd == "play":
        release()
        soap("Play", "<Speed>1</Speed>")
    elif cmd == "seek":
        # QQ Music counts the time itself and looks at the real position only when it hears that the music starts.
        # Without that it takes the end of the song for a stop by somebody else and does not send the next one.
        if s == 2:
            soap("Pause")
        goto(max(0, pos))
        if s == 2:
            time.sleep(.4)                       # else HQPlayer sends no notice of its own
            soap("Play", "<Speed>1</Speed>")
        state["song"] = time.time()              # write down what the app asks now
        state["jump"] = (time.time(), max(0, pos)) if s == 2 else None
    elif cmd == "next":
        skip(s, pos)
    else:
        return False
    log("card:", cmd, int(pos) if cmd in ("seek", "next") else "")
    return True


def outside(host):
    """No song addresses that point back to this computer's own services, however they are written."""
    try:
        return socket.inet_aton(host or "")[0] not in (0, 127)
    except OSError:
        h = (host or "").rstrip(".").lower()
        return bool(h) and ":" not in h and h != "localhost" and not h.endswith(".localhost")


class Web(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False                  # a second copy must fail here instead of sharing the port

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if not isinstance(e, OSError):
            log("error:", type(e).__name__, str(e)[:200])


def main():
    global IP
    try:
        srv = Web(("0.0.0.0", PORT), H)
    except OSError as e:
        return log("not started:", e)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=ssdp, daemon=True).start()
    threading.Thread(target=shopkeeper, daemon=True).start()
    log("started on", IP, "| ffmpeg:", "yes" if os.path.isfile(FFMPEG) else "not found, no videos")
    last, said, look = time.time(), 0.0, 0.0
    try:
        while not state["stop"]:
            now = time.time()
            ip = my_ip()
            if ip != IP or now - last > 60:      # another address, or the computer was asleep
                if ip != IP:
                    log("address", IP, "->", ip)
                    notify("byebye")
                IP = ip
                state["join"] += 1
                said = 0
            last = now
            was, state["ok"] = state["ok"], IP != "127.0.0.1" and alive()
            if state["ok"] and (not was or now - said > 20):
                notify("alive")
                said = now
            if state["ok"] != was:
                log("HQPlayer is here" if state["ok"] else "HQPlayer went away")
                if was:
                    notify("byebye")
                    release()
                    state["last"] = None
            if now - state["at"] > 900 and now - look > 60:
                look, busy = now, [s.stream for s in list(songs.values()) if s.stream and s.stream.main.poll() is None]
                try:
                    if busy and playing() in ((2, True), (1, True)):
                        busy = []
                except (OSError, ValueError):
                    pass
                for s in busy:
                    s.rest()
            time.sleep(2)
    finally:
        state["stop"] = True
        notify("byebye")
        for s in list(songs.values()):
            if s.stream:
                s.stream.close()
        log("ended")


if __name__ == "__main__":
    main()
