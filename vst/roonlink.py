"""Roon zone "VST" (Squeezebox protocol) -> effects -> local audio stream -> HQPlayer."""
import socket,struct,threading,time,json,collections,re,os,math
import boot,numpy as np
from flacsrc import Flac
RATES=[11025,22050,32000,44100,48000,8000,12000,16000,24000,96000,88200,176400,192000,352800,384000,0,705600,768000]
BLK=2048; LOUD=-20.; PORT=int(os.environ.get('HQPR_HQP_PORT') or 4321); db=lambda v:20*np.log10(max(float(v),1e-12))
class Stream:
    """One endless WAV with one sample rate; tracks of the same rate are appended without a gap."""
    N=0
    def __init__(s,rate): Stream.N+=1; s.id=Stream.N; s.rate=rate; s.blk=collections.deque(); s.first=0; s.have=0; s.served=0; s.end=False; s.dead=False; s.cv=threading.Condition(); s.gen=0; s.started=0; s.hold=True; s.base=0; s.gets=0; s.marks=[0]; s.lv=[]; s.acc=[0,0.,0.]
    def put(s,x):
        a=s.acc; n=x.shape[1]; a[0]+=n; q=x.astype(np.float64); F=abs(np.fft.rfft(q))**2 if s.rate>48000 else None; a[1]+=float((q*q).sum()/2) if F is None else float(F[:,1:int(20000*n/s.rate)+1].sum()/n); a[2]=max(a[2],float(np.abs(x).max())); full=a[0]>=.4*s.rate
        with s.cv:
            s.blk.append(x); s.have+=x.shape[1]
            if full: s.lv.append((s.have,a[1]/a[0],a[2])); s.acc=[0,0.,0.]
            s.cv.notify_all()
    def drive(s,at):
        """dB that bring the loud passages (95 %) of this track to LOUD without overdriving its peaks"""
        with s.cv: m=max([k for k in s.marks if k<=at],default=0); nx=min([k for k in s.marks if k>at],default=1<<62); L=[v for v in s.lv if max(m,at-90*s.rate)<v[0]-.4*s.rate*.5<nx]
        if not L: return None
        return float(np.clip(min(LOUD-10*math.log10(np.percentile([v[1] for v in L],95)+1e-12),-.3-db(max(v[2] for v in L))),-20,18))
    def get(s,at,n):
        """n frames from position at (fewer at the end), None = finished"""
        with s.cv:
            while s.have-at<n and not s.end and not s.dead: s.cv.wait(.2)
            if s.dead or at>=s.have: return None
            n=min(n,s.have-at); out=[]; p=s.first
            while s.blk and not s.hold and p+s.blk[0].shape[1]<at-20*s.rate: p+=s.blk.popleft().shape[1]; s.first=p
            for b in s.blk:
                e=p+b.shape[1]
                if e>at and p<at+n: out.append(b[:,max(0,at-p):at+n-p])
                p=e
                if p>=at+n: break
            return np.concatenate(out,1)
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
class HQ:
    def __init__(s): s.lock=threading.Lock()
    def q(s,cmd):
        with s.lock,dial(PORT,6) as c:
            c.sendall(('<?xml version="1.0" encoding="UTF-8"?>'+cmd+'\n').encode()); b=b''
            while not b.endswith(b'\n'):
                d=c.recv(65536)
                if not d: break
                b+=d
        return b.decode('utf-8','replace')
    def start(s,url): 
        if s.pos()[0]: s.q('<Stop/>')
        s.q(f'<PlaylistAdd uri="{url}" queued="0" clear="1"/>'); return s.q('<Play/>')
    def pause(s): s.q('<Pause/>')
    def resume(s): s.q('<Play/>')
    def stop(s): s.q('<Stop/>')
    def pos(s):
        t=s.q('<Status subscribe="0"/>'); g=lambda k:(re.search(rf'\b{k}="([^"]*)"',t) or [0,'0'])[1]; return int(g('state') or 0),float(g('position') or 0),(re.search(r'\buri="([^"]*)"',t) or [0,''])[1]
class Track:
    def __init__(s,n,fmt): s.n=n; s.fmt=fmt; s.rate=0; s.bits=0; s.ch=2; s.st=None; s.at=0; s.frames=0; s.bytes=0; s.done=False; s.closed=False; s.bad=''; s.said=False; s.played=0
