"""FLAC from a network stream, decoded with the FLAC reader inside pedalboard: no other program is needed.
That reader expects a file with a known length, so Feed plays the file and the length is taken from the last frame."""
import threading
import numpy as np
CRC=[]
for _i in range(256):
    _c=_i
    for _ in range(8): _c=(_c<<1^7 if _c&128 else _c<<1)&255
    CRC.append(_c)
def head(b,i,block):
    """(first sample, samples) of the FLAC frame that starts at b[i], None when there is none"""
    if i+6>len(b) or b[i]!=0xff or b[i+1]&0xfe!=0xf8 or b[i+3]&1: return
    bs,sr=b[i+2]>>4,b[i+2]&15; j=i+4; n=b[j]
    if bs==0 or sr==15 or b[i+3]>>4>10: return
    k=0 if n<128 else 2 if n>>5==6 else 3 if n>>4==14 else 4 if n>>3==30 else 5 if n>>2==62 else 6 if n>>1==126 else 7 if n==254 else -1
    if k<0 or j+max(k,1)+5>len(b): return
    v=n if k==0 else n&(127>>k)
    for q in b[j+1:j+k] if k else b'':
        if q>>6!=2: return
        v=v<<6|q&63
    j+=max(k,1); m=192 if bs==1 else 576<<bs-2 if bs<6 else 256<<bs-8 if bs>7 else 0
    if bs==6: m=b[j]+1; j+=1
    elif bs==7: m=(b[j]<<8|b[j+1])+1; j+=2
    j+=1 if sr==12 else 2 if sr in (13,14) else 0
    if j>=len(b): return
    c=0
    for q in b[i:j]: c=CRC[c^q]
    if c==b[j]: return (v if b[i+1]&1 else v*block,m)
class Feed:
    """looks like a file to the reader; its data arrive bit by bit and only the latest part is kept"""
    KEEP=1<<18; closed=False
    def __init__(s,first):
        b=bytearray(first); s.meta=bytes(first[:42])
        b[21]|=0x0f; b[22:26]=b'\xff\xff\xff\xff'      # without a length the reader would first scan the whole track
        s.b=b; s.base=0; s.p=0; s.end=False; s.cv=threading.Condition()
    def seekable(s): return True
    def readable(s): return True
    def tell(s): return s.p
    def seek(s,p,how=0): s.p=p if how==0 else s.p+p if how==1 else (1<<50)+p; return s.p
    def read(s,n=-1):
        with s.cv:
            while s.p+(n if n>0 else 1)>s.base+len(s.b) and not s.end and s.p<1<<49: s.cv.wait(1)   # the reader takes a short answer for the end
            i=s.p-s.base
            if i<0: raise OSError('cannot go back that far')
            d=bytes(s.b[i:] if n<0 else s.b[i:i+n]); s.p+=len(d)
            if s.p-s.base>2*s.KEEP: k=s.p-s.base-s.KEEP; del s.b[:k]; s.base+=k
            return d
class Flac:
    def __init__(s,first):
        """first: at least the first 42 bytes"""
        if len(first)<42 or first[:4]!=b'fLaC': raise OSError('not FLAC')
        v=int.from_bytes(first[18:26],'big'); s.rate=v>>44; s.ch=(v>>41&7)+1; s.bits=(v>>36&31)+1; s.block=int.from_bytes(first[8:10],'big')
        s.need=max(int.from_bytes(first[15:18],'big'),0) or s.block*s.ch*(s.bits+7)//8+512
        s.need=2*s.need+16384; s.f=Feed(first); s.a=None; s.at=0; s.total=None
    def put(s,d):
        with s.f.cv: s.f.b+=d; s.f.cv.notify_all()
    def close(s):
        with s.f.cv: s.f.end=True; s.f.cv.notify_all()
    def ahead(s): return s.f.base+len(s.f.b)-s.f.p
    def last(s):
        """length of the track, from its last frame"""
        b=bytes(s.f.b); i=len(b)
        while (i:=b.rfind(b'\xff',0,i))>=0:
            h=head(b,i,s.block)
            if h and h[0]>=s.at-2*max(s.block,h[1]): return h[0]+h[1]
        return s.at
    def read(s,n=2048):
        """the next samples as float32 (samples, channels), exact up to 24 bits; None at the end"""
        f=s.f
        while 1:
            with f.cv:
                while not f.end and s.ahead()<(s.need if s.a else 1<<16): f.cv.wait(.5)
                if f.end and s.total is None: s.total=s.last()
            if not s.a:
                from pedalboard.io import AudioFile
                s.a=AudioFile(f)
            if s.total is not None: n=min(n,s.total-s.at)
            if n<=0: return
            n=min(n,s.block or n); x=s.a.read(n).T; s.at+=len(x)
            if not len(x): return
            q=2.**(s.bits-1); return (np.rint(x*np.float64(q-1))/q).astype(np.float32) if s.bits<=24 else x   # the reader divides by 2^n-1: back to the exact value
