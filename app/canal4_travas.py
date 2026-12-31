"""Conferência independente dos modelos. Lê o MP4 em fluxo, sem salvar imagens."""
from collections import Counter
from fractions import Fraction
from pathlib import Path
import json, subprocess, hashlib, sys
import numpy as np

FPS=60
OBRIGATORIAS=('envato_video','storyblocks_video','envato_foto','storyblocks_foto','ia_chatgpt')
ACERVO={'foto_historica','banco_video','google_aberto'}

def fontes(cenas,fortes=None,previa=False,arquivos=None):
    erros=[]
    vistos={}
    acervo=[]
    cont=Counter()
    anterior=0
    for i,s in enumerate(cenas,1):
        nome=f'Cena {i}'
        ini,fim=round(s['inicio']*FPS),round(s['fim']*FPS)
        if ini!=anterior or fim<=ini: erros.append(f'{nome} · tempo inválido ou lacuna')
        anterior=fim
        fs=s.get('fonte',[])
        fs=set(fs if isinstance(fs,list) else [fs])
        if not fs or fs-set(OBRIGATORIAS)-ACERVO: erros.append(f'{nome} · fonte desconhecida')
        if len(fs)!=1:erros.append(nome+' · indique uma fonte única')
        if fs & ACERVO:
            acervo.append(i)
            if arquivos is not None and ('foto_historica' not in fs or not s.get('contorno') or s.get('nitidez',0)<45):
                erros.append(nome+' · foto histórica sem nitidez ou camadas')
        cont.update(fs)
        ativo=s.get('ativo') or s.get('arquivo')
        if arquivos is not None:
            p=(Path(arquivos)/s.get('arquivo','')).resolve()
            if not p.is_relative_to(Path(arquivos).resolve()) or not p.is_file() or not p.stat().st_size:
                erros.append(f'{nome} · arquivo ausente')
            elif s.get('sha256')!=digest(p):
                erros.append(f'{nome} · arquivo diferente do selecionado')
            if not s.get('origem') or not s.get('ativo'): erros.append(f'{nome} · origem não comprovada')
        if any(f.endswith('_video') for f in fs):
            for a in filter(None,[ativo,s.get('sha256')]):
                if a in vistos and vistos[a]!=i:
                    erros.append(f'{nome} · clipe repetido da cena {vistos[a]}')
                    break
                vistos[a]=i
        if s.get('motivo_pausa') and not str(s['motivo_pausa']).strip():
            erros.append(f'{nome} · pausa sem justificativa')
    for k in OBRIGATORIAS:
        if not cont[k]: erros.append('Falta '+k)
    videos=cont['envato_video']+cont['storyblocks_video']
    if 2*videos<len(cenas):
        erros.append(f'Menos de 50% de vídeos da Envato e Storyblocks · {videos} de {len(cenas)}, precisa de {(len(cenas)+1)//2}')
    if len(acervo)*3>len(cenas):
        erros.append(f'Acervo acima de 1/3 · {len(acervo)}/{len(cenas)} · cenas '+', '.join(map(str,acervo)))
    if fortes is not None:
        if not (len(fortes)==1 if previa else 6<=len(fortes)<=8):
            erros.append('Esperado 1 momento no minuto inicial' if previa else 'Esperados 6 a 8 momentos fortes')
        limite=0
        for n,m in enumerate(fortes,1):
            a,b=m['primeira'],m['ultima']
            if not limite<a<b<=len(cenas):
                erros.append(f'Momento {n} · cenas {a}–{b} inválidas ou sobrepostas')
                continue
            d=round(60*(cenas[b-1]['fim']-cenas[a-1]['inicio']))
            if not 480<=d<=1200: erros.append(f'Momento {n} · cenas {a}–{b} fora de 8 a 20 s')
            limite=b
    return erros

def digest(p):
    with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def medir(s,i,quadros):
    erros=[]
    escuro=vazio=parado=pior=negro=plano=0
    ant=None
    repetidos=Counter()
    for n,f in enumerate(quadros):
        media=f.mean()
        escuro=escuro+1 if media<31 else 0
        negro=max(negro,escuro)
        vazio=vazio+1 if f.std()<3.2 else 0
        plano=max(plano,vazio)
        if ant is not None:
            d=np.abs(f-ant).mean()
            parado=parado+1 if d<.10 else 0
            pior=max(pior,parado)
            if d<.035:repetidos[n//60]+=1
        ant=f
    if plano>=3:erros.append('tela vazia')
    if negro>=24:erros.append('escura demais')
    if pior>=90 and not s.get('motivo_pausa'): erros.append('imagem parada sem motivo')
    if (pior>=12 or max(repetidos.values(),default=0)>6) and not (s.get('motivo_pausa') and pior>=90):
        erros.append('travada ou quadros repetidos')
    return [f'Cena {i} ({s["inicio"]:.2f}s) · {r}' for r in erros]

def video(p,cenas):
    cmd=['ffprobe','-v','error','-show_entries','stream=codec_type,avg_frame_rate,width,height','-of','json',str(p)]
    streams=json.loads(subprocess.check_output(cmd,timeout=45))['streams']
    v=next((x for x in streams if x['codec_type']=='video'),{})
    falhas=[]
    if not any(x['codec_type']=='audio' for x in streams):falhas.append('Sem áudio')
    if v.get('width')!=1920 or v.get('height')!=1080:falhas.append('Resolução diferente de 1920 × 1080')
    if Fraction(v.get('avg_frame_rate','0'))!=60:falhas.append('Taxa diferente de 60 fps')
    tam=160*90
    with subprocess.Popen(['ffmpeg','-nostdin','-xerror','-v','error','-i',str(p),'-an','-vf','scale=160:90,format=gray','-fps_mode','passthrough','-f','rawvideo','-'],stdout=subprocess.PIPE) as pr:
        try:
            for i,s in enumerate(cenas,1):
                qtd=round(60*s['fim'])-round(60*s['inicio'])
                def frames():
                    for _ in range(qtd):
                        raw=pr.stdout.read(tam)
                        if len(raw)!=tam:raise ValueError(f'Cena {i} · faltam quadros')
                        yield np.frombuffer(raw,np.uint8).astype(np.int16)
                falhas+=medir(s,i,frames())
            if pr.stdout.read(1):falhas.append('Quadros após a última cena')
        finally:
            pr.stdout.close()
            if pr.wait(timeout=30):falhas.append('Falha ao decodificar o vídeo')
    return falhas

def exigir(erros):
    if erros:raise ValueError(' | '.join(erros))

if __name__=='__main__':
    cenas=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
    erros=fontes(cenas)+video(sys.argv[2],cenas)
    print(json.dumps(dict(resultado='RECUSADO' if erros else 'APROVADO',erros=erros),ensure_ascii=False,indent=2))
    sys.exit(bool(erros))
