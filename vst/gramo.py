"""Old gramophone: soft limiting, narrow band, slight pitch wobble. Rebuilt in numpy after "Gramophony" by Martin Heterjag (MIT licence)."""
import boot,numpy as np
class P:
    valid_values=None; label=''
    def __init__(s,name,lo,hi,v,fmt): s.name=name; s.lo,s.hi=lo,hi; s.fmt=fmt; s.raw_value=(v-lo)/(hi-lo)
    @property
    def v(s): return s.lo+(s.hi-s.lo)*s.raw_value
    def set(s,v): s.raw_value=(v-s.lo)/(s.hi-s.lo)
    def get_text_for_raw_value(s,r): return s.fmt(s.lo+(s.hi-s.lo)*r)
class Gramo:
    reported_latency_samples=0
    def __init__(s):
        pc=lambda v:f'{v*100:.0f} %'
        s.parameters=dict(compress=P('Compress',.04,.45,.2,lambda v:f'{(.45-v)/.41*100:.0f} %'),tone=P('Tone',320.1,4700,2000,lambda v:f'{v:.0f} Hz'),vibrato=P('Vibrato',0,.33,.01,lambda v:f'{v/.33*100:.0f} %'),rate=P('Rate',.5,4,2,lambda v:f'{v:.1f} Hz'),mix=P('Original',0,1,.0,pc)); s.fs=0; s.key=None; s.reset()
    def reset(s): s.z=None; s.t=0; s.old=None
    def fir(s,f,q,fs):
        w=2*np.pi*f/fs; al=np.sin(w)/2/q; n=int(fs*max(.012,3.2*q/f)); a1,a2=-2*np.cos(w)/(1+al),(1-al)/(1+al); k=np.arange(n); r=np.sqrt(a2); th=np.arccos(-a1/2/r); h=r**k*np.sin((k+1)*th)/np.sin(th); return np.convolve(h,[al/(1+al),0,-al/(1+al)])[:n]
    def process(s,x,fs,reset=False,buffer_size=0):
        if reset or fs!=s.fs: s.fs=fs; s.key=None; s.reset()
        x=np.asarray(x,float); p={k:v.v for k,v in s.parameters.items()}; t=p['compress']; n=x.shape[1]
        y=np.where(np.abs(x)>=t,x/4+np.sign(x)*3*t/4,x)*(5-11*t*t); key=round(p['tone'],1)
        if key!=s.key: s.key=key; s.h=[s.fir(p['tone']+10,2.7,fs),s.fir(p['tone']-10,2.73,fs)]; s.z=None
        L=len(s.h[0]); K=max(L,len(s.h[1])); D=int(.0265*fs)+4
        if s.z is None: s.z=np.zeros((2,K-1)); s.old=np.zeros((2,D)) if s.old is None else s.old
        w=np.concatenate([s.z,y],1); s.z=w[:,w.shape[1]-K+1:]; N=1<<int(np.ceil(np.log2(w.shape[1]+1))); y=np.stack([np.fft.irfft(np.fft.rfft(w[c],N)*np.fft.rfft(s.h[c],N),N)[K-1:K-1+n] for c in (0,1)])
        b=np.concatenate([s.old,y],1); s.old=b[:,b.shape[1]-D:]; i=np.arange(n)+s.t; s.t+=n; dl=(1+10*p['vibrato']*(1+np.sin(2*np.pi*p['rate']*i/fs)))*fs/1000; q=np.arange(n)+D-dl; j=np.floor(q).astype(int); fr=q-j
        return ((b[:,j]*(1-fr)+b[:,j+1]*fr)*(1-p['mix'])+x*p['mix']).astype(np.float32)
