"""creates one Airwindows effect (GPL-3.0, Chris Johnson / airwin2rack) with chosen settings"""
import re,numpy as np
from pedalboard import VST3Plugin
A='.ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+'
def dec(t):
    n,_,b=t.partition('.'); n=int(n); o=bytearray(n)
    for i,c in enumerate(b):
        v=A.index(c)
        for k in range(6):
            p=i*6+k
            if p//8<n and v>>k&1: o[p//8]|=1<<(p%8)
    return bytes(o)
def enc(b):
    r=[]; N=len(b)*8
    for i in range(0,N,6):
        v=0
        for k in range(6):
            p=i+k
            if p<N and b[p//8]>>(p%8)&1: v|=1<<k
        r.append(A[v])
    return f'{len(b)}.'+''.join(r)
def new(file,effect,vals=()):
    pl=VST3Plugin(file); s=bytes(pl.raw_state); m=re.search(rb'<IComponent>([^<]*)<',s); c=dec(m[1].decode())
    n=int.from_bytes(c[4:8],'little'); x=c[8:8+n].decode().rstrip('\0'); tail=c[8+n:]
    x=re.sub(r'currentProcessorName="[^"]*"',f'currentProcessorName="{effect}"',x)
    for i,v in enumerate(vals): x=re.sub(rf'awp_{i}="[^"]*"',f'awp_{i}="{v}"',x)
    x=x.encode(); c2=b'VC2!'+len(x).to_bytes(4,'little')+x+b'\0'+tail[1 if tail[:1]==b'\0' and c[8+n-1:8+n]!=b'\0' else 0:]
    xml=s[8:].rstrip(b'\0').replace(m[1],enc(c2).encode()); pl.raw_state=b'VC2!'+len(xml).to_bytes(4,'little')+xml+b'\0'
    return pl
