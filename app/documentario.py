"""Fila local por vídeo. Só o servidor conhece os executáveis e o catálogo."""
import concurrent.futures as cf
import hashlib, json, os, re, shutil, subprocess as sp, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT/'ferramentas/hf-canal4'
KIT = ROOT/'skills/editar-video-documentario/kit'
PY = ROOT/'ferramentas/py312-canal4/python.exe'
LEG = ROOT/'ferramentas/legendas'
LOCK = threading.Lock()

def save(p, data):
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=p.parent,delete=False) as tmp:
        json.dump(data,tmp,ensure_ascii=False,indent=2)
    Path(tmp.name).replace(p)

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def inside(root,p):
    p=Path(p)
    if not p.resolve().is_relative_to(root) or any(x.is_symlink() or getattr(x,'is_junction',lambda:False)() for x in [p,*p.parents] if x.is_relative_to(root)):
        raise ValueError('Caminho fora do vídeo ou link')
    if p.is_file() and p.stat().st_nlink>1:
        raise ValueError('Arquivo compartilhado')
    return p

def resumo_erro(msg):
    """Só o motivo da falha. Sem as linhas de progresso, que escondiam o erro."""
    limpo='\n'.join(l for l in msg.splitlines() if not l.startswith('[hyperframes]')).strip()
    try:data=json.JSONDecoder().raw_decode(limpo[limpo.index('{'):])[0]
    except ValueError:return limpo[-2500:]
    achados=[]
    for parte,v in data.items() if isinstance(data,dict) else ():
        for x in v.get('findings',[]) if isinstance(v,dict) else ():
            if x.get('severity')=='error':
                achados.append(parte+': '+json.dumps({k:y for k,y in x.items() if k!='severity'},ensure_ascii=False)[:600])
    return '\n'.join(achados)[:2500] or limpo[-2500:]

def run(args,cwd,limit=240):
    env=dict(os.environ,PYTHONUTF8='1',PLAYWRIGHT_BROWSERS_PATH=str(PY.parent/'browsers'))
    with tempfile.TemporaryFile() as f:
        proc=sp.Popen(args,cwd=cwd,stdout=f,stderr=sp.STDOUT,env=env,stdin=sp.DEVNULL)
        try: proc.wait(timeout=limit)
        except sp.TimeoutExpired:
            sp.run(['taskkill','/T','/F','/PID',str(proc.pid)],capture_output=True)
            raise TimeoutError(f'Tempo excedido ({limit}s)')
        f.seek(max(0,f.tell()-(400000 if proc.returncode else 12000)))
        msg=f.read().decode('utf8','replace')
        if proc.returncode: raise RuntimeError(resumo_erro(msg) or f'Erro {proc.returncode}')
        return msg

def cli(v):
    if not re.fullmatch(r'\d+\.\d+\.\d+',v): raise ValueError('Versão inválida')
    return [shutil.which('node'),HOME/v/'node_modules/hyperframes/bin/hyperframes.mjs']

