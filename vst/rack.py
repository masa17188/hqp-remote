"""Analog Workshop: four stations in series (correction, tube, tape, fun). Every station holds one effect.
The effects work at 176.4/192 kHz; only what they ADD to the music is brought back, so with everything off the music is bit-exact."""
import os,sys,re,json,math,time,threading,collections,subprocess,pickle,struct
import boot,numpy as np
from catalog import CATALOG,STATIONS,label,group
H=os.path.dirname(os.path.abspath(__file__)); BLK=2048; HEAD=10**(-3/20); LOUD=-20.; BUD=512; LA=128
CAL=json.load(open(os.path.join(H,'cal.json'))); R300=json.load(open(os.path.join(H,'r300.json'))); FRS=(0,1.9,2.5,4)
db=lambda v:20*math.log10(max(float(v),1e-12)); dbp=lambda v:10*math.log10(max(float(v),1e-24))
def knob(k,p):
    """setting that adds p % in loud passages (measured on four recordings)"""
    t=CAL[k]; q=np.array([v[1]*10**(-v[2]/20) for v in t]); return float(np.interp(np.log(p),np.log(np.maximum.accumulate(q)),[v[0] for v in t]))
class Dly:
    def __init__(s,n,ch=2): s.n=n; s.z=np.zeros((ch,n))
    def __call__(s,x):
        if not s.n: return x
        w=np.concatenate([s.z,x],1); s.z=w[:,w.shape[1]-s.n:]; return w[:,:x.shape[1]]
class Fir:
    def __init__(s,h): s.h=np.asarray(h); s.z=np.zeros((2,len(h)-1)); s.F={}
    def __call__(s,x):
        y=np.concatenate([s.z,x],1); n=1<<int(np.ceil(np.log2(y.shape[1]+1))); s.z=y[:,y.shape[1]-len(s.h)+1:]
        if n not in s.F: s.F[n]=np.fft.rfft(s.h,n)
        return np.fft.irfft(np.fft.rfft(y,n)*s.F[n],n)[:,len(s.h)-1:y.shape[1]]