class Chain:
    BUF=5.0; LEAD=2.0; FILL=11.5   # HQPlayer starts only after it has buffered about 10 s; afterwards the lead shrinks to LEAD
    def lead(s,rate): return max(s.LEAD,s.FILL-.7*(s.pos()-(s.cur.base if s.cur else 0))/rate)
    def __init__(s,host,port=3483,hq=None,http=8771,log=print,go=None):
        s.go=go; s.host,s.port,s.log=host,port,log; s.hq=hq or HQ(); s.httpport=http; s.lk=threading.RLock(); s.q=collections.deque(); s.state='stopped'; s.cnt=0; s.cur=None; s.wait=False; s.stop=False; s.online=False; s.jobs=collections.deque(); s.jev=threading.Event(); s.pp=(0,time.time(),0.); s.name='VST'; s.sock=None; s.trouble=''; s.addr=host; s.nodac=s.taken=s.other=s.drop=False; s.good=0.; s.page=0.; s.since=0.; s.used=False
        threading.Thread(target=s.player,daemon=True).start(); threading.Thread(target=s.run,daemon=True).start()
    # --- messages to Roon
    def send(s,op,b):
        with s.lk: s.sock.sendall(op+struct.pack('>I',len(b))+b)
    def helo(s): s.send(b'HELO',bytes([12,0])+boot.mac()+bytes(16)+struct.pack('>HII',0,0,0)+b'en'+b'Model=squeezelite,AccuratePlayPoints=1,HasDigitalOut=1,HasPolarityInversion=1,Balance=1,Firmware=v2.0.0-1613,ModelName=HQP Remote,MaxSampleRate=192000,flc,pcm')
    def stat(s,ev,ts=bytes(4)):
        t=s.q[0] if s.q else None; ms=int(max(0,t.played)/t.rate*1000) if t and t.rate else 0; by=sum(x.bytes for x in s.q); buf=int(sum(max(0,x.frames-max(0,x.played)) for x in s.q))*8
        s.send(b'STAT',ev.encode()+bytes(3)+struct.pack('>IIIIHIIIIHI',2097152,65536 if t and not t.done else 0,by>>32,by&0xffffffff,0xffff,int(time.time()*1000)&0xffffffff,16777216,min(buf,16777216),ms//1000,0,ms)+ts+bytes(2))
    # --- HQPlayer is driven from its own thread so that Roon is always answered at once
    def job(s,*a): s.jobs.append(a); s.jev.set()
    # --- HQPlayer: it may also be used by others (Roon's own HQPlayer zone, the user). Only our own stream is ever paused or stopped.
    def look(s): r=s.hq.pos(); u=r[2] if len(r)>2 else ''; return r[0],r[1],bool(u) and f'127.0.0.1:{s.httpport}/s/' not in u
    def again(s,st):
        """our stream is no longer in HQPlayer (it was restarted, say): hand it over again from where the music was"""
        st.base=int(min(max(st.first,s.good),st.have)); st.hold=True; st.end=False if not s.q[0].done or len(s.q)>1 else st.end; st.started=0; s.pp=(0,time.time(),0.); s.jobs.append(('start',st)); s.log(f'going on at {st.base/st.rate:.1f} s')
    def give_up(s,why): s.log(why); s.drop=True
    def player(s):
        last=0; idle=gone=fore=0; lost=0.; t_idle=0
        while not s.stop:
            s.jev.wait(.25); s.jev.clear()
            try:
                while s.jobs:
                    j=s.jobs.popleft(); st=j[1]
                    if j[0]=='start':
                        if st.dead: continue
                        if time.time()-s.since<5 and s.look()[2] and s.hq.pos()[0]: st.dead=True; s.give_up('Roon wants to go on after a reconnection, but HQPlayer plays something else: not started'); continue
                        t=time.time(); s.hq.start(f'http://127.0.0.1:{s.httpport}/s/{st.id}.wav'); st.started=time.time(); s.taken=s.other=False; idle=gone=fore=0; s.log(f'HQPlayer: play stream {st.id} at {st.rate} Hz ({time.time()-t:.1f} s)')
                    elif j[0]=='stop' and st.started:
                        if not any(k[0]=='start' for k in s.jobs) and not s.look()[2]: s.hq.stop()
                    elif j[0]=='pause' and st.started and not st.dead:
                        if not s.look()[2]: s.hq.pause()
                    elif j[0]=='resume' and not st.dead:
                        a,p,f=s.look()
                        if a==1 and not f: s.hq.resume()
                        elif a!=2 or f: s.again(st)
                st=s.cur
                if st and st.started and not st.dead:
                    a,p,f=s.look(); fore=fore+1 if f else 0
                    if f:
                        if fore>1 and s.state=='running' and time.time()-st.started>2: st.dead=True; s.taken=s.other=True; s.give_up('HQPlayer plays something else now: leaving it alone')
                        continue
                    s.pp=(a,time.time(),p); idle=idle+1 if a==0 and p==0 and st.hold and s.state=='running' else 0
                    if a==2 and p>0: st.hold=False; s.good=st.base+p*st.rate; s.nodac=False
                    gone=gone+1 if a==0 and p==0 and not st.hold and s.good<st.have-3*st.rate and s.state=='running' else 0
                    if idle>=4 and time.time()-st.started>6:   # HQPlayer gave up, nearly always because its DAC is off: try again until it plays
                        if not s.nodac: s.log('HQPlayer does not play (DAC switched off?), trying again every few seconds')
                        s.nodac=True; idle=0; s.jobs.append(('start',st))
                    elif gone>=3:
                        gone=0
                        if time.time()-st.started<9 or time.time()-lost<90: lost=0.; s.again(st)
                        else: s.give_up('HQPlayer was stopped from outside')
                elif not st:
                    s.nodac=False
                    if time.time()-s.page<6 and time.time()-t_idle>3: t_idle=time.time(); a,p,u=s.hq.pos(); s.other=a==2 and bool(u) and f'127.0.0.1:{s.httpport}/s/' not in u and ('phone' if re.search(r':\d+/m/\d+\.',u) else True)
            except Exception as e:
                lost=time.time()
                if time.time()-last>5: last=time.time(); s.log(f'HQPlayer: {type(e).__name__} {e}')
    def pos(s):
        """frames of the current stream that have been played"""
        a,t,p=s.pp; return s.cur.base+(p+(min(time.time()-t,.6) if a==2 and p>0 else 0))*s.cur.rate if s.cur else 0
    # --- receiving
    def add(s,t,x):
        with s.lk:
            if t.closed: return
            if t.st is None:
                prev=s.q[list(s.q).index(t)-1] if t in s.q and list(s.q).index(t) else None; ps=prev.st if prev else None
                t.st=ps if ps and ps.rate==t.rate and not ps.end and not ps.dead else Stream(t.rate); t.at=t.st.have
                if ps and ps is not t.st: ps.end=True
                if ps is t.st: t.st.marks.append(t.at); s.log(f'track {t.n} follows track {prev.n} without a gap')
        t.st.put(x); t.frames+=x.shape[1]
        while not t.closed and (t.st.have-max(t.st.served,0))/t.rate>s.BUF: time.sleep(.01)
    def fetch(s,t,ip,port,hdr,p):
        try:
            c=socket.create_connection((ip,port),8); c.settimeout(20); c.sendall(hdr); b=b''
            while b'\r\n\r\n' not in b:
                d=c.recv(4096)
                if not d: raise OSError('closed before the header')
                b+=d
            h,b=b.split(b'\r\n\r\n',1); s.send(b'RESP',h+b'\r\n\r\n')
            if t.fmt=='flac':
                while len(b)<42:
                    d=c.recv(4096)
                    if not d: raise OSError('no data')
                    b+=d
                dec=Flac(b); t.ch,t.bits,t.rate=dec.ch,dec.bits,dec.rate
                if t.ch>2: raise OSError(f'{t.ch} channels')
                def feed():
                    try:
                        while not t.closed:
                            d=c.recv(65536)
                            if not d: break
                            t.bytes+=len(d); dec.put(d)
                            while dec.ahead()>max(1<<20,2*dec.need) and not t.closed: time.sleep(.01)
                    except OSError as e: t.bad=t.bad or (str(e) if not t.closed else '')
                    dec.close()
                t.bytes+=len(b); threading.Thread(target=feed,daemon=True).start(); size=max(BLK,t.rate//20)
                while not t.closed:
                    x=dec.read(size)
                    if x is None: break
                    x=x.T; s.add(t,np.repeat(x,2,0) if t.ch==1 else x)
                dec.close()
            else:
                be='>' if chr(p[6])=='0' else '<'; w=t.bits//8; fr=w*2
                def conv(d):
                    if w==3: a=np.frombuffer(d,np.uint8).reshape(-1,3).astype(np.int32); a=a if be=='<' else a[:,::-1]; return ((a[:,0]<<8|a[:,1]<<16|a[:,2]<<24).astype(np.float32))/2**31
                    return np.frombuffer(d,f'{be}i{w}').astype(np.float32)/2**(8*w-1)
                hold=[b]
                def src(n):
                    if hold[0]: d=hold[0][:n]; hold[0]=hold[0][n:]
                    else: d=c.recv(n)
                    t.bytes+=len(d); return d
                rest=b''; size=fr*max(BLK,t.rate//20)
                while not t.closed:
                    d=src(size)
                    if not d: break
                    rest+=d; n=len(rest)//fr*fr
                    if n: x=conv(rest[:n]).reshape(-1,2).T; rest=rest[n:]; s.add(t,x)
            c.close()
            if not t.closed: t.done=True; s.stat('STMd')
        except Exception as e:
            if not t.closed: t.bad=f'{type(e).__name__}: {e}'; t.done=True; s.log(f'track {t.n}: {t.bad}'); s.stat('STMn')
    # --- commands from Roon
    def flush(s):
        for t in s.q:
            t.closed=True
            if t.st: t.st.dead=True
            s.report(t,'stopped')
        if s.cur: s.cur.dead=True; s.job('stop',s.cur)
        s.q.clear(); s.cur=None; s.state='stopped'; s.pp=(0,time.time(),0.)
    def report(s,t,how):
        r=dict(track=t.n,how=how,fmt=t.fmt,rate=t.rate,bits=t.bits,seconds=round(t.frames/t.rate,2) if t.rate else 0,problem=t.bad); s.log('RESULT '+json.dumps(r))
    def strm(s,p):
        c=chr(p[0])
        if c=='t': return s.stat('STMt',p[14:18])
        s.log(f'Roon: {c}'); iv=struct.unpack('>I',p[14:18])[0]
        if c=='q': s.flush(); s.stat('STMf')
        elif c=='f':
            for t in list(s.q)[1:]: t.closed=True; s.q.remove(t)
            s.stat('STMf')
        elif c=='p' and iv==0:
            if s.state=='running': s.state='paused'; s.job('pause',s.cur) if s.cur else None
            s.stat('STMp')
        elif c=='u':
            if s.state=='paused': s.job('resume',s.cur) if s.cur else None
            s.state='running'; s.stat('STMr')
        elif c=='s':
            a=int(chr(p[1])); s.wait=a>=2; s.cnt+=1; s.used=True; f=chr(p[2]); t=Track(s.cnt,{'f':'flac','p':'pcm'}.get(f,f)); t.auto=a&1; t.sentl=False
            if f=='p': t.bits={'0':8,'1':16,'2':24,'3':32}.get(chr(p[3]),0); i=p[4]-48; t.rate=RATES[i] if 0<=i<len(RATES) else 0
            port,=struct.unpack('>H',p[18:20]); ip=s.addr if p[20:24]==bytes(4) else socket.inet_ntoa(p[20:24]); s.q.append(t); s.stat('STMf'); s.stat('STMc'); threading.Thread(target=s.fetch,args=(t,ip,port,p[24:],p),daemon=True).start()
    def tick(s):
        with s.lk:
            if not s.q: return
            t=s.q[0]
            if not t.sentl and t.st and t.frames>1.0*t.rate or t.done and not t.sentl:
                t.sentl=True
                if t.auto and s.state=='stopped': s.state='running'
                elif not t.auto and s.state=='stopped': s.stat('STMl')
            if s.state=='stopped': return
            if t.st and s.cur is not t.st and s.state=='running': s.cur=t.st; s.good=0.; s.pp=(0,time.time(),0.); s.job('start',t.st)
            if not t.st or s.cur is not t.st:
                if t.done and not t.st: s.q.popleft()
                return
            if len(s.q)==1 and t.done and s.cur.have-s.cur.served<s.cur.rate*.05: s.cur.end=True
            ps=s.pos(); t.played=min(ps-t.at,t.frames)
            if t.played>0 and not t.said: t.said=True; s.log(f'PLAYING track {t.n}: {t.fmt} {t.bits} bit {t.rate} Hz'); s.stat('STMs')
            over=t.done and (t.played>=t.frames-t.rate*.02 or (s.cur.end and s.pp[0]==0 and t.said and not t.st.hold and time.time()-s.pp[1]<1))
            if over:
                s.report(t,'played to the end'); s.q.popleft()
                if s.q: s.log('waiting for the next track') if not s.q[0].st else None
                else: s.state='stopped'; s.cur=None; s.stat('STMu')
            if time.time()-getattr(s,'st1',0)>1: s.st1=time.time(); s.stat('STMt')
    def find(s):
        """'auto' or 'auto,IP': ask the network for the Roon server, else use the address the remote knows"""
        if not s.host.startswith('auto'): return s.host
        q=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); q.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1); q.settimeout(1.5); k=[a for a in s.host.split(',')[1:] if a]
        try:
            for a in k+['255.255.255.255']:
                try: q.sendto(b'eIPAD\0NAME\0JSON\0VERS\0UUID\0',(a,s.port)); d,f=q.recvfrom(2048)
                except OSError: continue
                if d[:1]==b'E': return f[0]
        finally: q.close()
        if k: return k[0]
        raise OSError('Roon server not found')
    def run(s):
        told=''
        if s.go: s.go.wait()
        while not s.stop:
            try:
                s.addr=s.find(); s.sock=socket.create_connection((s.addr,s.port),5); s.sock.settimeout(.05); s.helo(); s.online=True; s.since=time.time(); s.drop=False; s.trouble=told=''; s.log('connected to Roon'); s.talk()
            except OSError as e:
                s.trouble=str(e)
                if told!=str(e): told=str(e); s.log(f'Roon: {e}')
            s.online=False
            with s.lk: s.flush()
            try: s.sock and s.sock.close()
            except OSError: pass
            for _ in range(30):
                if s.stop: break
                time.sleep(.1)
    def talk(s):
        b=b''; heard=time.time()
        while not s.stop:
            try:
                d=s.sock.recv(65536)
                if not d: s.log('Roon closed the connection'); return
                b+=d; heard=time.time()
            except socket.timeout: pass
            while len(b)>=2 and len(b)>=2+(n:=b[0]<<8|b[1]):
                op,p=b[2:6].decode('latin1'),b[6:2+n]; b=b[2+n:]
                if op=='strm':
                    with s.lk: s.strm(p)
                elif op=='setd' and p[:1]==b'\0':
                    if len(p)>1: s.name=p[1:].split(b'\0')[0].decode('utf-8','replace')
                    s.send(b'SETD',b'\0'+s.name.encode()+b'\0')
            s.tick()
            if s.drop: return   # Roon then shows the zone as stopped; it comes back a few seconds later
            if time.time()-heard>40: s.log('no message for 40 s'); return
    def close(s):
        with s.lk: s.flush()
        t=time.time()
        while s.jobs and time.time()-t<5: time.sleep(.05)
        time.sleep(.3); s.stop=True
    def feed(s,st,g,rack,write):
        """plays stream st through the effects into write(); keeps only a short lead over the loudspeaker"""
        at=b0=st.base; td=0; v=None
        while at==b0 and v is None and st.gen==g and not st.dead and not (st.end and st.have-at<st.rate//2):
            first=st.get(at,st.rate)   # the first second sets the level before anything is heard
            if first is None: return at
            v=st.drive(at); time.sleep(0 if v is not None else .02)
        rack.drive=0. if v is None else v; rack.begin(st.rate,st.get(at,st.rate)); skip=rack.lag(); out=lambda y:write(np.round(y*2**31).astype('<i4').T.tobytes())
        while st.gen==g:
            n=rack.blk; nx=min([m for m in st.marks if m>at],default=1<<62); x=st.get(at,min(n,nx-at) if nx-at>=256 else n)
            if x is None:
                if not st.dead: out(np.concatenate([rack.run(np.zeros((2,rack.blk)),st.rate) for _ in range(-(-rack.lag()//rack.blk))],1)[:,:rack.lag()])
                break
            if time.time()-td>.25 or at in st.marks:
                td=time.time(); v=st.drive(at); rack.drive=rack.drive if v is None else v
                if at in st.marks: rack.g=rack.drive
            y=rack.run(x,st.rate); at+=x.shape[1]; k=min(skip,y.shape[1]); skip-=k; out(y[:,k:]); st.served=at; tw=time.time()
            while st.gen==g and not st.dead and (at-s.pos())/st.rate>s.lead(st.rate) and not (s.state=='paused' and time.time()-tw>4): time.sleep(.01)
        return at
    def delay(s): c=s.cur; return max(0.,(c.served-s.pos())/c.rate) if c and c.started and c.served else 0.
