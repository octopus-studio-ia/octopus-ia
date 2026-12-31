"""Escolha de footage (Envato + Storyblocks).

A IA busca nos dois bancos, escolhe 1 por cena e o plano ja sai pronto para baixar (escolher), sem parar para o Dono.
So o que esta no plano pode ser licenciado (liberado, usado pelo hook do economia.py) e cada arquivo e baixado uma vez
so: fica guardado em biblioteca-footage e e reaproveitado nos outros videos (da_biblioteca / guardar).
"""
import json, os, re, shutil, time
from pathlib import Path

ROOT = Path.home() / 'octopus-ia'
# Biblioteca no disco D (decisao do Dono): guarda tudo para reaproveitar sem ocupar o C.
# O video recebe uma COPIA (hardlink nao atravessa discos); ao apagar o video, a copia do C some e o D continua.
_BIB_D = Path(r'D:\octopus-ia\biblioteca-footage')
BIB = _BIB_D if Path('D:/').exists() else ROOT / 'biblioteca-footage'
UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
ID = re.compile(rf'(?:\d+|{UUID})\Z')
EXTS = ('.mp4', '.mov', '.webm', '.m4v', '.jpg', '.jpeg', '.png', '.webp', '.mp3', '.wav')
MAX_POR_BANCO = 3


def _ler(p, padrao):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return padrao