def prepare(video,notify=print):
    root=Path(video).resolve()
    w=inside(root,root/'_work')
    w.mkdir(exist_ok=True)
    pin=inside(root,w/'hyperframes.json')
    HOME.mkdir(exist_ok=True,parents=True)
    db=HOME/hashlib.sha256(str(root).lower().encode()).hexdigest()
    db.mkdir(exist_ok=True)
    with LOCK:
        if (db/'pin.json').exists():
            ver=read(db/'pin.json')
        else:
            last=HOME/'ultima.json'
            try:
                npm=shutil.which('npm.cmd')
                ver=json.loads(run([npm,'view','hyperframes','version','--json','--prefer-online','--fetch-retries=0'],HOME,25))
                cmd=cli(ver)
                if not (HOME/ver/'testado.json').exists():
                    if not cmd[1].exists():
                        run([npm,'install','--prefix',HOME/ver,'--no-audit','--no-fund','hyperframes@'+ver],HOME,360)
                    with tempfile.TemporaryDirectory(dir=HOME,ignore_cleanup_errors=True) as tmp:
                        p=Path(tmp)
                        shutil.copy(KIT/'gsap.min.js',p)
                        (p/'index.html').write_text("""<!doctype html><html><head><script src="gsap.min.js"></script></head><body style="margin:0"><div id="root" data-composition-id="teste" data-width="640" data-height="360" data-start="0" data-duration="1" style="width:640px;height:360px;background:#213340"><div id="a" style="width:40px;height:40px;background:red"></div></div><script>window.__timelines={teste:gsap.timeline({paused:true}).to('#a',{x:490,duration:1})}</script></body></html>""")
                        for args in [['check','--json'],['snapshot','--at','0.5'],['render','--fps','60','-o','teste.mp4']]:
                            run(cmd+args,p)
                            if args[0]=='snapshot' and not any(p.rglob('frame-*.png')):
                                raise RuntimeError('HyperFrames não gerou quadro de teste')
                        if '60/1,60' not in run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate,nb_frames','-of','csv=p=0','teste.mp4'],p):
                            raise RuntimeError('Teste sem 60 quadros')
                    save(HOME/ver/'testado.json',True)
                save(last,ver)
            except Exception as e:
                if not last.exists(): raise
                ver=read(last)
                notify(f'HyperFrames sem atualização, mantido {ver}. {" ".join(str(e).split())[:120]}')
            save(db/'pin.json',ver)
        save(pin,dict(versao=ver,fps=60))
    return w,db,ver

def voice(w,audio=None):
    r=w.parent
    msg=run([LEG/'venv/Scripts/python.exe','-I',LEG/'alinhar.py','--audio',inside(r,audio or r/'narracao.mp3'),'--roteiro',inside(r,r/'roteiro.txt'),
        '--words',inside(r,w/'words.json'),'--asr',inside(r,w/'asr.json'),'--cache',inside(r,w/'cache-voz.json'),'--relatorio',inside(r,w/'legenda-relatorio.txt')],LEG,3600)
    return dict(log=msg[-500:],arquivos=['words.json','asr.json','legenda-relatorio.txt'])

def worker(w,db,v,req):
    try:
        if inside(w.parent,req).stat().st_size>4096: raise ValueError('Pedido grande demais')
        data=read(req)
        result=dispatch(w,db,v,data)
        save(inside(w.parent,req.with_suffix('.resposta')),dict(ok=True,**result))
    except Exception as e:
        save(inside(w.parent,req.with_suffix('.resposta')),dict(ok=False,erro=str(e)[:2600]))

def listen(ctx,alive):
    w,db,v=ctx
    q=inside(w.parent,w/'pedidos')
    q.mkdir(exist_ok=True)
    current={}
    with cf.ThreadPoolExecutor(4) as pool:
        while alive():
            for p in q.glob('*.json'):
                if not re.fullmatch('[a-f0-9]{32}',p.stem) or p.with_suffix('.resposta').exists() or (p in current and not current[p].done()): continue
                try:
                    inside(w.parent,p)
                    current[p]=pool.submit(worker,w,db,v,p)
                except (ValueError,OSError): continue
            time.sleep(.5)

def dispatch(w,db,v,d):
    op=d['op']
    if op=='voz' and len(d)==1: return voice(w)
    if op in ('buscar','baixar'):
        # O processo separado limita a duração total e preserva os imports do app.
        result=run([sys.executable,'-I',Path(__file__).resolve(),'--acervo',w,db,json.dumps(d)],ROOT,1350 if op=='baixar' else 360)
        return json.loads(result)
    return graphic(w,v,d)


def fetch(url,dest,limit):
    import requests
    from urllib.parse import urlsplit,urljoin
    start=time.monotonic()
    for _ in range(5):
        u=urlsplit(url)
        if u.scheme!='https' or u.port or not any(u.hostname==h or u.hostname.endswith('.'+h) for h in ('wikimedia.org','archive.org','openverse.org','staticflickr.com','flickr.com','loc.gov','nypl.org','si.edu','flickrusercontent.com')):
            raise ValueError('Endereço não autorizado para download')
        with requests.get(url,stream=True,timeout=25,allow_redirects=False,headers={'User-Agent':'Octopus/1.0 (documentary research)'}) as r:
            if r.is_redirect:
                url=urljoin(url,r.headers['Location'])
                continue
            r.raise_for_status()
            with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
                for chunk in r.iter_content(131072):
                    if f.tell()+len(chunk)>limit or time.monotonic()-start>1200: raise ValueError('Download longo ou grande demais')
                    f.write(chunk)
            for retry in range(20):
                try:
                    Path(f.name).replace(dest)
                    break
                except PermissionError:
                    if retry==19: raise
                    time.sleep(.5)
            return
    raise ValueError('Redirecionamentos demais')

