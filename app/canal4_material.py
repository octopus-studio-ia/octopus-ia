"""Só operações observadas nos conectores podem fornecer URLs de stock."""
import hashlib, json, re, shutil, tempfile, zipfile, time
from pathlib import Path
from urllib.parse import urlsplit
import requests
from PIL import Image
import economia, footage
from canal4_travas import digest
from documentario import save,read

def eventos(e,key):
    log=e.c/(key+'.jsonl')
    if not log.exists():return
    with log.open(encoding='utf8') as f:
        for line in f:
            try:
                obj=json.loads(line).get('item') or {}
                if obj.get('type')!='mcp_tool_call' or obj.get('status')!='completed':continue
                op=obj['tool'].split('.')[-1].split('__')[-1]
                args=obj.get('arguments') or {}
                if isinstance(args,str):args=json.loads(args)
                banco=(str(obj.get('server') or '')+' '+obj['tool']).lower()
                if not any(x in banco for x in ('storyblocks','envato')):continue
                if op=='view_items':yield op,args,{};continue
                res=economia.unpack(obj['result'])
                if isinstance(res,dict):yield op,args,res
            except (KeyError,ValueError,TypeError,IndexError):continue

def baixar(url,dest,limite):
    if urlsplit(url).scheme!='https':raise ValueError('URL inválida')
    start=time.time()
    with requests.get(url,timeout=(12,55),stream=True) as r:
        if r.status_code!=200: raise RuntimeError('Banco respondeu '+str(r.status_code))
        with dest.open('wb') as f:
            for part in r.iter_content(256*1024):
                if time.time()-start>2400 or len(part)+f.tell()>limite:raise ValueError('Tempo ou tamanho excedido')
                f.write(part)

