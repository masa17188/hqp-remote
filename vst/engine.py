"""Analog Workshop engine: Roon zone "VST" or a song cast from a phone (phone.py) -> four effect stations -> HQPlayer. Serves its page and commands on this computer only (127.0.0.1:8771);
the HQP Remote passes them on to the phone. Usage: engine.py auto[,ROON_IP]|ROON_IP [port]"""
import sys,os,time,json,re,threading,http.server,socket,struct,math,secrets,copy
H=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,H)
import boot,rack as R,roonlink,catalog,phone
from catalog import CATALOG,STATIONS,COMBOS,STEPS
class Engine:
    def __init__(s,host,port=3483,http=8771,hq=None,data=H,log=print):
        s.log=log; s.data=data; s.http=http; s.rack=R.Rack(log); s.lk=threading.RLock(); s.ab=None; s.stop=False; s.dirty=0; s.saved={}; s.t0=time.time(); s.sets=s.read('presets.json',[]); s.phone=None; s.songs={}; s.plk=threading.Lock()
        st=s.read('state.json',{}); s.keep=st.get('units',{}); r=s.rack; r.on=st.get('on',True); r.match=st.get('match',True); r.fr=st.get('fr',0) if st.get('fr',0) in R.FRS else 0
        for k,v in st.get('sel',{}).items():
            if k in r.sel and v.get('id') in CATALOG and CATALOG[v['id']]['st']==k: r.sel[k]=dict(id=v['id'],on=bool(v['on']))
        r.first=s.first; s.go=threading.Event(); s.order=[v['id'] for v in r.sel.values() if v['id']]+sorted(CATALOG,key=lambda i:not CATALOG[i].get('own'))
        s.scan()
        for i in dict.fromkeys(s.order):
            if i in s.have: r.need(i)
        s.chain=roonlink.Chain(host,port,hq=hq,http=http,log=log,go=s.go); s.chain.used=s.used=st.get('used',bool(st)); s.srv=server(s,http); threading.Thread(target=s.srv.serve_forever,daemon=True).start()
    def read(s,f,d):
        try: return json.load(open(os.path.join(s.data,f),encoding='utf-8'))
        except (OSError,ValueError): return d
    def write(s,f,d): p=os.path.join(s.data,f); json.dump(d,open(p+'.new','w',encoding='utf-8'),ensure_ascii=False,indent=1); os.replace(p+'.new',p)
    def there(s,i):
        q=CATALOG[i]; f=q.get('file')
        if f is None: return True
        if not os.path.exists(f) and hasattr(f,'pat'): q['file']=catalog.find(f.pat); f=q['file']
        return os.path.exists(f)
    def scan(s): s.have={i for i in CATALOG if s.there(i)}
    def choose(s,q):
        """the effects of a combination that are installed here, None when one is missing"""
        o={st:next((x for x in (v if isinstance(v,list) else [v]) if x[0] in s.have and x[0] not in s.rack.why),None) for st,v in q.items()}
        return o if all(o.values()) else None
    def first(s,i,u):
        k=s.keep.pop(i,None)
        if k: u.raw.update({a:b for a,b in k.get('raw',{}).items() if a in u.par}); u.pct=k.get('pct',u.pct); u.rev+=1
    # --- songs from a phone (cast.py asks)
    def active(s): r=s.rack; return bool(r.on and (r.fr or any(v['on'] and v['id'] in r.units for v in r.sel.values())))
    def cast(s,q):
        a=q.get('do'); p=s.songs.get(q.get('id'))
        if a=='open':
            if not s.active(): return dict(ok=False,off=True)
            if not re.fullmatch(r'http://127\.0\.0\.1:\d+/m/\d+\.[a-z0-9]+',str(q.get('src'))): raise ValueError('address')
            t=time.time(); p=phone.Song(q['src'],str(q['tag']),s.chain.hq,float(q.get('at') or 0),s.log)
            with s.plk:
                s.songs[p.id]=p
                for i in list(s.songs)[:-2]: s.songs.pop(i).close()
            s.log(f"phone song {p.id}: {p.rate} Hz, {p.dur:.0f} s, opened in {time.time()-t:.2f} s"); return dict(ok=True,id=p.id,rate=p.rate,size=p.size,dur=p.dur,at=p.part.at)
        if a=='active': return dict(ok=True,active=s.active(),over=bool(p and p.over))
        if not p: return dict(ok=False)
        if a=='seek': v=p.seek(q['to'],bool(q.get('end'))); return dict(ok=v is not None,seam=v)
        if a=='close':
            with s.plk: s.songs.pop(p.id,None)
            p.close(); s.phone=None if s.phone is p else s.phone; return dict(ok=True)
        raise ValueError('?')
    # --- main thread: plugins may only be loaded here
    def main(s):
        last=0
        while not s.stop:
            r=s.rack; i=None
            if not r.load_one(): s.go.set(); time.sleep(.1)   # Roon may connect as soon as nothing is loading in this process
            if time.time()-last>15:
                last=time.time(); s.scan()
                for i in s.have:
                    if i not in r.units and i not in r.why and i not in r.todo and i not in r.far: s.log(f'{i}: found, loading'); r.need(i)
            if s.chain.used!=s.used: s.used=s.chain.used; s.dirty=time.time()
            if s.dirty and time.time()-s.dirty>1.5: s.dirty=0; s.save()
        s.save(); s.chain.close()
    def save(s):
        r=s.rack
        if s.ab: return
        s.write('state.json',dict(on=r.on,match=r.match,fr=r.fr,used=s.used,sel=r.sel,units={**s.keep,**{i:dict(raw=u.raw,pct=u.pct) for i,u in r.units.items()}}))
    # --- commands
    def snapshot(s):
        r=s.rack; d=dict(fr=r.fr,sel=copy.deepcopy(r.sel),units={})
        for v in r.sel.values():
            if v['id'] in r.units and v['on']: u=r.units[v['id']]; d['units'][v['id']]=dict(raw=dict(u.raw),pct=u.pct)
        return d
    def restore(s,d):
        r=s.rack
        for i,k in d['units'].items():
            if i not in CATALOG: continue
            u=r.units.get(i)
            if u: u.change(k['raw']); u.pct=k['pct']; u.rev+=1
            else: s.keep[i]=k; r.need(i,True)
        with r.lk: r.sel={k:dict(id=d['sel'].get(k,{}).get('id'),on=bool(d['sel'].get(k,{}).get('on'))) for k in STATIONS}; r.fr=d['fr'] if d['fr'] in R.FRS else 0; r.on=True
    def combo(s,n):
        q=s.choose(COMBOS[n][1]); r=s.rack
        if not q: raise ValueError('没有安装')
        for st,(i,v) in q.items():
            u=r.units.get(i)
            if not u: raise ValueError('这款效果还在加载，请等一会儿')
            u.change(pct=v) if 'pct' in u.spec else u.preset(v)
        with r.lk: r.sel={k:dict(id=q[k][0],on=True) if k in q else dict(r.sel[k],on=False) for k in STATIONS}; r.on=True
    def cmd(s,q):
        r=s.rack; a=q.get('do'); u=r.units.get(q.get('id'))
        if a=='test': return s.test(q)
        if s.ab: raise ValueError('盲听进行中，请先结束盲听')
        if a=='master': r.on=bool(q['on'])
        elif a=='pick':
            i=q['id']; st=CATALOG[i]['st']
            if i not in r.units: raise ValueError(r.why.get(i) or '正在加载，请稍等')
            with r.lk: r.sel[st]=dict(id=i,on=bool(q.get('on',True))); r.on=r.on or r.sel[st]['on']
        elif a=='off':
            with r.lk: [v.update(on=False) for v in r.sel.values()]; r.fr=0
        elif a=='station':
            with r.lk:
                if r.sel[q['st']]['id'] in r.units: r.sel[q['st']]['on']=bool(q['on']); r.on=r.on or bool(q['on'])
        elif a=='pct': u.change(pct=q['v'])
        elif a=='raw': u.change({q['k']:q['v']})
        elif a=='preset': u.preset(int(q['n']))
        elif a=='program': u.program(q['name'])
        elif a=='reset': u.preset(min(u.spec.get('start',0),len(u.pre_sets)-1)) if u.pre_sets else (u.change(u.def_),u.change(pct=u.spec.get('pct0')))
        elif a=='fr': r.fr=float(q['v']) if float(q['v']) in R.FRS else 0; r.on=r.on or bool(r.fr)
        elif a=='match': r.match=bool(q['on'])
        elif a=='combo': s.combo(int(q['n']))
        elif a=='save':
            n=str(q['name']).strip()[:24]
            if not n: raise ValueError('请先起个名字')
            s.sets=[x for x in s.sets if x['name']!=n]+[dict(name=n,**s.snapshot())]; s.write('presets.json',s.sets)
        elif a=='load': s.restore(next(x for x in s.sets if x['name']==q['name']))
        elif a=='del': s.sets=[x for x in s.sets if x['name']!=q['name']]; s.write('presets.json',s.sets)
        elif a=='quit': s.stop=True
        else: raise ValueError('?')
        s.dirty=time.time()
        if a!='raw': s.log('set '+json.dumps(q,ensure_ascii=False)[:160])
    def test(s,q):
        r=s.rack; b=s.ab; c=q['c']
        if c=='start':
            w=q.get('what','all')
            if b: return
            if w!='all' and not (r.sel[w]['on'] if w in r.sel else r.fr) or w=='all' and not (r.fr or any(v['on'] for v in r.sel.values())) or not r.on: raise ValueError('要先打开效果，才能和关闭时比较')
            s.ab=b=dict(what=w,x=secrets.choice('AB'),n=0,ok=0,of=10,cur='A',last='',hist='',heard=''); r.test=w; s.log('blind test '+w)
        elif not b: return
        elif c=='stop': s.log(f"blind test {b['what']}: {b['ok']} of {b['n']} {b['hist']}"); s.ab=None; r.test=None; r.show=True; return
        elif c=='play' and q['v'] in ('A','B','X') and b['n']<b['of']: b['cur']=q['v']; b['heard']+=q['v']
        elif c=='answer' and q['v'] in ('A','B') and b['n']<b['of'] and 'X' in b['heard']:
            good=q['v']==b['x']; b['n']+=1; b['ok']+=good; b['hist']+='✓' if good else '✗'; b['last']=[b['n'],b['x'],good]; b['x']=secrets.choice('AB'); b['cur']='A'; b['heard']=''
            if b['n']==b['of']: s.log(f"blind test {b['what']}: {b['ok']} of {b['n']} {b['hist']}")
        k=b['x'] if b['cur']=='X' else b['cur']; r.show=k=='B'
    # --- what the page shows
    def info(s):
        r=s.rack; c=s.chain; t=c.q[0] if c.q else None; b=s.ab; now=max(0,c.pos()) if c.cur else 0; m=None
        for q in reversed(list(r.meters)):
            if q[0]<=now: m=q; break
        f=s.phone; f=f if f and f.heard and not f.done and time.time()-f.pp[1]<3 and f.pp[0] else None   # a song from a phone is in HQPlayer
        if f:
            now=(f.pos()-f.base/f.rate)*f.rate; m=next((q for q in reversed(list(r.meters)) if q[0]<=now),None)
        if b: m=None   # the meters would give the answer away
        tiles=[dict(id=i,st=q['st'],n=q['n'],by=q['by'],pic=q['pic'],d=q['d'],s='ok' if i in r.units and not r.units[i].err else 'bad' if i in r.units else 'fail' if i in r.why else 'load') for i,q in CATALOG.items() if i in s.have or i in r.units]
        more=[dict(n=q['n'],by=q['by'],pic=q['pic'],d=q['d'],st=q['st'],url=q['url']) for i,q in CATALOG.items() if 'url' in q and i not in s.have and i not in r.units]
        sm={}
        for k,v in r.sel.items():
            u=r.units.get(v['id']); sm[k]=dict(id=v['id'],on=v['on'],n=CATALOG[v['id']]['n'] if v['id'] else None,pic=CATALOG[v['id']]['pic'] if v['id'] else None,v=(f"{u.pct:g} %" if u.pct is not None and 'pct' in u.spec else u.pre_sets[u.which()][0] if u.which()>=0 else ['自定义','Custom']) if u else '')
        ab=dict({k:b[k] for k in ('what','n','ok','of','cur','last','hist')},can='X' in b['heard'],p=round(100*sum(math.comb(b['n'],i) for i in range(b['ok'],b['n']+1))/2**b['n'],1)) if b else None
        return dict(ok=True,on=r.on,match=r.match,fr=r.fr,sel=sm,tiles=tiles,busy=r.busy,left=len(r.todo)+len(r.far),more=more,used=c.used,combos=[[n,k] for k,(n,q) in enumerate(COMBOS) if s.choose(q)],sets=[x['name'] for x in s.sets],ab=ab,steps=STEPS,frs=R.FRS,
            roon=c.online,zone=c.name,trouble=c.trouble,nodac=c.nodac and not f,other=c.other if not f else False,phone=bool(f),state=c.state if not f else 'running' if f.pp[0]==2 else 'paused',rate=f.rate if f else t.rate if t else 0,bits=t.bits if t and not f else 0,pos=round(f.now(),1) if f else round(max(0,t.played)/t.rate,1) if t and t.rate else 0,delay=round(max(0.,f.v/f.rate-f.pos()) if f else c.delay(),1),lim=r.lim,load=round(100*r.cpu),
            meter=dict(st={k:dict(c=v['c'],vu=v['vu'],g=v['g']) for k,v in m[1].items()},lv=m[2]) if m and (c.state=='running' or f and f.pp[0]==2) else None)
