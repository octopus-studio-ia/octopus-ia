"""Montagem local. Composições locais do Astra com conferência antes do render."""
from pathlib import Path
import json, math, shutil, subprocess as sp
from PIL import Image
import documentario as hf
import canal4_travas as qa

KIT=hf.KIT

def executar(cmd,cwd,limite=1800):
    return hf.run(cmd,cwd,limite)

def ff(cwd,*opts):
    return executar(['ffmpeg','-nostdin','-v','error','-y',*opts],cwd,5400)

def frame(src,t):
    import io
    data=sp.check_output(['ffmpeg','-v','error','-ss',str(max(t,0)),'-i',str(src),'-frames:v','1','-vf','scale=448:252','-f','image2pipe','-vcodec','png','-'],timeout=60)
    with Image.open(io.BytesIO(data)) as im:return im.convert('RGB')

def folha(pares,dest,colunas=3):
    # Uma única folha, sem títulos ou comentários para o avaliador.
    out=Image.new('RGB',(448*colunas,252*math.ceil(len(pares)/colunas)))
    for i,(src,t) in enumerate(pares):out.paste(frame(src,t),(448*(i%colunas),252*(i//colunas)))
    out.save(dest,quality=88)
    return dest

def folha_final(e,master,total):
    cenas=total['cenas']
    n=min(24,len(cenas))
    escolhidas=[cenas[round(i*(len(cenas)-1)/max(1,n-1))] for i in range(n)]
    return folha([(master,(x['inicio']+x['fim'])/2) for x in escolhidas],e.dir/'revisao-final.jpg',4)

def tratamento(s):
    return ('' if s.get('presente') is True else ',hue=s=0.12,eq=contrast=1.04:brightness=0.01,colorbalance=rm=0.045:bm=-0.055:rh=0.035:bh=-0.07')+',noise=alls=3:allf=u'

def camadas(src,contorno,tmp,qtd,s):
    import numpy as np
    from scipy.ndimage import distance_transform_edt
    from PIL import ImageDraw,ImageFilter
    img=Image.open(src).convert('RGB')
    mask=Image.new('L',img.size)
    ImageDraw.Draw(mask).polygon([tuple(x) for x in contorno],fill=255)
    if not .015<np.asarray(mask).mean()/255<.8:raise ValueError(f"Cena {s['id']} · máscara de profundidade inválida")
    fundo=tmp.with_suffix('.fundo.png')
    frente=tmp.with_suffix('.frente.png')
    y,x=distance_transform_edt(np.asarray(mask.filter(ImageFilter.MaxFilter(5)))>0,return_distances=False,return_indices=True)
    Image.fromarray(np.asarray(img)[y,x]).save(fundo)
    img.putalpha(mask.filter(ImageFilter.GaussianBlur(1.1)))
    img.save(frente)
    # Preencher só a borda revelada. Câmera lateral com velocidades diferentes.
    graph=f"[0:v]scale=4032:2268[bg];[1:v]scale=4032:2268,format=rgba[fg];[bg][fg]overlay=x='-12+24*n/{qtd}':y=0:format=rgb,crop=3840:2160:x='96-40*n/{qtd}':y=54,scale=1920:1080"+tratamento(s)+",format=yuv420p"
    ff(tmp.parent,'-loop','1','-framerate','60','-i',fundo,'-loop','1','-framerate','60','-i',frente,'-filter_complex',graph,'-frames:v',str(qtd),'-c:v','libx264','-crf','16','-preset','fast',tmp)

def plano_limpo(e,s,extra=0):
    qtd=round(s['fim']*60)-round(s['inicio']*60)+extra
    src=e.w/s['arquivo']
    dest=e.dir/f"plano{s['id']:04}-{qtd}.mp4"
    if dest.exists():return dest
    tmp=dest.with_suffix('.part.mp4')
    video=s['fonte'].endswith('_video')
    dur=qtd/60
    if s['fonte']=='foto_historica':
        camadas(src,s['contorno'],tmp,qtd,s)
        tmp.replace(dest)
        return dest
    if video:
        probe=json.loads(executar(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate:format=duration','-of','json',src],e.dir))
        length=float(probe['format']['duration'])
        from fractions import Fraction
        fps=float(Fraction(probe['streams'][0]['avg_frame_rate']))
        speed=min(1,(length-.12)/dur)
        if speed<.6:raise ValueError(f"Cena {s['id']} · clipe curto demais para {dur:.1f} s")
        off=min(max(length-speed*dur-.12,0),max(0,float(s.get('offset',0))))
        inp=['-ss',str(off),'-i',src]
        filtro='scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,'
        filtro+=f'setpts=(PTS-STARTPTS)/{speed},'
        filtro+=('fps=60' if fps*speed>=59 else 'minterpolate=fps=60:mi_mode=mci:mc_mode=aobmc:me_mode=bilat:vsbmc=1')
    else:
        inp=['-i',src]
        z=f'1.12-0.11*on/{qtd}' if s['id']%2 else f'1.01+0.11*on/{qtd}'
        foco=float(s.get('foco_x',.5))
        filtro="scale=5760:3240:force_original_aspect_ratio=increase,crop=5760:3240,setsar=1,"
        filtro+=f"zoompan=z='{z}':x='(iw-iw/zoom)*{foco}':y='(ih-ih/zoom)*.5':d={qtd}:s=1920x1080:fps=60"
    ff(e.dir,*inp,'-an','-vf',filtro+tratamento(s)+',format=yuv420p','-frames:v',str(qtd),'-c:v','libx264','-preset','fast','-crf','16','-r','60',tmp)
    frames=int(executar(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=nb_frames','-of','csv=p=0',tmp],e.dir))
    if frames!=qtd:raise ValueError(f"Cena {s['id']} · {frames} de {qtd} quadros")
    tmp.replace(dest)
    return dest

def ponto(a):
    if not isinstance(a,list) or len(a)!=2:raise ValueError('Ponto inválido')
    return [numero(n,0,m) for n,m in zip(a,[1920,1080])]

def numero(n,a,b):
    n=float(n)
    if not a<=n<=b:raise ValueError(f'Valor {n} fora da faixa {a} a {b}')
    return n

def cena_html(nome,sc,plano):
    dados=[]
    tags=[]
    inicio=sc[0]['inicio']
    if len(plano['planos'])!=len(sc):raise ValueError('Número incorreto de planos')
    for i,(s,a) in enumerate(zip(sc,plano['planos'])):
        start=round(s['inicio']-inicio,6)
        dur=round(s['fim']-s['inicio']+(.6 if i<len(sc)-1 else 0),6)
        shape=a.get('passagem','iris')
        if shape not in ('folha','porta','iris','objeto'):raise ValueError('Passagem desconhecida')
        forma=[ponto(p) for p in a.get('forma',[])[:36]]
        if shape=='objeto' and len(forma)<3:raise ValueError('Desenhe o contorno do objeto')
        dados.append(dict(start=start,duration=dur,foco=ponto(a['foco']),de=numero(a['de'],1,1.65),para=numero(a['para'],1,1.65),
                          origem=ponto(a['origem']),tempo=numero(a.get('tempo',.55),.25,.58),passagem=shape,forma=forma,
                          traco=[ponto(p) for p in a.get('traco',[])[:60]],marca=numero(a.get('marca',start),0,20)))
        tags.append(f'<div class="plane" id="p{i}" data-layout-allow-overlap><video id="v{i}" class="clip" data-start="{start}" data-duration="{dur}" data-track-index="{i}" src="assets/v{i}.mp4" muted playsinline></video></div>')
    return (KIT/'momento.html').read_text(encoding='utf8').replace('@D@',str(round(sc[-1]['fim']-inicio,6))).replace('@NAME@',nome).replace('@LAYERS@','\n'.join(tags)).replace('@PLAN@',json.dumps(dados,allow_nan=False))

class FalhaServico(RuntimeError):
    """O ChatGPT não respondeu. Pausar para continuar depois, sem usar o plano B."""

CONSERTOS=2

def escrever(e,chave,pedido,imagens,testar,rotulo):
    """Pede a cena e testa. Se falhar, devolve o erro ao modelo para até dois consertos."""
    atual,k=pedido,chave
    for n in range(CONSERTOS+1):
        obj={}
        try:
            try:obj=e.ask(k,atual,imagens,alto=True)
            except (RuntimeError,OSError) as ex:raise FalhaServico(str(ex)) from ex
            if not isinstance(obj.get('html'),str):raise ValueError('Falta o campo html com o código integral')
            testar(obj)
            if k!=chave:hf.save(e.c/(chave+'.json'),obj)
            return obj
        except FalhaServico:raise
        except Exception as ex:
            e.invalidar(k)
            if n==CONSERTOS:raise
            e.aviso(f'{rotulo} · erro técnico, conserto {n+1} de {CONSERTOS}: {str(ex)[:160]}')
            atual=pedido+f"""
O código abaixo falhou no teste automático. Conserte a causa e mantenha a ideia, sem simplificar a cena. Devolva o JSON com o html integral.
ERRO: {str(ex)[:2500]}
CÓDIGO: {obj.get('html','') if isinstance(obj,dict) else ''}"""
            k=f'{chave}-conserto{n+1}'

def momento(e,i,m,tentativa,ajuste):
    sc=e.sc[m['primeira']-1:m['ultima']]
    nome=f'm{e.dir.name.replace("-","")}_{i}_{tentativa}'
    pasta=e.w/'hf'/nome
    assets=pasta/'assets'
    assets.mkdir(exist_ok=True,parents=True)
    out=e.w/'hf/out'/(nome+'.mp4')
    dur=sc[-1]['fim']-sc[0]['inicio']
    pares=[]
    for j,s in enumerate(sc):
        arq=assets/f'v{j}.mp4'
        if not arq.exists():shutil.copyfile(plano_limpo(e,s,36 if j<len(sc)-1 else 0),arq)
        pares.extend([(arq,.06),(arq,s['fim']-s['inicio']-.1)])
    antes=folha(pares,e.dir/(nome+'-materiais.jpg'),2)
    voz=[(round(w['s']-sc[0]['inicio'],2),w['w']) for w in e.words if sc[0]['inicio']<=w['s']<sc[-1]['fim']]
    anterior=hf.read(e.c/f'{nome[:-1]}{tentativa-1}.json') if tentativa and (e.c/f'{nome[:-1]}{tentativa-1}.json').exists() else {}
    passagens=[s['inicio']-sc[0]['inicio'] for s in sc[1:]]
    instantes=sorted(set(round(x,4) for x in [.12,dur-.12]+[t+k/60 for t in passagens for k in (-1,0,1,12,25,34)] if 0<=x<dur))
    def fluidez():
        # Verificar só esta versão. Tentativas antigas ficam preservadas.
        executar([hf.PY,'-c','import confere_fluidez as c,sys; from pathlib import Path; erros=c.grafico(Path(sys.argv[1]))[1]; sys.exit(", ".join(erros) if erros else 0)',out],KIT)
    def renderizar():
        rep=hf.graphic(e.w,e.ctx[2],dict(op='render',nome=nome))
        try:fluidez()
        except Exception:
            # Não deixar um render reprovado ser reaproveitado ao continuar.
            if out.exists():
                import time
                out.rename(out.with_suffix(f'.reprovado-{time.time_ns()}.mp4'))
            raise
        return rep
    try:
        shutil.copyfile(KIT/'gsap.min.js',assets/'gsap.min.js')
        if not out.exists():
            try:
                import os
                font=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/BOD_CB.TTF'
                if font.exists():shutil.copyfile(font,assets/'titulo.ttf')
                ref=hf.ROOT/'amostras-modelos/canal4-referencia.jpg'
                materiais=[(f'assets/v{k}.mp4',round(s['inicio']-sc[0]['inicio'],6),round(s['fim']-s['inicio']+(.6 if k<len(sc)-1 else 0),6)) for k,s in enumerate(sc)]
                pedido=f"""Escreva a cena HyperFrames completa em HTML, CSS, SVG e JS GSAP. {e.guia}
Imagem 1 é a referência, imagem 2 são os materiais início/fim. Ideia {m}, conceito {e.plan['conceito']}, outras ideias a diferenciar {e.plan['fortes']}. Voz {voz}, sugestões {e.tips}. Corrigir {ajuste}. Versão anterior {anterior}. {'Simplifique radicalmente.' if tentativa==3 else ''}
Construa ação física com camadas, oclusão, perspectiva e profundidade, documento ou 3D conforme a fala. Proibido só zoom e transição. Sem mapa pois não há base cartográfica neste pacote. Vídeos já tratados, preenchem 1920x1080. Use TODOS com class="clip" muted playsinline id único data-track-index crescente e exatamente estes src, data-start e data-duration: {materiais}. Há 0.6s de sobreposição para atravessar uma forma. Use só assets/gsap.min.js e opcionalmente @font-face assets/titulo.ttf. Sem rede, timers, aleatoriedade ou controle do playback. Raiz data-composition-id="{nome}" data-width="1920" data-height="1080" data-start="0" data-duration="{dur:.6f}" data-fps="60". Registre window.__timelines={{"{nome}":tl}} com gsap.timeline({{paused:true}}) de duração exata. Responda JSON com ideia e html integral."""
                def aplicar(obj):
                    html=obj['html']
                    if nome not in html or '__timelines' not in html or any(a not in html for a,_,_ in materiais):
                        raise ValueError('Composição incompleta')
                    (pasta/'index.html').write_text(html,encoding='utf8')
                    hf.graphic(e.w,e.ctx[2],dict(op='conferir',nome=nome))
                rotulo=f'Momento {i}'
                r=escrever(e,nome,pedido,[ref,antes],aplicar,rotulo)
                fotos=[]
                for t in sorted(set([.12,round(dur-.12,4)]+[round(t+.28,4) for t in passagens])):
                    f=hf.graphic(e.w,e.ctx[2],dict(op='quadro',nome=nome,tempo=t))
                    fotos.append(e.w/f['arquivos'][0])
                report={}
                def finalizar(obj):
                    aplicar(obj)
                    report.update(renderizar())
                try:
                    final=escrever(e,nome+'-revisao',pedido+' Quadros seguintes em ordem antes de renderizar. Confira encaixes, passagens, tipografia e oclusões. Corrija o código e devolva JSON integral. Original: '+r['html'],[ref,antes,*fotos],finalizar,rotulo+' · revisão')
                except FalhaServico:raise
                except Exception as falha:
                    # A primeira versão já passou na conferência e vale mais que o modelo de zoom.
                    e.aviso(f'{rotulo} · revisão não passou, usando a primeira versão: {str(falha)[:160]}')
                    finalizar(r)
                    final=r
                hf.save(e.c/(nome+'.json'),final)
            except FalhaServico:raise
            except Exception as falha:
                e.aviso(f'Momento {i} · plano B momento.html após {CONSERTOS} consertos: {str(falha)[:240]}')
                e.invalidar(nome)
                design=e.ask(nome,f"""Crie um único momento documental original. {e.guia}
        Conceito: {e.plan['conceito']}. Ideia do diretor: {m}. Sugestões para considerar: {e.tips}.
        Materiais em ordem, dois quadros por plano (início e fim). Cada plano começa nos segundos locais {[round(x['inicio']-sc[0]['inicio'],3) for x in sc]}. Voz local {voz}.
        Dê uma ação legível e consequência ao objeto real. Mude a profundidade aproximando o primeiro plano antes de atravessar o objeto. Escolha a forma já presente NA IMAGEM ANTERIOR que revela o plano novo. Câmera e passagens devem levar o olhar de um foco ao outro. Coordenadas em 1920x1080. Um item por plano, sem texto inventado. Foco é o centro da aproximação, de e para entre 1 e 1.65. Origem é o ponto no plano anterior de onde nasce a passagem. Escolha passagem iris, porta, folha ou objeto (polígono ao redor da origem, no mínimo 3 vértices em forma). Tempo de .25 a .58. Traço opcional sobre objeto estável, começa na palavra em marca. Sem desfoque, cartões, carimbos ou cortes internos secos.
        Versão anterior {anterior}. Correção: {ajuste}. {'Substitua a ideia por outra mais simples.' if tentativa==3 else ''}
        Formato {{"ideia":"...","planos":[{{"foco":[960,540],"de":1,"para":1.15,"origem":[960,540],"passagem":"iris","tempo":0.5,"forma":[],"traco":[],"marca":0}}]}}""",[antes],alto=True)
                html=cena_html(nome,sc,design)
                (pasta/'index.html').write_text(html,encoding='utf8')
                report=renderizar()
            hf.save(e.dir/(nome+'-check.json'),report)
        else:fluidez()
        tempos=sorted(set(instantes+[.08,dur-.1]+[round((s['inicio']+s['fim'])/2-sc[0]['inicio'],3) for s in sc]+[s['inicio']-sc[0]['inicio']+.3 for s in sc[1:]]))
        return {'render':out,'folha':folha([(out,t) for t in tempos],e.dir/(nome+'.jpg'))}
    except FalhaServico as ex:
        # O que já ficou pronto continua guardado para o botão Continuar.
        raise RuntimeError(f'Momento {i}: ChatGPT indisponível. {ex}') from ex
    except Exception as ex:
        e.invalidar(nome)
        e.invalidar(nome+'-revisao')
        if out.exists():
            import time
            out.rename(out.with_suffix(f'.reprovado-{time.time_ns()}.mp4'))
        raise RuntimeError(f'Momento {i}, cenas {m["primeira"]}–{m["ultima"]}: {ex}') from ex

def ambiente_local(tipo,arquivo):
    import wave,numpy as np
    from scipy.signal import butter,sosfilt
    t=np.arange(48000*(5 if tipo=='rua' else 1))/48000
    rng=np.random.default_rng(7)
    def ruido(a,b):
        return sosfilt(butter(3,[a,b],btype='bandpass',fs=48000,output='sos'),rng.normal(size=len(t)))
    if tipo=='rua':
        som=(ruido(70,560)+.08*ruido(700,3200))*(.5+np.exp(-((t-2.4)/1.1)**2))
    elif tipo=='moedas':
        som=np.zeros_like(t)
        for i,d in enumerate((.09,.24,.31,.56)):
            u=np.maximum(0,t-d)
            som+=np.exp(-19*u)*sum(np.sin(6.283185*f*u*(1+.04*i)) for f in (2510,4765,6350))
    else:
        som=ruido(330,1100)*np.exp(-((t-.16)/.04)**2)+ruido(45,180)*np.exp(-((t-.39)/.09)**2)*4
    with wave.open(str(arquivo),'wb') as w:
        w.setparams((1,2,48000,0,'NONE',''))
        w.writeframes((som*22000/max(abs(som))).astype('<i2').tobytes())

def legendar(e,base):
    """Grava no trecho o modelo de legenda escolhido no Octopus. A continuacao usa o mesmo do primeiro minuto aprovado."""
    guardado=e.w/'legenda-modelo.json'
    fixo=json.loads(guardado.read_text(encoding='utf8')) if e.offset and guardado.exists() else None
    if e.offset and not fixo:return base        # primeiro minuto aprovado sem legenda: o resto segue igual
    palavras=e.dir/'palavras-legenda.json'
    palavras.write_text(json.dumps(e.words,ensure_ascii=False),encoding='utf8')
    msg=executar([hf.PY,hf.ROOT/'ferramentas/legendas-estilos/legendar.py','--projeto',e.p,'--trecho','--palavras',palavras,
        '--ass',e.dir/'legenda.ass',*(['--estilo',fixo] if fixo else [])],e.dir,600)
    if 'ATENCAO' in msg:raise ValueError('Legenda não conferiu: '+msg[-300:])
    modelo=msg.split('MODELO ',1)[1].split()[0] if 'MODELO ' in msg else ''
    if not e.offset:guardado.write_text(json.dumps(modelo),encoding='utf8')
    if not modelo:return base
    out=e.dir/'base-legenda.mp4'
    ff(e.dir,'-i',base,'-an','-vf','ass=legenda.ass:fontsdir=../legenda-fontes,fps=60,setsar=1,format=yuv420p','-c:v','libx264','-preset','fast','-crf','16','-video_track_timescale','60000',out)
    return out

def montar(e,total):
    # Esta chamada só decide a sonorização e o reenquadramento dos planos limpos.
    trilhas=[x.name for x in e.musicas]
    roteiro=[(s['id'],round(s['inicio'],2),s['frase'],s['visual']) for s in e.sc]
    mapa=e.ask('montagem',f"""Montador de Canal Quatro. Organize o som e o corte dos planos limpos. Respeite integralmente a voz e as sequências aprovadas. Duração local {e.dur}s, início global {e.offset}s. Planos: {roteiro}. Faixas {trilhas}. Indique inícios locais de blocos musicais (primeiro 0, sem lacunas). Escolha efeitos discretos só com motivação visual (rua, papel, porta, moedas, lapis ou ambiente), sincronizados ao gesto, inclua pelo menos um ambiente discreto por sequência quando houver ação. Informe até 10 ajustes de ponto focal horizontal de fotos (0 a 1). Formato {{"musicas":[{{"indice":1,"inicio":0}}],"sons":[{{"tipo":"papel","inicio":2}}],"focos":[{{"id":2,"x":0.6}}]}}""")
    try:
        for f in mapa.get('focos',[]):e.sc[int(f['id'])-1]['foco_x']=numero(f['x'],0,1)
        musicas=[]
        for x in mapa['musicas']:
            idx=int(numero(x['indice'],1,len(trilhas)))-1
            a=numero(x['inicio'],0,e.dur-.1)
            if musicas:
                if a<=musicas[-1]['inicio']:raise ValueError('Blocos musicais fora de ordem')
                musicas[-1]['fim']=min(a+3,e.dur)
            musicas.append(dict(arquivo=trilhas[idx],inicio=a,fim=e.dur))
        if musicas[0]['inicio']!=0:raise ValueError('Música deve começar em zero')
        sons=[]
        for i,x in enumerate(mapa.get('sons',[])):
            tipo=x['tipo']
            if tipo in ('rua','porta','moedas'):
                f=e.w/('canal4-'+tipo+'.wav')
                ambiente_local(tipo,f)
                sons.append(dict(arquivo=f.name,inicio=numero(x['inicio'],0,e.dur-.1),dur=5 if tipo=='rua' else 1,db=-27))
                continue
            if tipo not in ('ambiente','lapis','papel'):continue
            arquivos=sorted((hf.ROOT/'sons'/tipo).glob('*.wav'))
            if not arquivos:continue
            f=arquivos[i%len(arquivos)]
            shutil.copyfile(f,e.w/f.name)
            sons.append(dict(arquivo=f.name,inicio=numero(x['inicio'],0,e.dur-.1),dur=3 if tipo=='ambiente' else .9,db=-24))
    except Exception:
        e.invalidar('montagem')
        raise
    hf.save(e.w/'audio.json',dict(inicio=e.offset,voz=e.audio.name,musicas=musicas,sons=sons))
    (e.w/'end.txt').write_text(str(e.dur))
    for f in ('mix.py','kit_plano.py','confere_fluidez.py'):
        shutil.copyfile(KIT/f,e.w/f)
    executar([hf.PY,e.w/'mix.py'],e.w,3600)
    fortes={m['primeira']:m for m in e.plan['fortes']}
    i=1
    trechos=[]
    while i<=len(e.sc):
        if i in fortes:
            m=fortes[i]
            trecho=e.w/m['render']
            i=m['ultima']+1
        else:
            trecho=plano_limpo(e,e.sc[i-1])
            i+=1
        trechos.append(trecho)
    lista=e.dir/'trechos.txt'
    def concat(paths,out):
        lista.write_text(''.join("file '"+x.resolve().as_posix().replace("'","'\\''")+"'\n" for x in paths),encoding='utf8')
        ff(e.dir,'-f','concat','-safe','0','-i',lista,'-map','0:v','-c:v','copy','-an',out)
    # Uniformiza parâmetros H.264 e o relógio antes de concatenar.
    norm=[]
    for j,src in enumerate(trechos):
        out=e.dir/f'uniforme{j:04}.mp4'
        if not out.exists() or out.stat().st_mtime<src.stat().st_mtime:
            tmp=out.with_suffix('.tmp.mp4')
            ff(e.dir,'-i',src,'-an','-vf','fps=60,setsar=1,format=yuv420p','-c:v','libx264','-preset','fast','-crf','16','-video_track_timescale','60000',tmp)
            tmp.replace(out)
        norm.append(out)
    base=e.dir/'base.mp4'
    concat(norm,base)
    base=legendar(e,base)
    audio=e.w/'mix.wav'
    if e.offset:
        # O primeiro minuto aprovado entra sem renderizar de novo.
        joined=e.dir/'com-abertura.mp4'
        concat([e.w/'primeiro-minuto.mp4',base],joined)
        base=joined
        ff(e.dir,'-i',e.w/'primeiro-minuto.mp4','-i',audio,'-filter_complex','[0:a]atrim=duration=60,asetpts=PTS-STARTPTS[a];[a][1:a]concat=n=2:v=0:a=1[out]','-map','[out]',e.dir/'total.wav')
        audio=e.dir/'total.wav'
    candidate=e.dir/'conferencia.mp4'
    ff(e.dir,'-i',base,'-i',audio,'-map','0:v','-map','1:a','-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart',candidate)
    executar([hf.PY,e.w/'confere_fluidez.py',candidate],e.w,3600)
    return candidate