def blocos(itens):
    n=len(itens)
    k=(n+11)//12
    for i in range(k):
        yield itens[i*n//k:(i+1)*n//k]

def pesquisa(e,lote):
    """Aceita as cenas boas e pesquisa de novo só as recusadas, até duas vezes."""
    motivos={}
    pendentes=lote
    for n in range(3):
        motivos=pesquisar(e,pendentes,motivos,n)
        pendentes=[s for s in pendentes if s['id'] in motivos]
        if not pendentes:return
        if n<2:e.aviso(f'Busca · cenas {list(motivos)} serão pesquisadas de novo ({n+1} de 2)')
    # Último recurso: reconstituição pelo ChatGPT, sem quebrar a proporção de vídeos nem as fontes obrigatórias.
    for s in list(pendentes):
        outras=[t['fonte'] for t in e.sc if t is not s]
        if s['fonte'] in outras and 2*sum(f.endswith('_video') for f in outras)>=len(e.sc):
            e.aviso(f"Cena {s['id']} · sem material nos bancos. Reconstituição criada pelo ChatGPT.")
            s.update(fonte='ia_chatgpt',prompt=f"Cena que ilustra a fala: {s.get('frase') or ''}. {s['visual']}")
            pendentes.remove(s)
    if not pendentes:return
    motivos={k:v for k,v in motivos.items() if k in [s['id'] for s in pendentes]}
    raise RuntimeError('Pesquisa sem material adequado · '+' | '.join(f'Cena {k}: {v}' for k,v in motivos.items())[:600])

def folhas(e,key,opcoes):
    """Folhas com as opções dos dois bancos. Uma linha por cena, uma letra por opção."""
    from PIL import ImageDraw,ImageFont,ImageOps
    try:fonte=ImageFont.truetype('arialbd.ttf',30)
    except OSError:fonte=ImageFont.load_default()
    ids=list(opcoes)
    saida=[]
    for p in range(0,len(ids),4):
        grupo=ids[p:p+4]
        tela=Image.new('RGB',(400*6,265*len(grupo)),'white')
        d=ImageDraw.Draw(tela)
        for y,i in enumerate(grupo):
            for x,o in enumerate(opcoes[i]):
                with Image.open(o['previa']) as im:
                    # Mostra exatamente o corte 16:9 que vai aparecer no vídeo.
                    em_pe=im.width<im.height
                    tela.paste(ImageOps.fit(im.convert('RGB'),(396,223)),(400*x,265*y+40))
                d.text((400*x+8,265*y+3),f"Cena {i} - {o['letra']}"+(' (em pé)' if em_pe else ''),fill='black',font=fonte)
        dest=e.c/f'{key}-folha{p//4+1}.jpg'
        tela.save(dest,quality=88)
        saida.append(dest)
    return saida

def pesquisar(e,lote,motivos,n):
    key='pesquisa-'+'-'.join(str(s['id']) for s in lote)+(f'-r{n}' if n else '')
    dados=[{k:s.get(k) for k in ('id','visual','busca','frase','fonte')} for s in lote]
    extra=f' Tentativa anterior recusada: {motivos}. Para essas cenas use termos mais simples e um plano mais comum que sirva à mesma fala.' if motivos else ''
    ruins={}
    try:
        r=e.ask(key,f"""Pesquise em lote para Canal Quatro {dados}. Para cada cena consulte os dois MCP: Envato search (stock-video ou photos) e Storyblocks search_videos ou search_images, conforme a fonte ser vídeo ou foto. Busque a ação principal com termos curtos, sem exigir todos os detalhes do visual. Indique até 3 candidatos de cada banco por cena, do melhor para o pior, coerentes com o gesto e a época. Evite fundo verde, ilustração, letreiro e tomada com cara de propaganda. Economize: no máximo 2 buscas por banco em cada cena, 20 resultados por busca, a segunda só se a primeira não servir. Prefira horizontais. Não abra prévias: o aplicativo mostra as imagens na etapa seguinte. Exclua {sorted(e.excluidos)}. Sem repetir. Não licencie nem baixe. O campo erro serve somente para banco fora do ar ou sem acesso, nunca para observações.{extra} JSON {{ "erro":"","cenas":[{{"id":1,"envato":["uuid"],"storyblocks":["id"]}}]}}""",tools=True,seconds=1500)
        env,sb={},{}
        for op,args,res in eventos(e,key):
            if op=='search':
                for x in res.get('items',[]):env[str(x['item_uuid'])]=(x,x.get('item_type')=='stock-video')
            if op in ('search_videos','search_images'):
                for x in res.get('results',[]):sb[str(x['id'])]=(x,op=='search_videos')
        if not env or not sb:raise RuntimeError(('Envato' if not env else 'Storyblocks')+' sem resposta válida. '+str(r.get('erro',''))[:120])
        candidatos={int(x['id']):x for x in r['cenas']}
        opcoes,usados={},set()
        for s in lote:
            x=candidatos.get(s['id'],{})
            video=s['fonte'].endswith('_video')
            dur=s['fim']-s['inicio'] if 'fim' in s else 0
            unico=sum(t['fonte']==s['fonte'] for t in e.sc)<2
            lista=[]
            for banco,base in (('envato',env),('storyblocks',sb)):
                if unico and not s['fonte'].startswith(banco):continue
                ids=x.get(banco) or []
                for sid in [str(i) for i in (ids if isinstance(ids,list) else [ids])][:3]:
                    if sid not in base or sid in usados or sid in e.excluidos or not footage.ID.fullmatch(sid) or footage.banco(sid)!=banco:continue
                    item,eh_video=base[sid]
                    if eh_video!=video or not item.get('thumbnail_url'):continue
                    # Clipe curto demais travaria a montagem.
                    if video and item.get('duration') and float(item['duration'])<(dur+.6)*.62+.2:continue
                    img=e.c/('previa-'+sid+'.jpg')
                    try:
                        if not img.exists():
                            tmp=img.with_suffix('.part')
                            baixar(item['thumbnail_url'],tmp,16_000_000)
                            with Image.open(tmp) as test:test.verify()
                            tmp.replace(img)
                    except Exception:continue
                    usados.add(sid)
                    lista.append(dict(letra='ABCDEF'[len(lista)],id=sid,banco=banco,previa=img,origem=item.get('url') or item.get('details_url') or banco+' '+sid,titulo=item.get('title','')))
            if lista:opcoes[s['id']]=lista
            else:ruins[s['id']]='nenhum candidato utilizável nos bancos'
        if not opcoes:
            e.invalidar(key)
            return ruins
        rigor='É a última rodada: escolha a opção que melhor serve à fala e só deixe vazio se todas contradisserem a fala ou a época.' if n==2 else 'Se nenhuma transmitir a fala, deixe a letra vazia e diga o que buscar.'
        pedido=[dict(id=s['id'],frase=s.get('frase'),visual=s['visual'],opcoes={o['letra']:o['banco']+' · '+o['titulo'] for o in opcoes[s['id']]}) for s in lote if s['id'] in opcoes]
        res=e.ask('escolha'+key,f'As folhas mostram as opções reais dos bancos, com "Cena número - letra" acima de cada imagem. Para cada cena escolha a letra da imagem que melhor conta a fala, com beleza, luz e época coerentes. O visual é uma direção, não uma lista de exigências: a opção serve quando transmite a mesma ação ou consequência. Cada imagem já mostra o corte final. A marca (em pé) indica original vertical: aceite somente em registro de época, quando a ação continua legível nesse corte e não há opção horizontal boa. Nunca escolha cartela ou tela de texto, imagem escura demais ou irreconhecível. Evite fundo verde e pose de propaganda, e mantenha continuidade entre cenas vizinhas. {rigor} Cenas: {pedido}. JSON {{"cenas":[{{"id":1,"letra":"A","motivo":"..."}}]}}',folhas(e,key,opcoes))
        escolhas={int(x['id']):x for x in res['cenas']}
        for s in lote:
            if s['id'] not in opcoes:continue
            escolha=escolhas.get(s['id'],{})
            letra=str(escolha.get('letra') or '').strip().upper()[:1]
            o=next((o for o in opcoes[s['id']] if o['letra']==letra),None)
            if o:
                e.excluidos.add(o['id'])
                s.update(ativo=o['id'],origem=o['origem'],observacao=escolha.get('motivo',''),fonte=o['banco']+'_'+s['fonte'].split('_')[1])
            elif s['fonte'].endswith('_foto') and sum(t['fonte']==s['fonte'] for t in e.sc)>1:
                s.update(fonte='ia_chatgpt',prompt=s['visual'])
            else:
                ruins[s['id']]='imagens não servem: '+str(escolha.get('motivo',''))[:200]
                continue
            # As aceitas ficam guardadas mesmo se outra cena falhar.
            save(e.dir/f"selecionado-{s['id']}.json",s)
        if ruins:
            e.invalidar(key)
            e.invalidar('escolha'+key)
        return ruins
    except Exception as ex:
        e.invalidar(key)
        e.invalidar('escolha'+key)
        raise RuntimeError(f"Cenas {[s['id'] for s in lote]} · pesquisa interrompida · {str(ex)[:220]}") from ex

def gerar(e,s):
    key='ia%03d'%s['id']
    path=e.dir/'midia'/(key+'.png')
    if not path.exists():
        prompt=s.get('prompt') or s['visual']
        src=e.c/key/'imagem.png'
        if not src.exists():
            e.gpt(key,'$imagegen Generate exactly one detailed 16:9 horizontal cinematic photograph for an imagined documentary reenactment. Save the resulting PNG as imagem.png in the current working folder. Only the built-in ChatGPT image tool, no stock or drawings. Natural light, tactile details, clear midtones. No text, logos, invented documents, caption or border. '+prompt,tools=True,seconds=1200)
        if not src.exists():raise ValueError(f"Imagem ChatGPT ausente na cena {s['id']}")
        with Image.open(src) as img:img.verify()
        shutil.copyfile(src,path)
    s.update(arquivo=path.relative_to(e.w).as_posix(),origem='ChatGPT · reconstituição',ativo=e.dir.name+'-'+key)

def ler_links(e,key):
    urls={}
    for op,args,res in eventos(e,key):
        if op=='download_stock_item':urls[str(args.get('item_uuid'))]=res.get('download_url')
        if op=='get_download_url':
            urls[str(args.get('stockItemId'))]=next((res[f][n] for n in ('_1080p','_2160p','_720p') for f in ('MP4','MOV') if n in res.get(f,{})),None) or res.get('JPG') or res.get('PNG')
    return urls

def links(e,lote):
    import hashlib
    urls={}
    for log in sorted(e.c.glob('licencas-*.jsonl'),key=lambda p:p.stat().st_mtime):
        if time.time()-log.stat().st_mtime>600:continue
        for sid,url in ler_links(e,log.stem).items():
            if not url or not footage.ID.fullmatch(sid):continue
            erro=e.c/('expirou-'+sid)
            if not erro.exists() or erro.stat().st_mtime<log.stat().st_mtime:urls[sid]=url
    pedidos=[]
    for s in lote:
        sid=s['ativo']
        if sid in urls or footage.na_biblioteca(sid) or any(x.suffix in footage.EXTS and x.stat().st_size for x in (e.w/'licenciados').glob(sid+'.*')):continue
        pedidos.append('Storyblocks get_download_url stockItemId '+sid+' contentClass '+('videos' if s['fonte'].endswith('_video') else 'images') if sid.isdigit() else 'Envato download_stock_item item_uuid '+sid)
    if not pedidos:return urls
    for banco in ('Envato','Storyblocks'):
        itens=[x for x in pedidos if x.startswith(banco)]
        if not itens:continue
        key='licencas-'+hashlib.sha256(str(itens).encode()).hexdigest()[:16]+'-'+str(time.time_ns())
        e.gpt(key,'Projeto '+e.p.name+'. Licencie uma vez cada item desta lista via MCP. Sem shell, sem copiar links. Responda OK ou banco e erro. '+str(itens),tools=True,seconds=900,baixar_storyblocks=banco=='Storyblocks')
        urls.update(ler_links(e,key))
    return urls

def reduzir(src,dest):
    """Originais gigantes viram MP4 de até 2560 px, com folga para o zoom em 1080p. Mesma duração e mesmos quadros por segundo."""
    import subprocess as sp
    r=sp.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(src),'-map','0:v:0','-an','-vf',"scale='min(2560,iw)':-2,format=yuv420p",
              '-c:v','libx264','-preset','veryfast','-crf','15',str(dest)],capture_output=True,timeout=3600,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
    if r.returncode or not dest.is_file() or not dest.stat().st_size:
        return src
    return dest

