"""One plugin in a process of its own: slow loading never disturbs the music and a crash only ends this process. Started by rack.py; talks through stdin/stdout."""
import sys,os,pickle,struct
out=os.fdopen(os.dup(1),'wb',buffering=0); os.dup2(os.open(os.devnull,os.O_WRONLY),1); inp=sys.stdin.buffer
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
def main():
    import boot
    from catalog import CATALOG
    import rack
    u=None
    while 1:
        h=inp.read(4)
        if len(h)<4: return
        do,*a=pickle.loads(inp.read(struct.unpack('<I',h)[0]))
        try:
            if do=='run': r=u(*a)
            elif do=='load': u=rack.Unit(CATALOG[a[0]]); r=dict(par=list(u.par),raw=u.raw,progs=u.progs,pre_sets=u.pre_sets,def_=u.def_,pct=u.pct,lat=u.lat)
            elif do=='apply': u.raw,u.pct=dict(a[0]),a[1]; u.apply(); r=u.lat
            elif do=='info': u.raw,u.pct=dict(a[0]),a[1]; r=u.info(a[2])
            elif do=='reset': r=u.pl.reset()
            m=(1,r)
        except Exception as e: m=(0,f'{type(e).__name__}: {e}'[:200])
        b=pickle.dumps(m,5); out.write(struct.pack('<I',len(b))+b)
try: main()
finally: os._exit(0)