class PFir:
    """long filter in equal parts of BLK samples (no delay)"""
    def __init__(s,h): n=-(-len(h)//BLK); h=np.pad(h,(0,n*BLK-len(h))); s.H=np.fft.rfft(h.reshape(n,BLK),2*BLK,axis=1)[:,None,:]; s.X=np.zeros((n,2,BLK+1),complex); s.z=np.zeros((2,BLK)); s.i=0
    def __call__(s,x):
        n=x.shape[1]; x=np.pad(x,((0,0),(0,BLK-n))) if n<BLK else x; s.i=(s.i-1)%len(s.X); s.X[s.i]=np.fft.rfft(np.concatenate([s.z,x],1),axis=1); s.z=x; k=len(s.X)-s.i
        return np.fft.irfft((s.X[s.i:]*s.H[:k]).sum(0)+(s.X[:s.i]*s.H[k:]).sum(0),axis=1)[:,BLK:BLK+n]
def fir300(R,rate):
    """what a 300B amplifier's output resistance R does to the LS5/9 speaker, minimum phase, 0.25 s"""
    c=np.array(R300[f'{R:g}']); n=1<<18; g=np.fft.rfftfreq(n,1/rate); m=np.interp(np.log(np.maximum(g,1)),np.log(c[:,0]),c[:,1])/20*np.log(10); q=np.fft.irfft(m,n); w=np.zeros(n); w[0]=w[n//2]=1; w[1:n//2]=2
    h=np.fft.irfft(np.exp(np.fft.rfft(q*w)),n)[:rate//4]; k=rate//20; h[-k:]*=.5+.5*np.cos(np.pi*np.arange(k)/k); return h
def lowpass(m): n=np.arange(-32*m,32*m+1); return np.sinc(n/m)/m*np.kaiser(64*m+1,9)

class Unit:
    """one loaded effect with its settings; 'raw' values run from 0 to 1"""
    def __init__(s,spec):
        s.spec=spec; s.id=spec['id']; s.err=''; s.rev=0; s.pre=1.; s.lat=0; s.loud=None; s.pct=spec.get('pct0',4); s.lk=threading.Lock(); t=time.time()
        if 'native' in spec: s.pl=spec['native']()
        elif 'airwindows' in spec: from airwin import new; s.pl=new(str(spec['file']),spec['airwindows'],spec.get('vals',()))
        else: from pedalboard import VST3Plugin; s.pl=VST3Plugin(str(spec['file']))
        hide=re.compile(spec.get('hide','$^')); s.par=collections.OrderedDict((k,p) for k,p in s.pl.parameters.items() if not re.match(r'(?i)midi|cc_?\d|input_level|output_level|mono_behaviour|bypass$|master_bypass|bypass_bypass',k) and not hide.search(k))
        for k,v in spec.get('fixed',{}).items(): s.put(k,v)
        prog=next((s.pl.parameters[k] for k in ('program','programs') if k in s.pl.parameters),None); s.progs=[]
        s.par.pop('program',None); s.par.pop('programs',None); s.def_=s.read(); s.pre_sets=[]
        if prog is not None and spec.get('programs'):
            k='program' if 'program' in s.pl.parameters else 'programs'; vv=list(prog.valid_values)
            for x in vv:
                if not re.match(r'(?i)user\d+|program \d+|-$|init$',x): setattr(s.pl,k,x); s.settle(); s.progs.append((x,s.read()))
            setattr(s.pl,k,vv[0]); s.settle(); s.write(s.def_)
            for q,v in spec.get('fixed',{}).items(): s.put(q,v)
        for n_,v in spec.get('presets',()):
            if isinstance(v,str): d=next((d for x,d in s.progs if x.lower()==v.lower()),None)
            elif 'raw' in v: d=dict(zip(s.par,v['raw']))
            else:
                s.write(s.def_)
                for k,q in v.items(): s.put(k,q)
                s.settle(); d=s.read()
            if d is not None: s.pre_sets.append((n_,d))
        s.write(s.def_); s.settle(); s.raw=dict(s.def_); s.app=dict(s.def_)
        if 'pct' in spec: s.change(pct=s.pct)
        if s.pre_sets: s.preset(min(spec.get('start',0),len(s.pre_sets)-1))
        s.load=time.time()-t
    def settle(s): s.pl.process(np.zeros((2,2048),np.float32),192000,reset=False)
    def put(s,k,v):
        if isinstance(v,(int,float)) and not isinstance(v,bool) and 'native' in s.spec: s.pl.parameters[k].set(v)
        else: setattr(s.pl,k,v)
    def read(s): return {k:float(p.raw_value) for k,p in s.par.items()}
    def write(s,d):
        for k,v in d.items():
            if k in s.par and abs(s.par[k].raw_value-v)>1e-6: s.par[k].raw_value=float(v)
    # settings: changed here, used by the sound thread at the next silent moment of the effect
    def change(s,raw=None,pct=None):
        with s.lk:
            if raw: s.raw.update({k:min(1.,max(0.,float(v))) for k,v in raw.items() if k in s.par}); s.pct=None if s.spec.get('pct')=='set' and 'triode' in raw else s.pct
            if pct is not None and 'pct' in s.spec: s.pct=min(15.,max(.5,float(pct))); s.raw.update({'triode':knob('set',s.pct)} if s.spec['pct']=='set' else {})
            s.rev+=1
    def preset(s,i): d=dict(s.pre_sets[i][1]); p=d.pop('pct',None); s.raw.update(s.def_); s.change({**s.raw,**d} if d else None,p)
    def program(s,name):
        d=next((d for n,d in s.progs if n==name),None)
        if d: s.change({**s.def_,**d})
    def which(s):
        for i,(n,d) in enumerate(s.pre_sets):
            if 'pct' in d:
                if s.pct is not None and abs(s.pct-d['pct'])<.01: return i
            elif all(abs(s.raw[k]-v)<2e-3 for k,v in d.items() if k in s.raw): return i
        return -1
    def apply(s):
        with s.lk:
            for k,v in s.raw.items():
                if abs(s.app.get(k,-1)-v)>1e-7: s.par[k].raw_value=v; s.app[k]=v
            s.pre=10**(knob(s.spec['pct'],s.pct)/20) if s.spec.get('pct') in ('pp','tape') else 10**(s.spec.get('pre',0)/20); rev=s.rev
        s.settle(); s.lat=int(getattr(s.pl,'reported_latency_samples',0) or 0)+s.spec.get('lag',0); return rev
    def __call__(s,x,fs):
        y=s.pl.process((x*s.pre).astype(np.float32),fs,reset=False,buffer_size=8192).astype(np.float64)/(-s.pre if s.spec.get('inv') else s.pre)
        if y.shape[1]!=x.shape[1]: y=np.pad(y,((0,0),(max(0,x.shape[1]-y.shape[1]),0)))[:,-x.shape[1]:]
        return y
    def text(s,k,r=None):
        p=s.par[k]; r=s.raw[k] if r is None else r
        try: t=p.get_text_for_raw_value(r)
        except Exception: t=f'{r*100:.0f} %'
        t=str(t).strip(); m=re.fullmatch(r'(-?\d+\.\d*?)0*',t); t=m[1].rstrip('.') if m and '.' in t else t; m=re.fullmatch(r'(-?\d+\.\d+)(\s*)(\D*)',t)
        if m: v=float(m[1]); a=abs(v); t=f'{v:.{0 if a>=100 else 1 if a>=10 else 2}f}'; t=(t.rstrip('0').rstrip('.') if '.' in t else t)+m[2]+m[3]
        t=re.sub(r'(?i)\bhz$','Hz',t); return '0' if t=='-0' else t
    def info(s,full=False):
        def one(k):
            p=s.par[k]; vv=p.valid_values; n=len(vv) if vv is not None else 0; q=dict(k=k,n=label(s.id,k,p.name),r=round(s.raw[k],5),t=s.text(k)+unit_(p,s.text(k)))
            if n==0 or n>12: q['s']=[s.text(k,i/20)+unit_(p,s.text(k,i/20)) for i in range(21)]
            if n==2: q['b']=1; q['o']=[[s.text(k,0.),0],[s.text(k,1.),1]]
            elif 2<n<=12: q['o']=[[s.text(k,i/(n-1)),i/(n-1)] for i in range(n)]
            return q
        d=dict(id=s.id,pct=s.pct if 'pct' in s.spec else None,preset=s.which(),presets=[n for n,_ in s.pre_sets],knobs=[one(k) for k in s.spec.get('knobs',list(s.par)[:6]) if k in s.par])
        ns=[q['n'][0] for q in d['knobs']]
        if len(set(ns))<len(ns):
            for q in d['knobs']: q['gp']=group(s.id,q['k'])
        if full:
            g=collections.OrderedDict()
            for k in s.par: g.setdefault(group(s.id,k),[]).append(k)
            d['groups']=list(g); d['programs']=[n for n,_ in s.progs]; full=full if full in g else next(iter(g),None); d['group']=full; d['all']=[one(k) for k in g.get(full,[])]
        return d
class Far(Unit):
    """an effect that runs in a process of its own (host.py)"""
    class Pl:
        def __init__(s,u): s.u=u
        def reset(s): s.u.ask('reset')
    def __init__(s,spec):
        s.spec=spec; s.id=spec['id']; s.err=''; s.rev=1; s.loud=None; s.lk=threading.Lock(); s.io=threading.Lock(); s.since=0.; s.max=120.; t=time.time()
        s.p=subprocess.Popen([sys.executable,'-X','utf8','-s',os.path.join(H,'host.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,cwd=H,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'ABOVE_NORMAL_PRIORITY_CLASS',0))
        threading.Thread(target=s.watch,daemon=True).start(); s.pl=s.Pl(s)
        try: s.__dict__.update(s.ask('load',s.id))
        except Exception: s.close(); raise
        s.par=collections.OrderedDict((k,None) for k in s.par); s.max=6.; s.load=time.time()-t
    def ask(s,*a):
        b=pickle.dumps(a,5)
        with s.io:
            s.since=time.time()
            try:
                s.p.stdin.write(struct.pack('<I',len(b))+b); s.p.stdin.flush(); h=s.p.stdout.read(4)
                if len(h)<4: raise EOFError('process ended')
                ok,r=pickle.loads(s.p.stdout.read(struct.unpack('<I',h)[0]))
            finally: s.since=0.
        if not ok: raise RuntimeError(r)
        return r
    def watch(s):
        while s.p.poll() is None:
            time.sleep(.5); t=s.since
            if t and time.time()-t>s.max: s.p.kill()
    def close(s):
        try: s.p.stdin.close()
        except OSError: pass
    def apply(s):
        with s.lk: raw,pct,rev=dict(s.raw),s.pct,s.rev
        try: s.lat=s.ask('apply',raw,pct)
        except (OSError,EOFError,ValueError,pickle.PickleError): s.err='这款插件意外退出，已停用'
        return rev
    def __call__(s,x,fs):
        try: return s.ask('run',x,fs)
        except (OSError,EOFError,ValueError,pickle.PickleError,RuntimeError): s.err=s.err or '这款插件意外退出，已停用'; return np.full(x.shape,np.nan)
    def info(s,full=False): return s.ask('info',dict(s.raw),s.pct,full)
def unit_(p,t):
    u=(p.label or '').strip(); u=next((v for k,v in (('threshold','dB'),('freq','Hz'),('gain scale','%'),('gain','dB'),('attack','ms'),('release','ms'),('lookahead','ms'),('knee','dB'),('rms length','ms'),('rms mix','%'),('smooth','%')) if re.sub('side |target |output |dynamic ','',u.lower()).startswith(k)),'' if u.lower() in ('q','side q') else u); return '' if not u or u in t or not re.search(r'\d',t) or t[-1].isalpha() else ' '+u

OCT=[63*2**i for i in range(9)]
class Loud:
    """loudness before and after an effect (ear-weighted), and the band it changes most at this moment"""
    W={}
    def __init__(s): s.x=s.y=0.; s.n=0
    @classmethod
    def w(c,n,fs):
        if (n,fs) not in c.W:
            f=np.fft.rfftfreq(n,1/fs); k=(f*f/(f*f+38**2))**2*(1+2.51*(f/1500)**2)/(1+(f/1500)**2)*(f<20000); c.W[n,fs]=(np.hanning(n),k,[(f>=o/2**.5)&(f<o*2**.5) for o in OCT])
        return c.W[n,fs]
    def add(s,x,y,fs):
        h,k,b=s.w(x.shape[1],fs); X=(abs(np.fft.rfft(x*h))**2).sum(0); Y=(abs(np.fft.rfft(y*h))**2).sum(0); ex=float((X*k).sum()); ey=float((Y*k).sum())
        if ex>0 and np.isfinite(ey): a=max(1/(s.n+1),x.shape[1]/fs/40); s.x+=a*(ex-s.x); s.y+=a*(ey-s.y); s.n+=1
        bx=np.array([X[i].sum() for i in b]); by=np.array([Y[i].sum() for i in b]); ok=bx>bx.sum()*1e-4+1e-12; r=np.where(ok,10*np.log10((by+1e-15)/(bx+1e-15)),0.); i=int(np.argmin(r)); j=int(np.argmax(r)); return (round(float(r[i]),1),OCT[i],round(float(r[j]),1),OCT[j])
    def gain(s): return min(16.,max(1/16,math.sqrt(s.x/s.y))) if s.x>0 and s.y>0 else 1.
class Station:
    def __init__(s,name): s.name=name; s.reset()
    def reset(s): s.u=None; s.rev=-1; s.w=0.; s.g=1.; s.dry=Dly(BUD); s.wet=Dly(BUD); s.dc=np.zeros((2,1)); s.hist=collections.deque(); s.hn=0; s.bad=0; s.mt=None; s.age=0.; s.since=9.; s.hold=0.
    def swap(s,u,fs):
        s.u=u; s.rev=u.apply(); s.wet=Dly(max(0,BUD-u.lat)); s.dc[:]=0; s.age=0.; new=u.loud is None or u.loud[0]!=s.rev; L=Loud() if new else u.loud[1]; u.loud=(s.rev,L); last=None; ys=[]
        for b in list(s.hist):
            y=u(b,fs); last=(b,y); s.age+=b.shape[1]/fs; ys.append(y)
            if b.shape[1]>1024 and s.age>.25: L.add(b,y,fs)
        if u.spec.get('autolag') and s.hn>fs*.6:
            # this effect changes its delay with its settings: find it, so that switching stays clean
            X=np.concatenate([a.mean(0) for a in s.hist]); Y=np.concatenate([q.mean(0) for q in ys]); n=len(X); f=np.fft.rfftfreq(2*n,1/fs); a=np.fft.rfft(X,2*n)*(f>300); b_=np.fft.rfft(Y,2*n)*(f>300); c=np.fft.irfft(np.conj(a)*b_)[:BUD]; j=int(np.argmax(c))
            if c[j]>.5*math.sqrt(float((abs(a)**2).sum()*(abs(b_)**2).sum()))/n: s.wet=Dly(max(0,BUD-j))
        s.g=L.gain()
        if last: m=(last[1]*s.g).mean(1,keepdims=True)-last[0].mean(1,keepdims=True); s.dc=m if abs(m).max()<.2 else s.dc; s.wet(last[1])
    def run(s,x,fs,want,show,match):
        """want: effect or None; show False = keep computing but let the music pass untouched (blind test)"""
        n=x.shape[1]; xd=s.dry(x); out=xd
        if want is not None and (want.err or want is s.u and want.rev==s.rev): tgt=want if not want.err else None
        else: tgt=want if want is None or s.since>=s.hold or want is not s.u else s.u   # many quick changes: take them together
        wait=tgt is not None and tgt is s.u and tgt.rev!=s.rev and s.since<s.hold; s.since+=n/fs
        same=wait or tgt is not None and tgt is s.u and tgt.rev==s.rev
        if s.w==0 and not same:
            s.u=None
            if tgt is not None: t0=time.perf_counter(); s.swap(tgt,fs); s.since=0.; s.hold=max(.4,6*(time.perf_counter()-t0)); same=True
        s.hist.append(x); s.hn+=n
        while s.hn-s.hist[0].shape[1]>1.2*fs: s.hn-=s.hist.popleft().shape[1]
        s.mt=None
        if s.u is None: return out
        y=s.u(x,fs)
        if not np.isfinite(y).all() or np.sqrt((y*y).mean())>30*np.sqrt((x*x).mean())+.5:
            s.bad+=1; s.wet(np.zeros_like(x)); s.w=0.
            if s.bad>12: s.u.err='这款效果输出异常，已自动停用'
            return out
        L=s.u.loud[1]; ch=L.add(x,y,fs) if n>1024 and (s.age>.25 or L.n) else None; g1=L.gain() if match else 1.; s.age+=n/fs; lim=10**(max(.15,.5*abs(db(g1/s.g)))*n/fs/20); g1=min(s.g*lim,max(s.g/lim,g1)) if s.w>0 else g1
        r=np.arange(1,n+1)/n; e=s.wet(y)*(s.g+(g1-s.g)*r)-xd; s.g=g1; m=e.mean(1,keepdims=True); k=1-np.exp(-n/fs/.3); d1=s.dc+k*(m-s.dc); e=e-(s.dc+(d1-s.dc)*r); s.dc=d1
        goal=1. if same and show else 0.; step=n/fs/.07; w1=s.w+min(step,max(-step,goal-s.w)); q=s.w+(w1-s.w)*r if w1!=s.w else w1; s.w=w1
        if s.w==0 and np.isscalar(q): out=xd
        else: out=xd+e*q
        s.mt=dict(c=ch,vu=[round(db(np.sqrt((out[i]**2).mean()))-LOUD,1) for i in (0,1)],g=round(db(s.g),1)); return out
class Rack:
    def __init__(s,log=print):
        s.log=log; s.units={}; s.why={}; s.lk=threading.RLock(); s.st={k:Station(k) for k in STATIONS}; s.on=True; s.match=True; s.fr=0; s.sel={k:dict(id=None,on=False) for k in STATIONS}; s.test=None; s.show=True
        s.cpu=0.; s.lim=0; s.g=0.; s.drive=0.; s.meters=collections.deque(maxlen=1200); s.todo=collections.deque(); s.busy=''; s.far=set(); s.first=lambda i,u:None; s.reset(44100)
    def reset(s,rate):
        s.rate=rate; s.m=4 if rate<=48000 else 2 if rate<=96000 else 1; s.blk=BLK*4//s.m; s.up=Fir(lowpass(4)*s.m); s.dn=Fir(lowpass(4)); N=len(STATIONS)*BUD   # effects hear up to 24 kHz; anything above passes untouched
        s.d=Dly((256+N)//s.m); s.ud=Dly(N); s.gd=Dly(N,1); s.eo=s.ec=0; s.ef=1.; s.po=s.pc=None; s.eh=np.zeros((2,max(BLK*8,rate//4//BLK*BLK+BLK))); s.lz=np.zeros((2,2*LA)); s.meters.clear(); s.at=0
        for t in s.st.values(): t.reset()
        for u in s.units.values():
            if hasattr(u.pl,'reset'):
                try: u.pl.reset()
                except Exception: pass
    def lag(s): return s.d.n+LA
    def begin(s,rate,preview=None):
        """a new stream: learn the loudness from its first second, then start clean with the effects already in place"""
        s.g=s.drive; s.reset(rate)
        if preview is not None and preview.shape[1]>rate//4:
            for i in range(0,preview.shape[1]-s.blk+1,s.blk): s.run(preview[:,i:i+s.blk],rate)
            keep={k:(t.u,t.rev,t.g,t.w,t.dc.copy()) for k,t in s.st.items()}; wet={k:t.wet.n for k,t in s.st.items()}; s.reset(rate)
            for k,(u,rev,g,w,dc) in keep.items():
                t=s.st[k]
                if u is not None: t.u,t.rev,t.g,t.w,t.dc=u,rev,u.loud[1].gain() if s.match else 1.,w,dc*0; t.wet=Dly(wet[k]); t.age=1.
        s.lim=0
    def want(s,k):
        q=s.sel[k]; u=s.units.get(q['id']) if q['on'] and s.on else None; return u,(s.show if s.test and (s.test=='all' or s.test==k) else True)
    def run(s,x,rate):
        t0=time.perf_counter(); n=x.shape[1]; x=x.astype(np.float64); r=np.arange(1,n+1)/n
        with s.lk: W={k:s.want(k) for k in STATIONS}; wf=s.fr if s.on and (s.show or s.test not in ('all','fr')) else 0
        g0=s.g; s.g=s.g+min(1.5*n/rate,max(-6*n/rate,s.drive-s.g)); d=s.d(x)
        if s.m>1: u=np.zeros((2,n*s.m)); u[:,::s.m]=x; u=s.up(u)
        else: u=s.up(x)
        N=n*s.m; G=10**((g0+(s.g-g0)*np.arange(1,N+1)[None]/N)/20); v=u*G; vd=s.ud(v); Gd=s.gd(G); y=v; fs=rate*s.m; mt={}
        for k in STATIONS:
            t=s.st[k]; y=t.run(y,fs,W[k][0],W[k][1],s.match)
            if t.mt: mt[k]=t.mt
        Gd=np.where(Gd==0,1.,Gd); e=s.dn((y-vd)/Gd)[:,::s.m]; out=d+e if e.any() else d
        if s.ef>=1 and wf!=s.ec:
            s.eo,s.po=s.ec,s.pc; s.ec=wf; s.pc=None; s.ef=0.
            if wf:
                s.pc=PFir(fir300(wf,rate))
                for i in range(0,s.eh.shape[1],BLK): s.pc(s.eh[:,i:i+BLK])
        s.eh=np.concatenate([s.eh,out],1)[:,-s.eh.shape[1]:]
        if s.ec or s.ef<1:
            q1=min(1.,s.ef+n/rate/.12); w=s.ef+(q1-s.ef)*r; pf=lambda p:np.concatenate([p(out[:,i:i+BLK]) for i in range(0,n,BLK)],1); c=pf(s.pc) if s.pc else out; out=c if s.ef>=1 else c*w+(pf(s.po) if s.po else out)*(1-w); s.ef=q1
        out=s.guard(out*HEAD); s.at+=n; pk=float(np.abs(x).max())
        s.meters.append((s.at,mt,round(db(np.sqrt((x**2).mean())),1),round(db(pk),1))); s.cpu=.98*s.cpu+.02*(time.perf_counter()-t0)/(n/rate); return out
    def guard(s,x):
        """look-ahead limiter: does nothing (bit-exact) unless a peak would clip"""
        v=np.concatenate([s.lz,x],1); s.lz=v[:,v.shape[1]-2*LA:]; n=x.shape[1]; o=v[:,LA:LA+n]; p=np.abs(v).max(0)
        if p.max()<=.99: return o
        need=np.where(p>.99,.985/np.maximum(p,1e-9),1.); a=np.lib.stride_tricks.sliding_window_view(need,LA+1).min(1); h=np.hanning(LA+3)[1:-1]; g=np.convolve(a,h/h.sum(),'valid'); s.lim+=int((need[LA:LA+n]<1).sum()); return np.clip(o*g[:n],-1,1-2**-31)
    # --- loading happens on the main thread only
    def need(s,i,first=False):
        with s.lk:
            if i in s.units or i in s.why or i in s.todo or i in s.far or i not in CATALOG: return
            (s.todo.appendleft if first else s.todo.append)(i)
    def load_one(s):
        with s.lk:
            if not s.todo: return False
            i=s.todo.popleft(); own=CATALOG[i].get('own')
            if own: s.far.add(i)
            else: s.busy=i
        if own: threading.Thread(target=s.load_now,args=(i,Far),daemon=True).start()
        else: s.load_now(i,Unit); s.busy=''
        return True
    def load_now(s,i,kind):
        spec=CATALOG[i]
        try:
            if spec.get('file') and not os.path.exists(spec['file']): raise FileNotFoundError('没有安装')
            u=kind(spec); s.first(i,u)
            with s.lk: s.units[i]=u
            s.log(f'{i}: ready in {u.load:.1f} s, {len(u.par)} settings, {len(u.progs)} built-in presets')
        except Exception as e: s.why[i]=str(e)[:200]; s.log(f'{i}: {type(e).__name__} {e}'[:260])
        s.far.discard(i)