def licenciar(e,s,urls):
    sid=s['ativo']
    base=e.w/'licenciados'
    base.mkdir(exist_ok=True)
    arq=next((x for x in base.glob(sid+'.*') if x.suffix in footage.EXTS and x.stat().st_size),None)
    if not arq:
        original=footage.na_biblioteca(sid)
        if original:
            arq=base/(sid+original.suffix.lower())
            shutil.copyfile(original,arq)
        else:
            video=s['fonte'].endswith('_video')
            with tempfile.TemporaryDirectory(dir=base) as td:
                tmp=Path(td)/'original'
                url=urls.get(sid)
                if not url:raise RuntimeError(('Storyblocks' if sid.isdigit() else 'Envato')+' não devolveu o arquivo licenciado')
                for tentativa in range(3):
                    try:
                        baixar(url,tmp,15_000_000_000)
                        break
                    except Exception as ex:
                        if tentativa<2:
                            time.sleep(5)
                            continue
                        (e.c/('expirou-'+sid)).touch()
                        raise RuntimeError('Download interrompido ou link expirado. Confira a conexão e continue. '+str(ex)[:80]) from ex
                ext=Path(urlsplit(url).path).suffix.lower()
                allowed=('.mp4','.mov','.webm','.m4v') if video else ('.jpg','.jpeg','.png','.webp')
                if zipfile.is_zipfile(tmp):
                    with zipfile.ZipFile(tmp) as z:
                        item=max((x for x in z.infolist() if x.filename.lower().endswith(allowed)),key=lambda x:x.file_size)
                        if item.file_size>15_000_000_000:raise ValueError('Arquivo grande demais')
                        ext=Path(item.filename).suffix.lower()
                        tmp=Path(td)/'extraido'
                        with z.open(item) as src,tmp.open('wb') as out:shutil.copyfileobj(src,out)
                if video and tmp.stat().st_size>300_000_000:
                    tmp=reduzir(tmp,Path(td)/'reduzido.mp4')
                    ext='.mp4'
                arq=base/(sid+(ext if ext in allowed else allowed[0]))
                tmp.replace(arq)
    s['arquivo']=arq.relative_to(e.w).as_posix()
    if s['fonte'].endswith('_video') and 'offset' not in s:
        s['offset']=inicio_certo(arq,e.c/('previa-'+sid+'.jpg'),s['fim']-s['inicio'])

