"""Songs that a phone casts (cast.py): the same effects as for Roon.
cast.py names the address of a song on this computer; the song is decoded here, goes through the effects and back to cast.py,
which hands it to HQPlayer. HQPlayer reads one long WAV from front to back and cannot go back in it. So a jump inside the song
appends the new place at the next whole second of that WAV, and HQPlayer is sent there: the time in HQPlayer is not the time of
the song. The answers name both ('seam' = second in the WAV, 'at' = second of the song)."""
import subprocess,threading,time,re,struct,itertools,math,os,shutil
import urllib.request as U
import numpy as np
from roonlink import Stream
H=os.path.dirname(os.path.abspath(__file__))
FFMPEG=shutil.which('ffmpeg') or next((p for p in (os.path.join(H,'ffmpeg.exe'),os.path.join(os.path.dirname(H),'ffmpeg.exe'),os.path.join(os.environ.get('LOCALAPPDATA',''),'Microsoft','WinGet','Links','ffmpeg.exe')) if os.path.isfile(p)),None)
FULL=4_290_000_000; SPARE=7200   # a WAV may not be larger; seconds left for jumps
class Web:
    """a song's address, read like a file: whole blocks, the latest ones are kept"""
    BLK=1<<18; closed=False
    def __init__(s,src): s.src=src; s.p=0; s.size=0; s.got={}; s.block(0)
    def block(s,i):
        if i not in s.got:
            with U.urlopen(U.Request(s.src,headers={'Range':f'bytes={i*s.BLK}-{(i+1)*s.BLK-1}'}),timeout=20) as r:
                n=(r.headers.get('Content-Range') or '').split('/')[-1]
                if not n.isdigit(): raise OSError('length unknown')
                s.size=int(n); d=r.read()
            if len(d)<min(s.BLK,s.size-i*s.BLK): raise OSError('incomplete')
            for k in [k for k in s.got if k][:-5]: del s.got[k]
            s.got[i]=d
        return s.got[i]
    def seekable(s): return True
    def readable(s): return True
    def tell(s): return s.p
    def seek(s,p,how=0): s.p=p if how==0 else s.p+p if how==1 else s.size+p; return s.p
    def read(s,n=-1):
        n=max(0,min(n if n>=0 else s.size,s.size-s.p)); o=[]
        while n>0: k=s.p%s.BLK; d=s.block(s.p//s.BLK)[k:k+n]; o.append(d); s.p+=len(d); n-=len(d)
        return b''.join(o)
class Part:
    """the song from one place on, decoded a few seconds ahead of the music"""
    AHEAD=20.
    def __init__(s,src,at=0.,rate=0):
        s.src=src; s.at=at; s.rate=rate; s.dur=0.; s.st=None; s.err=[]; s.known=threading.Event(); s.ch=2; s.mix=False; s.dead=False; s.p=s.a=None
        s.spawn() if FFMPEG else s.own()
        if not s.known.wait(15) or not s.rate: s.close(); raise ValueError('not readable: '+re.sub(r'https?://\S+','(address)',' / '.join(s.err[-3:]))[-160:])
        if s.rate>192000 and s.a: s.close(); raise ValueError('above 192 kHz only with ffmpeg')
        if s.rate>192000 or not s.ch:   # the effects work up to 192 kHz and with two channels
            r=s.rate
            while r>192000: r//=2
            q,s.p=s.p,None; q.kill(); s.rate=r; s.mix=not s.ch; s.ch=s.ch or 2; s.known.clear(); s.spawn(); s.known.wait(15)
        s.st=Stream(s.rate); s.st.marks=[-1<<60]; threading.Thread(target=s.run,daemon=True).start()
    def own(s):
        """without ffmpeg: FLAC, MP3 and WAV with the reader that comes along (pedalboard)"""
        from pedalboard.io import AudioFile
        try:
            w=Web(s.src); b=w.block(0); s.a=a=AudioFile(w)
            if a.num_channels>2: raise ValueError(f'{a.num_channels} channels')
            s.rate=int(a.samplerate); s.dur=a.frames/s.rate; q=(b[20]&1)*16+(b[21]>>4)+1 if b[:4]==b'fLaC' else 0; s.q=2.**(q-1) if 0<q<=24 else 0; a.seek(min(round(s.at*s.rate),a.frames))
        except Exception as e: s.rate=0; s.err=[f'{type(e).__name__} {e}']
        s.known.set()
    def pull(s,n):
        """the next n samples as (2, samples), fewer at the end"""
        if s.p:
            c=s.ch; d=s.p.stdout.read(4*c*n); x=np.frombuffer(d[:len(d)//(4*c)*4*c],'<i4').reshape(-1,c).T.astype(np.float32)/2**31   # mono stays as loud as it is (ffmpeg's -ac 2 takes 3 dB off)
            return x if c==2 else np.repeat(x,2,0)
        try: x=s.a.read(n)
        except Exception as e: s.err=[f'{type(e).__name__} {e}']; return np.zeros((2,0),np.float32)
        if s.q: x=(np.rint(x*np.float64(s.q-1))/s.q).astype(np.float32)   # the reader divides FLAC by 2^n-1: back to the exact value
        return x if len(x)==2 else np.repeat(x,2,0)
    def spawn(s):
        e=min(s.at,.4)   # MP3 and AAC need a little of what comes before: decoded, not used
        c=[FFMPEG,'-hide_banner','-nostdin','-nostats','-protocol_whitelist','http,tcp']+(['-ss',f'{s.at-e:.3f}'] if s.at>0 else [])+['-i',s.src]+(['-ss',f'{e:.3f}'] if e else [])+['-map','0:a:0','-f','s32le','-c:a','pcm_s32le']+(['-ac','2'] if s.mix else [])+(['-ar',str(s.rate)] if s.rate else [])+['pipe:1']
        s.p=subprocess.Popen(c,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=0x08000000); threading.Thread(target=s.words,args=(s.p,),daemon=True).start()
    def words(s,p):
        out=False
        for x in p.stderr:
            x=x.decode('utf-8','replace').strip(); s.err=s.err[-5:]+[x]; m=re.match(r'Duration: (\d+):(\d+):([\d.]+)',x)
            if m and not out: s.dur=int(m[1])*3600+int(m[2])*60+float(m[3])
            out=out or x.startswith('Output #0'); m=re.search(r'Audio: pcm_s32le.*? (\d+) Hz, ([^,]+)',x)
            if out and m and p is s.p: s.rate=int(m[1]); s.ch={'mono':1,'1 channels':1,'stereo':2,'2 channels':2}.get(m[2].strip(),0); s.known.set()
        if p is s.p: s.known.set()
    def run(s):
        n=max(2048,s.rate//20); st=s.st
        while not s.dead:
            x=s.pull(n)
            if x.shape[1]: st.put(x)
            if x.shape[1]<n: break
            while not s.dead and (st.have-max(st.served,0))/s.rate>s.AHEAD: time.sleep(.01)
        with st.cv: st.end=True; st.cv.notify_all()
        if s.p: s.p.kill()
    def first(s,t=10.):
        """waits until the first second is there"""
        e=time.time()+t
        while time.time()<e and not s.dead and s.st.have<s.rate and not s.st.end: time.sleep(.005)
        return s.st.have>0
    def follow(s,old):
        """the level of the song is already known from the place before"""
        if old and old.st: s.st.lv=[(q[0]-old.st.have,q[1],q[2]) for q in old.st.lv]+s.st.lv
    def close(s):
        s.dead=True
        if s.st:
            with s.st.cv: s.st.dead=True; s.st.cv.notify_all()
        if s.p: s.p.kill()
class Silence:
    """the last seconds of a song that was skipped: ends like the song, without its sound"""
    def __init__(s,at,sec,rate): s.at=at; s.rate=rate; s.dur=0.; s.st=Stream(rate); s.st.put(np.zeros((2,max(1,int(sec*rate))),np.float32)); s.st.end=True; s.st.lv=[]
    def first(s,t=0): return True
    def follow(s,old): pass
    def close(s): s.st.dead=True
class Song:
    LEAD=2.0; FIRST=3.0; HOP=2.4; N=itertools.count(1)   # seconds that HQPlayer is given ahead: while it plays, at the start (it takes 2.5 s at once), after a jump
    def __init__(s,src,tag,hq,at=0.,log=print):
        s.id=next(s.N); s.src=src; s.tag=tag; s.hq=hq; s.log=log; s.part=Part(src,max(0.,at)); s.rate=s.part.rate; s.dur=s.part.dur; cap=FULL//(8*s.rate)
        if not s.dur or s.dur+600>cap: s.part.close(); raise ValueError(f'length {s.dur:.0f} s at {s.rate} Hz')
        s.sec=int(min(s.dur+SPARE,cap)); s.size=s.sec*s.rate*8+44; s.gen=0; s.v=0; s.base=0; s.pp=(0,time.time(),0.); s.heard=s.over=s.done=False; s.next=None; s.lk=threading.Lock(); s.jump=None; s.served=0; s.t=time.time()
    def head(s): n=s.sec*s.rate*8; return b'RIFF'+struct.pack('<I',n+36)+b'WAVEfmt '+struct.pack('<IHHIIHH',16,1,2,s.rate,s.rate*8,8,32)+b'data'+struct.pack('<I',n)
    def pos(s):
        """second of the WAV that is being heard. HQPlayer does not answer while it waits for sound: then the clock counts,
        else both would wait for each other"""
        a,t,p=s.pp; return p+time.time()-t if a==2 else p
    def now(s): return min(s.dur,s.part.at+max(0.,s.pos()-s.base/s.rate))
    def watch(s,g):
        while s.gen==g and not s.done:
            try:
                a,p,u=s.hq.pos()
                if s.tag in u:
                    if a!=2 or p>0 or s.pp[0]!=2 or s.pp[2]>0: s.pp=(a,time.time(),p)   # playing, but no position yet: count from when it began
                    if a==2 and p>0: s.heard=True; s.part.st.hold=False
                elif s.heard and a: s.pp=(0,time.time(),0.)
            except (OSError,ValueError): pass
            time.sleep(.2)
    def listener(s):
        """HQPlayer opens the song: the first time where it was asked to begin, later (stopped, then played again) from the start"""
        s.gen+=1; g=s.gen
        if s.heard or s.over or s.v>s.rate*5: old,s.part=s.part,Part(s.src,0.,s.rate); old.close()
        s.heard=s.over=False; s.pp=(0,time.time(),0.); return g
    def play(s,g,rack,write):
        """everything HQPlayer gets: the song, and after every jump the new place, always from a whole second on"""
        s.v=s.base=0; part=s.part; out=lambda y:write(np.round(y*2**31).astype('<i4').T.tobytes()); threading.Thread(target=s.watch,args=(g,),daemon=True).start()
        while part and s.gen==g:
            st=part.st; part.first(); v=st.drive(0); rack.drive=0. if v is None else v; rack.begin(s.rate,st.get(0,s.rate)); skip=rack.lag(); at=0; td=time.time(); s.base=s.v; s.part=part; part=None; told=False; end=False
            def tell():
                nonlocal told
                if not told and s.jump and s.base: told=True; s.jump[1]=s.base//s.rate; s.jump[0].set()
            while s.gen==g and not s.next:
                x=None if end else st.get(at,rack.blk)
                if s.next: break
                if x is None:
                    if st.dead or end: break
                    y=np.concatenate([rack.run(np.zeros((2,rack.blk)),s.rate) for _ in range(-(-rack.lag()//rack.blk))],1)[:,:rack.lag()]; end=True   # the rest that is still inside the effects
                else:
                    if time.time()-td>.25: td=time.time(); v=st.drive(at); rack.drive=rack.drive if v is None else v
                    y=rack.run(x,s.rate); at+=x.shape[1]; st.served=at
                k=min(skip,y.shape[1]); skip-=k; y=y[:,k:]; y=y[:,:max(0,s.sec*s.rate-s.v)]; tw=time.time()
                while s.gen==g and not s.next and not st.dead:
                    a=(s.v-max(s.pos()*s.rate,s.base))/s.rate; lead=s.HOP if s.base else s.FIRST
                    if a>=lead-.1: tell()
                    if a<=max(s.LEAD,lead-.5*max(0.,s.pos()-s.base/s.rate)): break
                    if time.time()-tw>.3 and y.shape[1]>64: tw=time.time(); out(y[:,:64]); s.v+=64; y=y[:,64:]   # paused: HQPlayer cannot stop while it waits for data
                    time.sleep(.01)
                if s.gen!=g or st.dead and not s.next: break
                out(y); s.v+=y.shape[1]
                if end: break
            if end: tell()
            if s.next and s.gen==g:
                part,s.next=s.next,None; n=-s.v%s.rate
                if s.v+n+30*s.rate>s.sec*s.rate: part.close(); break   # no room left: cast.py opens the song anew
                out(np.zeros((2,n))); s.v+=n
            else: s.over=s.gen==g and end; break
        return s.over
    def seek(s,to,end=False):
        """goes on at second 'to' of the song; returns the second of the WAV where that is, None if the WAV is finished"""
        with s.lk:
            if s.over or s.done or not s.gen: return None
            t0=time.time(); g=s.gen; to=max(0.,min(float(to),s.dur)); nx=Silence(to,max(.5,s.dur-to),s.rate) if end else Part(s.src,to,s.rate)
            if not nx.first() and not end: nx.close(); return None
            nx.follow(s.part); s.jump=j=[threading.Event(),None]; old=s.part; s.next=nx
            with old.st.cv: old.st.dead=True; old.st.cv.notify_all()
            while not j[0].wait(.05) and time.time()-t0<14 and s.gen==g and not (s.over or s.done): pass
            old.close(); s.jump=None
            if j[1] is None: nx.close(); return None
            s.log(f'phone song {s.id}: on at {to:.0f} s, ready after {time.time()-t0:.2f} s'); return j[1]
    def close(s): s.done=True; s.gen+=1; s.part.close()