def archive(w,db,d):
    sys.path.insert(0,str(ROOT/'pontes/imagens-abertas'))
    import fontes
    a=inside(w.parent,w/'acervo')
    a.mkdir(exist_ok=True)
    if d['op']=='buscar' and set(d)=={'op','fonte','consulta'}:
        q=d['consulta']
        src=d['fonte']
        if not re.fullmatch(r"[\w .,'-]{2,85}",q) or (src in ('archive','titulo') and len(q.split())>2): raise ValueError('Consulta inválida ou longa')
        fn={'wikimedia':fontes.wikimedia,'openverse':fontes.openverse,'filme':fontes.wikimedia_videos,'titulo':lambda q,n: fontes.archive_videos('title:('+q+')',n),'archive':fontes.archive_videos}[src]
        items=fn(q,10)
        if not items and src in ('wikimedia','filme'):
            time.sleep(3)
            items=fn(q,10)
        def preview(i):
            key=hashlib.sha256(i['id'].encode()).hexdigest()[:20]
            i['codigo']=key
            i['credito']=f"{i['autor']} — {i['titulo']} ({i['licenca']}) {i['pagina']}"
            with LOCK: save(db/(key+'.json'),i)
            f=inside(w.parent,a/(key+'.jpg'))
            try:
                if not f.exists(): fetch(i['preview'],f,12000000)
                i['previa']=f.name
            except Exception as e: i['erro_previa']=str(e)
        with cf.ThreadPoolExecutor(3) as ex: list(ex.map(preview,items))
        result=inside(w.parent,a/(src+'-'+hashlib.sha256(q.encode()).hexdigest()[:10]+'.json'))
        save(result,dict(busca=q,itens=items))
        return dict(arquivos=['acervo/'+result.name],quantidade=len(items))
    if set(d)!={'op','id'} or not re.fullmatch('[a-f0-9]{20}',d['id']): raise ValueError('Código inválido')
    key=d['id']
    item=read(db/(key+'.json'))
    ext=Path(item['original'].split('?')[0]).suffix.lower()
    if ext not in ('.jpg','.jpeg','.png','.mp4','.webm','.ogv','.webp','.tif','.gif'): raise ValueError('Formato não permitido')
    dest=inside(w.parent,a/('original-'+key+ext))
    reuse=False
    if dest.is_file() and item['id'].startswith('archive-video:'):
        from urllib.parse import unquote
        ident=item['id'].split(':')[1]
        if re.fullmatch(r'[\w.-]+',ident):
            meta=fontes._get('https://archive.org/metadata/'+ident)
            filename=unquote(item['original'].split('/')[-1])
            digest=next((x.get('sha1') for x in meta['files'] if x['name']==filename),None)
            with dest.open('rb') as stream:
                reuse=bool(digest and hashlib.file_digest(stream,'sha1').hexdigest()==digest)
    if not reuse: fetch(item['original'],dest,1200000000)
    save(inside(w.parent,dest.with_suffix('.json')),item)
    return dict(arquivos=['acervo/'+dest.name,'acervo/'+dest.stem+'.json'],credito=item['credito'])