def _gravar(p, dados):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(dados if isinstance(dados, str) else json.dumps(dados, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, p)


def banco(sid):
    return 'storyblocks' if str(sid).isdigit() else 'envato'


def _achar(pasta, inicio):
    return next((x for x in sorted(Path(pasta).glob(inicio + '.*')) if x.suffix.lower() in EXTS and x.stat().st_size), None)


def destino(pasta, n, sid, tipo):
    """(pasta, nome sem extensao) do arquivo dentro da pasta do video."""
    env = banco(sid) == 'envato'
    if tipo == 'm':                  # musica (so canais com "musica_banco"; sempre da Envato)
        return Path(pasta) / '07-envato' / 'musicas', f'M{n:03d}_{sid}'
    d = Path(pasta) / ('07-envato' if env else '07-storyblocks')
    if tipo == 'f':
        d = d / 'fotos'
    return d, ('E' if env else 'S') + ('F' if tipo == 'f' else '') + f'{n:03d}_{sid}'


def no_video(pasta, n, sid, tipo):
    return _achar(*destino(pasta, n, sid, tipo))


def na_biblioteca(sid):
    return _achar(BIB / banco(sid), str(sid))


def _ligar(origem, alvo):
    alvo.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(origem, alvo)          # mesmo arquivo nos dois lugares, sem gastar disco
    except OSError:
        shutil.copy2(origem, alvo)


def da_biblioteca(pasta, n, sid, tipo):
    """Traz da biblioteca para o video. True se o arquivo ja esta (ou ficou) na pasta do video."""
    if no_video(pasta, n, sid, tipo):
        return True
    f = na_biblioteca(sid)
    if not f:
        return False
    d, nome = destino(pasta, n, sid, tipo)
    _ligar(f, d / (nome + f.suffix.lower()))
    return True


def guardar(pasta, n, sid, tipo):
    f = no_video(pasta, n, sid, tipo)
    if f and not na_biblioteca(sid):
        _ligar(f, BIB / banco(sid) / (str(sid) + f.suffix.lower()))


# ------------------------------------------------------------------ escolha da IA -> plano de download
def _p_aprov(pasta):
    return Path(pasta) / '_app' / 'footage_aprovado.json'


def aprovados(pasta):
    return _ler(_p_aprov(pasta), {'itens': []})['itens']


def orientacao(r):
    """'horizontal', 'vertical' ou '' (a busca nao informou)."""
    a = r.get('aspect_ratio')
    if isinstance(a, (int, float)) and a > 0:
        return 'horizontal' if a >= 1.3 else 'vertical'      # quadrado tambem nao serve para tela cheia
    o = str(r.get('orientation') or '').lower()
    return '' if not o else 'horizontal' if o == 'horizontal' else 'vertical'


def _opcao(w, sid):
    r = _ler(Path(w) / '.sb_local' / (sid + '.json'), None)
    if r is None:
        raise ValueError(f'{sid} nao veio de nenhuma busca deste video')
    return {'id': sid, 'banco': banco(sid), 'titulo': r.get('title', ''), 'orientacao': orientacao(r)}


def musica_banco(pasta):
    """So os canais com "musica_banco" no canais.json baixam musica da Envato pelo mesmo plano (tipo m)."""
    canal = _ler(Path(pasta) / '_app' / 'estado.json', {}).get('canal', 'canal1')
    return any(c.get('id') == canal and c.get('musica_banco') for c in _ler(ROOT / 'app' / 'canais.json', []))


def aceita_vertical(pasta):
    """So os canais com "aceita_vertical" no canais.json (clipe de celular vai dentro de moldura)."""
    canal = _ler(Path(pasta) / '_app' / 'estado.json', {}).get('canal', 'canal1')
    return any(c.get('id') == canal and c.get('aceita_vertical') for c in _ler(ROOT / 'app' / 'canais.json', []))


# ------------------------------------------------------------------ canal que nunca repete material entre videos
# So os canais com "sem_reuso" no canais.json.
# app/usados/<canal>.json = {pasta do video: {"banco": [ids], "gif": [ids], "link": [enderecos], "ideia": [frases]}}
def _usados(pasta):
    canal = _ler(Path(pasta) / '_app' / 'estado.json', {}).get('canal', 'canal1')
    if not any(c.get('id') == canal and c.get('sem_reuso') for c in _ler(ROOT / 'app' / 'canais.json', [])):
        return None, {}
    p = ROOT / 'app' / 'usados' / (canal + '.json')
    return p, _ler(p, {})


def de_outro_video(pasta, tipo='banco'):
    """{item: video} do que os OUTROS videos do canal ja usaram. Vazio nos canais sem a regra."""
    return {x: v for v, d in _usados(pasta)[1].items() if v != Path(pasta).name for x in d.get(tipo, ())}


def registrar(pasta, tipo, itens):
    """Guarda o que este video usa (troca a lista anterior dele)."""
    p, d = _usados(pasta)
    if p:
        d.setdefault(Path(pasta).name, {})[tipo] = sorted(set(itens))
        _gravar(p, d)


def escolher(w):
    """Le _work/footage_cenas.tsv: cena, tempo, tipo (v/f), frase, id sugerido, ids separados por virgula."""
    w = Path(w)
    pasta = w.parent
    cenas, erros, vistas, sugeridos = [], [], set(), {}
    ja = {i['cena']: i['id'] for i in aprovados(pasta)}
    usados = set(ja.values())
    fora = de_outro_video(pasta)
    for num, linha in enumerate((w / 'footage_cenas.tsv').read_text(encoding='utf-8-sig').splitlines(), 1):
        if not linha.strip():
            continue
        c = [x.strip() for x in linha.split('\t')]
        try:
            if len(c) != 6:
                raise ValueError('precisa de 6 colunas')
            cena, tempo, tipo, frase, sug, ids = c
            ids = list(dict.fromkeys(i.strip() for i in ids.split(',') if i.strip()))
            if not re.fullmatch(r'[A-Za-z0-9_-]+', cena) or cena in vistas:
                raise ValueError('nome de cena invalido ou repetido')
            if cena in ja:
                raise ValueError('cena ja esta no plano: tirar da lista')
            if tipo not in ('v', 'f') and not (tipo == 'm' and musica_banco(pasta)):
                raise ValueError('tipo e v ou f')
            if any(not ID.match(i) for i in ids):
                raise ValueError('id invalido')
            if sug not in ids:
                raise ValueError('a sugestao precisa estar entre os ids')
            if sug in sugeridos or sug in usados:
                raise ValueError('sugestao repetida (ja usada em ' + sugeridos.get(sug, 'outra cena') + ')')
            if sug in fora:
                raise ValueError(f'{sug} ja foi usado no video "{fora[sug]}": neste canal nada repete, escolher outro')
            ops = [_opcao(w, i) for i in ids if i not in usados and i not in fora]
            if tipo == 'v' and not aceita_vertical(pasta):
                ruins = [o['id'] for o in ops if o['orientacao'] == 'vertical']
                if sug in ruins:
                    raise ValueError('o video sugerido e vertical: escolher um horizontal')
                ops = [o for o in ops if o['id'] not in ruins]
            for b in ('envato', 'storyblocks'):
                if sum(o['banco'] == b for o in ops) > MAX_POR_BANCO:
                    raise ValueError(f'no maximo {MAX_POR_BANCO} opcoes de {b}')
            vistas.add(cena)
            sugeridos[sug] = cena
            cenas.append({'cena': cena, 'tempo': tempo, 'tipo': tipo, 'frase': frase, 'sugestao': sug, 'opcoes': ops})
        except ValueError as e:
            erros.append(f'linha {num}: {e}')
    if erros or not cenas:
        raise ValueError('Corrigir o footage_cenas.tsv:\n' + '\n'.join(erros or ['lista vazia']))
    tem = {b: sum(any(o['banco'] == b for o in c['opcoes']) for c in cenas) for b in ('envato', 'storyblocks')}
    n = _planejar(pasta, cenas)
    return f"Plano gravado no dl_order.tsv: {n} itens. Cenas com opcao da Envato: {tem['envato']}, do Storyblocks: {tem['storyblocks']}. Siga direto para o download."


def _gravar_plano(pasta, itens):
    _gravar(_p_aprov(pasta), {'itens': itens})
    _gravar(Path(pasta) / '_work' / 'dl_order.tsv',
            ''.join(f"{i['n']}\t{i['id']}\t{i['tipo']}\t{' '.join(i['titulo'].split())}\n" for i in itens))
    registrar(pasta, 'banco', [i['id'] for i in itens])


def _planejar(pasta, cenas):
    """Junta ao plano de download a sugestao de cada cena. Devolve quantos itens novos entraram."""
    itens = aprovados(pasta)
    usados = {i['id'] for i in itens}
    n = max([i['n'] for i in itens], default=0)
    novos = []
    for c in cenas:
        sid = c['sugestao']
        o = next(o for o in c['opcoes'] if o['id'] == sid)
        usados.add(sid)
        n += 1
        novos.append({'n': n, 'cena': c['cena'], 'id': sid, 'tipo': c['tipo'], 'titulo': o['titulo'],
                      'alternativas': [{'id': x['id'], 'titulo': x['titulo']} for x in c['opcoes'] if x['banco'] == 'storyblocks']})
    for i in novos:                      # reserva: se a Envato falhar, a melhor do Storyblocks da mesma cena
        alt = i.pop('alternativas')
        if banco(i['id']) == 'envato':
            r = next((x for x in alt if x['id'] not in usados), None)
            if r:
                usados.add(r['id'])
                i['reserva'] = r
    _gravar_plano(pasta, itens + novos)
    return len(novos)


def usar_reserva(w):
    """A Envato falhou: troca os itens dela que ainda nao tem arquivo pela opcao do Storyblocks da mesma cena."""
    pasta = Path(w).parent
    itens, trocas, sem = aprovados(pasta), 0, []
    for i in itens:
        if banco(i['id']) == 'envato' and not da_biblioteca(pasta, i['n'], i['id'], i['tipo']):
            r = i.pop('reserva', None)
            if r:
                i.update(id=r['id'], titulo=r['titulo'])
                trocas += 1
            else:
                sem.append(i['cena'])
    _gravar_plano(pasta, [i for i in itens if i['cena'] not in sem])      # sem reserva: a cena volta para a escolha
    return f'Trocados pelo Storyblocks: {trocas}.' + (' Sem opcao do Storyblocks (buscar e rodar escolher): ' + ' '.join(sem) if sem else '')


def liberado(pasta, sid):
    """Motivo para NAO licenciar agora, ou '' se pode."""
    i = next((x for x in aprovados(pasta) if x['id'] == sid), None)
    if not i:
        return 'Este item nao esta no plano do video. Ponha a cena no footage_cenas.tsv e rode a operacao escolher antes.'
    if da_biblioteca(pasta, i['n'], sid, i['tipo']):
        return 'Este arquivo ja foi baixado e ja esta na pasta do video. Nao licenciar de novo.'
    u = Path(pasta) / '_work' / '.sb_local' / (sid + '.url')
    if u.exists() and time.time() - u.stat().st_mtime < validade(sid):
        return 'O link deste item ja esta salvo. Rode a operacao baixar antes de pedir outro.'
    return ''


def validade(sid):
    return 1800 if banco(sid) == 'storyblocks' else 900      # o link da Envato dura menos