def inicio_certo(video,previa,dur):
    """Acha no clipe o trecho da imagem escolhida, para o corte mostrar a mesma ação."""
    import subprocess as sp
    import numpy as np
    if not previa.is_file():return 0
    r=sp.run(['ffmpeg','-nostdin','-v','error','-i',str(video),'-an','-vf','fps=2,scale=64:36,format=gray','-f','rawvideo','-'],capture_output=True,timeout=900,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
    q=np.frombuffer(r.stdout,np.uint8)
    q=q[:len(q)//2304*2304].reshape(-1,2304).astype(float)
    if len(q)<2:return 0
    with Image.open(previa) as im:alvo=np.array(im.convert('L').resize((64,36)),float).ravel()
    norma=lambda a:(a-a.mean(-1,keepdims=True))/(a.std(-1,keepdims=True)+1)
    notas=(norma(q)*norma(alvo)).mean(1)
    if notas.max()<.6:return 0
    return round(max(0,float(notas.argmax())/2-dur/2),2)

def trechos(e,cenas):
    """O ChatGPT olha os quadros de cada clipe e marca onde a ação da fala acontece."""
    import subprocess as sp
    from PIL import ImageDraw,ImageFont
    try:fonte=ImageFont.truetype('arialbd.ttf',26)
    except OSError:fonte=ImageFont.load_default()
    falta=[s for s in cenas if s['fonte'].endswith('_video') and not s.get('trecho_visto')]
    for p in range(0,len(falta),7):
        grupo=falta[p:p+7]
        key='trechos-'+hashlib.sha256(str([(s['id'],s['ativo']) for s in grupo]).encode()).hexdigest()[:12]
        tela=Image.new('RGB',(320*8,215*len(grupo)),'white')
        d=ImageDraw.Draw(tela)
        duracao={}
        for y,s in enumerate(grupo):
            arq=e.w/s['arquivo']
            total=float(sp.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(arq)],capture_output=True,text=True,timeout=60).stdout)
            duracao[s['id']]=total
            for x in range(8):
                t=total*(x+.5)/8
                q=e.c/'quadro.jpg'
                q.unlink(missing_ok=True)
                sp.run(['ffmpeg','-nostdin','-v','error','-y','-ss',f'{t:.2f}','-i',str(arq),'-frames:v','1','-vf','scale=316:178:force_original_aspect_ratio=increase,crop=316:178',str(q)],timeout=120,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
                if q.is_file():
                    with Image.open(q) as im:tela.paste(im.convert('RGB'),(320*x,215*y+34))
                d.text((320*x+6,215*y+3),f"Cena {s['id']} - {t:.1f}s",fill='black',font=fonte)
        folha=e.c/(key+'.jpg')
        tela.save(folha,quality=88)
        dados=[dict(id=s['id'],fala=s.get('frase'),duracao_na_tela=round(s['fim']-s['inicio'],1),duracao_do_clipe=round(duracao[s['id']],1)) for s in grupo]
        r=e.ask(key,f'Cada linha mostra oito quadros de um clipe com o segundo de cada um. Para cada cena indique em "inicio" o segundo em que o corte deve começar para a ação da fala acontecer dentro da duração na tela. Uma queda precisa mostrar a queda, uma entrega precisa mostrar a entrega. Fuja de letreiros, telas pretas e troca de plano dentro do trecho. Cenas {dados}. JSON {{"cenas":[{{"id":1,"inicio":0.0}}]}}',[folha])
        achados={int(x['id']):x.get('inicio') for x in r['cenas']}
        for s in grupo:
            v=achados.get(s['id'])
            if isinstance(v,(int,float)):s['offset']=round(min(max(0,v),max(0,duracao[s['id']]-(s['fim']-s['inicio'])-.15)),2)
            s['trecho_visto']=True
            save(e.dir/f"material-{s['id']}.json",s)

def preparar(e):
    (e.dir/'midia').mkdir(exist_ok=True)
    pendentes=[]
    for s in e.sc:
        cache=e.dir/f"material-{s['id']}.json"
        if cache.exists():
            item=read(cache)
            if (e.w/item['arquivo']).is_file() and digest(e.w/item['arquivo'])==item['sha256']:
                s.update(item)
                e.excluidos.add(s['ativo'])
                continue
        pendentes.append(s)
    def concluir(s):
        s['sha256']=digest(e.w/s['arquivo'])
        e.excluidos.add(s['ativo'])
        save(e.dir/f"material-{s['id']}.json",s)
    for s in pendentes:
        if s['fonte']!='foto_historica':continue
        troca=e.dir/f"troca-{s['id']}.json"
        if not troca.exists():
            try:
                historica(e,s)
                concluir(s)
                continue
            except SemFoto as ex:
                e.aviso(f"Cena {s['id']} · sem foto histórica livre ({ex}). Usando imagem de arquivo do Storyblocks.")
                save(troca,dict(fonte='storyblocks_video',visual=f"Filmagem de arquivo autêntica da época, nunca encenação moderna, que sirva à fala: {s.get('frase') or ''}. Tema: {s['busca']}. Serve outra ação ou personagem do mesmo assunto e época."))
        s.update(read(troca))
    for lote in blocos([s for s in pendentes if s['fonte'].startswith(('envato_', 'storyblocks_'))]):
        novos=[]
        for s in lote:
            sel=e.dir/f"selecionado-{s['id']}.json"
            if sel.exists():
                s.update(read(sel))
                if s.get('ativo'):e.excluidos.add(s['ativo'])
            else:novos.append(s)
        if novos:
            pesquisa(e,novos)
            for s in novos:save(e.dir/f"selecionado-{s['id']}.json",s)
        banco=[s for s in lote if s['fonte']!='ia_chatgpt']
        try:
            urls=links(e,banco)
            for s in banco:
                licenciar(e,s,urls)
                concluir(s)
        except Exception as ex:raise RuntimeError(f"Licenças cenas {[x['id'] for x in banco]} · {s['fonte']} cena {s['id']} · {ex}") from ex
    for s in pendentes:
        if s['fonte']!='ia_chatgpt':continue
        gerar(e,s)
        concluir(s)
    trechos(e,e.sc)
    save(e.dir/'selecao.json',e.sc)

class SemFoto(Exception):
    pass

def acervo(busca):
    """Wikimedia Commons: começa pela busca completa e vai simplificando. Respeita a espera pedida pelo site."""
    termos=[x for x in busca.split() if not any(c.isdigit() for c in x)]
    buscas=list(dict.fromkeys(x for x in (busca,' '.join(termos),' '.join(termos[:2]),' '.join(termos[-2:])) if x))
    vistos=set()
    for q in buscas:
        for tentativa in range(4):
            r=requests.get('https://commons.wikimedia.org/w/api.php',params=dict(action='query',format='json',generator='search',gsrnamespace=6,gsrsearch=q+' filetype:bitmap',gsrlimit=50,prop='imageinfo',iiprop='url|size|extmetadata',iiurlwidth=640),headers={'User-Agent':'OctopusCanal4/1.0 (local documentary editor)'},timeout=40)
            espera=str(r.headers.get('retry-after') or '')
            dados=r.json() if r.status_code==200 else {'error':r.status_code}
            if 'error' not in dados:break
            time.sleep(min(60,max(int(espera) if espera.isdigit() else 0,5*(tentativa+1))))
        else:continue
        for page in dados.get('query',{}).get('pages',{}).values():
            if page['pageid'] in vistos or not page.get('imageinfo'):continue
            vistos.add(page['pageid'])
            yield page

def historica(e,s):
    from PIL import ImageOps
    import numpy as np
    key='arquivo-%03d'%s['id']
    pasta=e.dir/'midia'
    try:
        opcoes=[]
        imagens=[]
        for page in acervo(s['busca']):
            info=page['imageinfo'][0]
            lic=info['extmetadata'].get('LicenseShortName',{}).get('value','').lower()
            if lic not in ('public domain','cc0') or info['width']<1600 or info['height']<900 or info['width']<info['height']:continue
            if 'commons-'+str(page['pageid']) in e.excluidos:continue
            if any(urlsplit(info[k]).hostname!='upload.wikimedia.org' for k in ('url','thumburl')):continue
            img=pasta/(key+'-'+str(page['pageid'])+'.jpg')
            baixar(info['thumburl'],img,6_000_000)
            imagens.append(img)
            opcoes.append((page['title'],page['pageid'],info,lic))
            if len(opcoes)==5:break
        if not opcoes:raise ValueError('Sem foto de domínio público com resolução suficiente')
        escolha=e.ask(key,'Selecione registro histórico autêntico, nítido e compatível com a fala '+s['frase']+' e plano '+s['visual']+'. Arquivos '+str([x[0] for x in opcoes])+'. JSON {"indice":0} começando em 0 ou -1 se nenhuma.',imagens)
        idx=escolha['indice']
        if not 0<=idx<len(opcoes):raise ValueError('Nenhuma foto adequada')
        titulo,id_,info,lic=opcoes[idx]
        f=pasta/(key+'.png')
        raw=f.with_suffix('.original')
        baixar(info['url'],raw,80_000_000)
        with Image.open(raw) as img:
            foto=ImageOps.fit(img.convert('RGB'),(1920,1080),method=Image.Resampling.LANCZOS)
            foto.save(f)
        a=np.array(foto.resize((960,540)).convert('L'),dtype=float)
        nitidez=float((4*a[1:-1,1:-1]-a[2:,1:-1]-a[:-2,1:-1]-a[1:-1,2:]-a[1:-1,:-2]).var())
        if nitidez<45:raise ValueError('Foto pouco nítida')
        pontos=e.ask(key+'-camada','Contorne com precisão uma pessoa ou objeto de primeiro plano para paralaxe discreta. Coordenadas 1920x1080. Polígono de 12 a 100 vértices em ordem. JSON {"contorno":[[x,y]]}',[f])['contorno']
        if not 12<=len(pontos)<=100 or not all(0<=x<=1920 and 0<=y<=1080 for x,y in pontos):raise ValueError('Contorno inválido')
        s.update(ativo='commons-'+str(id_),arquivo=f.relative_to(e.w).as_posix(),origem=info['descriptionurl'],titulo=titulo,licenca=lic,nitidez=nitidez,contorno=pontos)
    except Exception as ex:
        e.invalidar(key)
        e.invalidar(key+'-camada')
        if isinstance(ex,(ValueError,OSError)):raise SemFoto(str(ex)[:120]) from ex
        raise RuntimeError(f"Cena {s['id']} · foto histórica · {ex}") from ex