def graphic(w,v,d):
    op=d['op']
    keys={'conferir':set(),'quadro':{'tempo'},'render':set(),'recortar':{'entrada','saida'}}
    if op not in keys or set(d)!=keys[op]|{'nome','op'}: raise ValueError('Operação ou campos inválidos')
    name=d['nome']
    if not re.fullmatch('[a-z][a-z0-9_]{0,39}',name) or name in ('out','con','nul','prn','aux'): raise ValueError('Nome inválido')
    root=w.parent
    src=inside(root,w/'hf'/name)
    cmd=cli(v)
    if op=='recortar':
        a,b=d['entrada'],d['saida']
        if not re.fullmatch(r'assets/[a-z0-9_]+\.mp4',a) or not re.fullmatch(r'assets/[a-z0-9_]+\.webm',b): raise ValueError('Recorte inválido')
        dest=inside(root,src/b)
        msg=run(cmd+['remove-background',inside(root,src/a),'-o',dest,'--quality','best'],HOME,1800)
        return dict(log=msg[-300:],arquivos=[dest.relative_to(w).as_posix()])
    # Só a composição e mídias locais. Nunca copiar configurações, plugins ou scripts do sistema.
    with tempfile.TemporaryDirectory(dir=HOME,ignore_cleanup_errors=True) as tmp:
        p=Path(tmp)
        for f in [src/'index.html',*inside(root,src/'assets').rglob('*')]:
            inside(root,f)
            if f.is_dir(): continue
            rel=f.relative_to(src)
            if not re.fullmatch(r'[\w./-]+',rel.as_posix()) or f.suffix.lower() not in ('.html','.js','.png','.jpg','.jpeg','.mp4','.webm','.woff2','.ttf','.svg','.css','.webp'):
                raise ValueError('Arquivo não permitido '+str(rel))
            dst=p/rel
            dst.parent.mkdir(exist_ok=True,parents=True)
            if f.suffix.lower() in ('.html','.js','.svg','.css') and rel.as_posix()!='assets/gsap.min.js':
                body=f.read_text(encoding='utf-8-sig')
                if re.search(r'file:|https?://(?!www\.w3\.org/)|\.\.[/\\]|(?:src|href)\s*=\s*["\'](?:/|\\|[a-z]:)|<iframe|<object',body,re.I):
                    raise ValueError('Use somente recursos locais em assets')
                if re.search(r'<base\b|<embed|<meta[^>]+http-equiv|(?:fetch|import|WebSocket|XMLHttpRequest|Worker|sendBeacon)\s*\(|require\s*\(|node:|javascript:|\bprocess\s*\.',body,re.I):
                    raise ValueError('Recurso externo ou ativo não permitido')
            if rel.as_posix()=='assets/gsap.min.js': f=KIT/'gsap.min.js'
            shutil.copyfile(f,dst)
        logs=[]
        if op in ('conferir','render'):
            logs.append(run([PY,'-I',KIT/'lint_slide.py',p],p))
            logs.append(run(cmd+['check','--json'],p,300))
        files=[]
        if op=='quadro':
            t=float(d['tempo'])
            if not 0<=t<7200: raise ValueError('Tempo inválido')
            logs.append(run(cmd+['snapshot','--at',str(t)],p))
            choices=[f for f in p.rglob('*') if f.suffix.lower() in ('.jpg','.png','.webp') and 'assets' not in f.parts]
            if not choices: raise RuntimeError('Quadro ausente '+logs[-1][-500:])
            output=next((x for x in choices if x.name.startswith('frame-00-')),choices[0])
            rel=f'quadros/{name}-{t:g}'+output.suffix
        if op=='render':
            output=p/'video.mp4'
            logs.append(run(cmd+['render','--fps','60','-o',output],p,3000))
            rel='hf/out/'+name+'.mp4'
        if op!='conferir':
            dst=inside(root,w/rel)
            dst.parent.mkdir(exist_ok=True,parents=True)
            # O Windows preserva a permissão da pasta de origem ao mover.
            # Crie o resultado no vídeo para o Codex offline conseguir ler.
            with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as tmp_out:
                with output.open('rb') as stream:
                    shutil.copyfileobj(stream,tmp_out)
            Path(tmp_out.name).replace(dst)
            files.append(rel)
        return dict(arquivos=files,versao=v,log=logs)

if __name__=='__main__':
    if sys.argv[1]=='--acervo':
        print(json.dumps(archive(Path(sys.argv[2]),Path(sys.argv[3]),json.loads(sys.argv[4]))))
    else:
        listen(prepare(sys.argv[1]),lambda: not (Path(sys.argv[1])/'_work/parar').exists())