TYPES={'.html':'text/html; charset=utf-8','.jpg':'image/jpeg','.txt':'text/plain; charset=utf-8','.js':'text/javascript; charset=utf-8','.woff':'font/woff'}
def server(e,port):
    class S(http.server.BaseHTTPRequestHandler):
        protocol_version='HTTP/1.0'
        def log_message(s,*a): pass
        def ok(s,ct,b,cache='no-store',code=200): s.send_response(code); s.send_header('Content-Type',ct); s.send_header('Content-Length',str(len(b))); s.send_header('Cache-Control',cache); s.end_headers(); s.wfile.write(b)
        def js(s,d,code=200): s.ok('application/json; charset=utf-8',json.dumps(d,ensure_ascii=False).encode(),code=code)
        def mine(s):
            # only programs on this computer, and no foreign web pages
            if (s.headers.get('Host') or '') not in (f'127.0.0.1:{port}',f'localhost:{port}') or s.headers.get('Origin') not in (None,f'http://127.0.0.1:{port}',f'http://localhost:{port}'): s.send_error(403); return False
            return True
        def do_POST(s):
            if not s.mine(): return
            try: q=json.loads(s.rfile.read(min(65536,int(s.headers.get('Content-Length') or 0))) or b'{}'); s.js(e.cast(q)) if s.path=='/phone' else (e.cmd(q),s.js(dict(ok=True)))
            except ValueError as x: s.js(dict(ok=False,error=str(x)))
            except Exception as x: e.log(f'command: {type(x).__name__} {x}'); s.js(dict(ok=False,error='这个操作没有成功'))
        def do_HEAD(s): s.do_GET(True)
        def do_GET(s,head=False):
            if not s.mine(): return
            p,_,q=s.path.partition('?'); q=dict(x.partition('=')[::2] for x in q.split('&'))
            if p=='/info':
                if q.get('ui'): e.chain.page=time.time()   # a page is open: also watch what else HQPlayer plays
                return s.js(e.info())
            if p=='/unit':
                u=e.rack.units.get(q.get('id')); from urllib.parse import unquote
                return s.js(dict(ok=True,**u.info(unquote(q.get('group','')) or True if q.get('full') else False)) if u else dict(ok=False,error='还没加载好'))
            m=re.fullmatch(r'/(|page\.html|photos/[a-z0-9]+\.jpg|photos/CREDITS\.txt|fonts/[a-z-]+\.woff|serif\.woff)',p)
            if m: f=os.path.join(os.path.dirname(H) if p.startswith('/fonts/') else H,*(m[1] or 'page.html').split('/')); return s.ok(TYPES[os.path.splitext(f)[1]],open(f,'rb').read(),'no-cache' if f.endswith('html') else 'max-age=86400') if os.path.exists(f) else s.send_error(404)
            m=re.fullmatch(r'/p/(\d+)\.wav',p)
            if m: return s.phone(e.songs.get(int(m[1])))
            m=re.fullmatch(r'/s/(\d+)\.wav',p); c=e.chain; st=c.cur
            if not m or not st or st.id!=int(m[1]): return s.send_error(404)
            s.send_response(200); s.send_header('Content-Type','audio/wav'); s.send_header('Accept-Ranges','none'); s.end_headers()
            if head: return
            if e.phone: e.phone.gen+=1   # Roon takes over
            st.gen+=1; g=st.gen; s.connection.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1); s.connection.setsockopt(socket.SOL_SOCKET,socket.SO_SNDBUF,65536); at=0
            with e.lk:   # HQPlayer opens the stream twice; one reader at a time uses the effects
                try:
                    if st.gen!=g: return
                    s.wfile.write(b'RIFF\xff\xff\xff\xffWAVEfmt '+struct.pack('<IHHIIHH',16,1,2,st.rate,st.rate*8,8,32)+b'data\xff\xff\xff\xff'); at=c.feed(st,g,e.rack,s.wfile.write)
                    if not st.dead and st.gen==g: e.log(f'stream {st.id}: all {at/st.rate:.2f} s delivered, load {100*e.rack.cpu:.0f} %, limiter {e.rack.lim}')
                except OSError: e.log(f'stream {st.id}: listener closed') if not st.dead and st.gen==g else None
        def phone(s,p):
            if not p: return s.send_error(404)
            g=p.listener(); c=e.chain
            if c.cur: c.cur.gen+=1   # HQPlayer has left Roon's stream; the effects are free
            old=e.phone
            if old and old is not p: old.close()   # and the song before: paused and cut off, it would not notice by itself and keep the effects
            with e.lk:
                try:
                    if p.gen!=g: return s.send_error(409)
                    if e.phone is not p: old,e.phone=e.phone,p; old and old.close()
                    s.send_response(200); s.send_header('Content-Type','audio/wav'); s.send_header('Content-Length',str(p.size)); s.send_header('X-At',f'{p.part.at:.3f}'); s.end_headers()
                    s.connection.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1); s.connection.setsockopt(socket.SOL_SOCKET,socket.SO_SNDBUF,262144); s.wfile.write(p.head())
                    if p.play(g,e.rack,s.wfile.write): e.log(f'phone song {p.id}: all delivered, {p.v/p.rate:.1f} s, load {100*e.rack.cpu:.0f} %, limiter {e.rack.lim}')
                except OSError: e.log(f'phone song {p.id}: listener closed') if p.gen==g else None
                finally:
                    if p.gen==g: p.part.close(); p.heard=True; s.close_connection=True
    class Srv(http.server.ThreadingHTTPServer): daemon_threads=True; allow_reuse_address=False
    return Srv(('127.0.0.1',port),S)
if __name__=='__main__':
    lf=open(os.path.join(H,'engine.log'),'a',encoding='utf-8',buffering=1)
    if lf.tell()>2e6: lf.truncate(0)
    def log(m):
        l=time.strftime('%m-%d %H:%M:%S ')+str(m); lf.write(l+'\n')
        if sys.stdout: print(l)
    try: e=Engine(sys.argv[1],http=int(sys.argv[2]) if len(sys.argv)>2 else 8771,log=log)
    except OSError as x: log(f'cannot start: {x}'); os._exit(3)
    log('engine ready')
    try: e.main()
    except KeyboardInterrupt: e.chain.close()
    except Exception as x: import traceback; log(traceback.format_exc())
    log('engine ended'); os._exit(0)   # some plugins crash when Python unloads them
