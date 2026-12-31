"""
octopus.ia - buscador de imagens abertas
Fontes: Wikimedia Commons, NASA, Met Museum, Art Institute of Chicago,
Openverse, Library of Congress e Smithsonian (precisa chave). Videos: Archive.org e Wikimedia.

So entram imagens liberadas para uso comercial (canal monetizado):
dominio publico, CC0, CC BY e CC BY-SA. Nada de NC (nao comercial) ou ND.
"""

import json
import os
import re
import time
import html
from urllib.parse import quote

import requests

PASTA = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(PASTA, "config.json")
UA = "octopus.ia/1.0 (buscador pessoal de imagens abertas; contato: veja o README)"
TIMEOUT = 20

# met e artic ficam fora da busca padrao (Met: API respondeu 410; Art Institute: 403).
# Continuam disponiveis se pedidos pelo nome em fontes_escolhidas.
TODAS = ["wikimedia", "nasa", "openverse", "smithsonian"]


def _config():
    if os.path.exists(CONFIG):
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _get(url, params=None):
    espera = 45 if "openverse" in url else TIMEOUT
    for tentativa in range(3):
        r = requests.get(url, params=params, headers={"User-Agent": UA}, timeout=espera)
        if r.status_code == 429 and tentativa < 2:  # muitas buscas seguidas: espera e tenta de novo
            time.sleep(3 * (tentativa + 1))
            continue
        r.raise_for_status()
        return r.json()


def _limpa(txt):
    if not txt:
        return ""
    txt = re.sub(r"<[^>]+>", "", str(txt))
    return html.unescape(txt).strip()[:150]


def _licenca_ok(lic):
    """Aceita so o que pode em canal monetizado."""
    l = (lic or "").lower()
    if "nc" in re.split(r"[\s\-_/]+", l) or "non-commercial" in l or "noncommercial" in l:
        return False
    if "nd" in re.split(r"[\s\-_/]+", l) or "no deriv" in l:
        return False
    bons = ["public domain", "pd", "cc0", "cc by", "cc-by", "by-sa", "by 2", "by 3", "by 4", "no restrictions"]
    return any(b in l for b in bons)


def _item(fonte, id_, titulo, autor, licenca, preview, original, pagina, credito_obrigatorio):
    return {
        "id": f"{fonte}:{id_}",
        "fonte": fonte,
        "titulo": _limpa(titulo),
        "autor": _limpa(autor) or "desconhecido",
        "licenca": licenca,
        "credito_obrigatorio": credito_obrigatorio,
        "preview": preview,
        "original": original,
        "pagina": pagina,
    }


# ---------------- Wikimedia Commons (universidades, cientistas, historia, lugares)
def wikimedia(consulta, n):
    d = _get("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"{consulta} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": n * 2,
        "prop": "imageinfo", "iiprop": "url|extmetadata|size", "iiurlwidth": 1920,
    })
    out = []
    paginas = sorted(d.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    for p in paginas:
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if not _licenca_ok(lic):
            continue
        if ii.get("width", 0) < 800:
            continue
        pd = "public domain" in lic.lower() or "cc0" in lic.lower()
        out.append(_item(
            "wikimedia", p["pageid"],
            meta.get("ObjectName", {}).get("value") or p["title"].replace("File:", ""),
            meta.get("Artist", {}).get("value", ""), lic,
            (ii.get("thumburl") or ii.get("url", "")).replace("/1920px-", "/500px-"), ii.get("thumburl", ii.get("url")),
            ii.get("descriptionurl", ""), not pd,
        ))
        if len(out) >= n:
            break
    return out


# ---------------- NASA (espaco, Terra, ciencia) - dominio publico
def nasa(consulta, n):
    d = _get("https://images-api.nasa.gov/search", {"q": consulta, "media_type": "image", "page_size": n})
    out = []
    for it in d.get("collection", {}).get("items", [])[:n]:
        dat = it["data"][0]
        nid = dat["nasa_id"]
        base = f"https://images-assets.nasa.gov/image/{quote(nid)}/{quote(nid)}"
        # o endereco que a propria NASA devolve ja vem codificado do jeito certo
        previa = (it.get("links") or [{}])[0].get("href", "")
        out.append(_item(
            "nasa", nid, dat.get("title"), dat.get("photographer") or dat.get("center") or "NASA",
            "Public domain (NASA)", previa or base + "~thumb.jpg",
            re.sub(r"~[a-z]+\.jpg$", "~large.jpg", previa) if previa else base + "~large.jpg",
            f"https://images.nasa.gov/details/{quote(nid)}", False,
        ))
    return out


# ---------------- Met Museum (arte antiga, Egito, pinturas antigas) - so dominio publico
def met(consulta, n):
    d = _get("https://collectionapi.metmuseum.org/public/collection/v1/search",
             {"hasImages": "true", "q": consulta})
    out = []
    for oid in (d.get("objectIDs") or [])[: n * 4]:
        try:
            o = _get(f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}")
        except Exception:
            continue
        if not o.get("isPublicDomain") or not o.get("primaryImage"):
            continue
        out.append(_item(
            "met", oid, o.get("title"), o.get("artistDisplayName") or o.get("culture"),
            "Public domain (CC0, The Met)", o.get("primaryImageSmall") or o["primaryImage"],
            o["primaryImage"], o.get("objectURL", ""), False,
        ))
        if len(out) >= n:
            break
        time.sleep(0.1)
    return out


# ---------------- Art Institute of Chicago - so dominio publico
def artic(consulta, n):
    d = _get("https://api.artic.edu/api/v1/artworks/search", {
        "q": consulta, "limit": n * 2,
        "fields": "id,title,image_id,artist_display,is_public_domain",
    })
    out = []
    for o in d.get("data", []):
        if not o.get("is_public_domain") or not o.get("image_id"):
            continue
        img = f"https://www.artic.edu/iiif/2/{o['image_id']}/full"
        out.append(_item(
            "artic", o["id"], o.get("title"), o.get("artist_display"),
            "Public domain (CC0, Art Institute of Chicago)", img + "/400,/0/default.jpg",
            img + "/1686,/0/default.jpg", f"https://www.artic.edu/artworks/{o['id']}", False,
        ))
        if len(out) >= n:
            break
    return out


# ---------------- Openverse (agrega Flickr, museus etc.) - so uso comercial
def openverse(consulta, n):
    d = _get("https://api.openverse.org/v1/images/", {
        "q": consulta, "license_type": "commercial", "page_size": n, "mature": "false",
    })
    out = []
    for o in d.get("results", []):
        lic = f"CC {o.get('license', '').upper()} {o.get('license_version', '')}".strip()
        if o.get("license") in ("pdm", "cc0"):
            lic = "Public domain" if o.get("license") == "pdm" else "CC0"
        if not _licenca_ok(lic):
            continue
        out.append(_item(
            "openverse", o["id"], o.get("title"), o.get("creator"), lic,
            o.get("thumbnail") or o.get("url"), o.get("url"),
            o.get("foreign_landing_url", ""), o.get("license") not in ("pdm", "cc0"),
        ))
    return out


# ---------------- Smithsonian Open Access (precisa chave gratis do api.data.gov)
def smithsonian(consulta, n):
    chave = _config().get("smithsonian_key")
    if not chave:
        return []
    d = _get("https://api.si.edu/openaccess/api/v1.0/search",
             {"q": f"{consulta} AND online_media_type:Images", "rows": n * 3, "api_key": chave})
    out = []
    for r in d.get("response", {}).get("rows", []):
        c = r.get("content", {})
        midias = c.get("descriptiveNonRepeating", {}).get("online_media", {}).get("media", [])
        for m in midias:
            if m.get("usage", {}).get("access") != "CC0" or m.get("type") != "Images":
                continue
            out.append(_item(
                "smithsonian", r.get("id"), r.get("title"),
                c.get("descriptiveNonRepeating", {}).get("data_source"), "CC0 (Smithsonian)",
                m.get("thumbnail") or m.get("content"), m.get("content"),
                c.get("descriptiveNonRepeating", {}).get("record_link", ""), False,
            ))
            break
        if len(out) >= n:
            break
    return out


# ---------------- Library of Congress (fotos historicas dos EUA: cidades antigas, fabricas, ruas de epoca)
def loc(consulta, n):
    d = _get("https://www.loc.gov/photos/", {"q": consulta, "fo": "json", "c": max(10, n * 3), "fa": "online-format:image"})
    out = []
    for r in d.get("results", []):
        if r.get("access_restricted"):
            continue
        it = r.get("item") or {}
        direitos = " ".join(str(x) for x in (r.get("rights_advisory") or it.get("rights_advisory") or r.get("rights") or it.get("rights") or []) if x)
        dl = direitos.lower()
        if not ("no known restriction" in dl or "public domain" in dl or "no known copyright" in dl):
            continue
        imgs = [u for u in (r.get("image_url") or []) if isinstance(u, str)]
        if not imgs:
            continue
        grande = imgs[-1].split("#")[0]
        if grande.startswith("//"):
            grande = "https:" + grande
        prev = imgs[0].split("#")[0]
        if prev.startswith("//"):
            prev = "https:" + prev
        out.append(_item("loc", (r.get("id") or "").rstrip("/").split("/")[-1], r.get("title"),
                         ", ".join(r.get("contributor") or []) if isinstance(r.get("contributor"), list) else r.get("contributor"),
                         "Public domain (no known restrictions)", prev, grande, r.get("url") or r.get("id", ""), False))
        if len(out) >= n:
            break
    return out


FUNCOES = {
    "wikimedia": wikimedia, "nasa": nasa, "met": met, "artic": artic,
    "openverse": openverse, "smithsonian": smithsonian, "loc": loc,
}


# ---------------- VIDEOS de acervo
def _video_item(fonte, id_, titulo, autor, licenca, previa, original, pagina, duracao, largura):
    it = _item(fonte, id_, titulo, autor, licenca, previa, original, pagina, False)
    it["id"] = f"{fonte}-video:{id_}"
    it["tipo"] = "video"
    it["duracao_seg"] = duracao
    it["largura"] = largura
    return it


# ---------------- ACERVOS DE VIDEO HISTORICO (dominio publico): Archive.org e Wikimedia Commons
# Filmes antigos costumam ser longos: o item traz duracao_seg do filme inteiro e o download aceita
# "trecho": [inicio_seg, fim_seg] para baixar so a parte que interessa (sem baixar o filme todo).
def _archive_arquivo(ident):
    d = _get(f"https://archive.org/metadata/{ident}")
    fs = d.get("files") or []
    def bom(f):
        n = (f.get("name") or "").lower()
        return n.endswith(".mp4") and "ia.mp4" not in n
    cands = [f for f in fs if bom(f)]
    if not cands:
        return None, 0, 0
    pref = ["h.264 hd", "h.264", "mpeg4", "512kb mpeg4"]
    cands.sort(key=lambda f: next((i for i, p in enumerate(pref) if p == (f.get("format") or "").lower()), 9))
    f = cands[0]
    try:
        dur = float(f.get("length") or 0)
    except ValueError:
        p = str(f.get("length")).split(":")
        dur = sum(float(x) * 60 ** i for i, x in enumerate(reversed(p))) if p else 0
    return f"https://archive.org/download/{ident}/{quote(f['name'])}", dur, int(f.get("width") or 0)


def archive_videos(consulta, n):
    q = (f"({consulta}) AND mediatype:movies AND "
         "(licenseurl:*publicdomain* OR licenseurl:*zero* OR collection:prelinger)")
    params = [("q", q), ("rows", str(max(8, n * 3))), ("output", "json"), ("sort[]", "downloads desc")]
    for c in ("identifier", "title", "licenseurl", "year", "collection"):
        params.append(("fl[]", c))
    d = _get("https://archive.org/advancedsearch.php", params)
    out = []
    for r in (d.get("response") or {}).get("docs", []):
        lic = str(r.get("licenseurl") or "")
        cols = r.get("collection") or []
        cols = cols if isinstance(cols, list) else [cols]
        if lic and not _licenca_ok(lic.replace("publicdomain", "public domain").replace("/zero/", " cc0 ")
                                   .replace("/by/", " cc by ").replace("/by-sa/", " cc by-sa ")):
            continue
        if not lic and "prelinger" not in cols:
            continue
        try:
            url, dur, larg = _archive_arquivo(r["identifier"])
        except Exception:
            continue
        if not url:
            continue
        titulo = r.get("title") or r["identifier"]
        if isinstance(titulo, list):
            titulo = titulo[0]
        ano = r.get("year")
        out.append(_video_item("archive", r["identifier"], f"{titulo} ({ano})" if ano else titulo,
                               "Prelinger Archives" if "prelinger" in cols else "Internet Archive",
                               "Public domain" if (not lic or "publicdomain" in lic or "zero" in lic) else lic,
                               f"https://archive.org/services/img/{r['identifier']}", url,
                               f"https://archive.org/details/{r['identifier']}", round(dur), larg))
        if len(out) >= n:
            break
    return out


def wikimedia_videos(consulta, n):
    d = _get("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"{consulta} filemime:video", "gsrlimit": max(10, n * 3),
        "prop": "imageinfo", "iiprop": "url|extmetadata|mediatype|size", "iiurlwidth": 640})
    out = []
    for p in ((d.get("query") or {}).get("pages") or {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not _licenca_ok(lic):
            continue
        cc_by = "by" in lic.lower() and "public" not in lic.lower() and "cc0" not in lic.lower()
        it = _video_item("wikimedia", p.get("pageid"), (p.get("title") or "").replace("File:", ""),
                         (meta.get("Artist") or {}).get("value"), lic, ii.get("thumburl"), ii.get("url"),
                         ii.get("descriptionurl", ""), round(float(ii.get("duration") or 0)), ii.get("width"))
        it["credito_obrigatorio"] = cc_by
        out.append(it)
        if len(out) >= n:
            break
    return out


FUNCOES_VIDEO = {"archive": archive_videos, "wikimedia": wikimedia_videos}


def buscar_videos(consulta, fontes=None, por_fonte=6):
    fontes = fontes or list(FUNCOES_VIDEO)
    itens, erros = [], {}
    for f in fontes:
        try:
            itens += FUNCOES_VIDEO[f](consulta, por_fonte)
        except Exception as e:
            erros[f] = str(e)[:120]
    return itens, erros


def baixar_video(item, pasta_destino, nome):
    os.makedirs(pasta_destino, exist_ok=True)
    caminho = os.path.join(pasta_destino, f"{nome}.mp4")
    trecho = item.get("trecho")
    original = item["original"]
    if trecho or not original.lower().split("?")[0].endswith(".mp4"):
        # filme longo (Archive.org) ou webm (Wikimedia): o ffmpeg pega so o trecho e entrega em mp4
        import subprocess
        ini, fim = (trecho or [0, min(60, item.get("duracao_seg") or 60)])[:2]
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(ini), "-i", original, "-t", str(max(1, fim - ini)),
               "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", caminho]
        subprocess.run(cmd, check=True, timeout=600)
    else:
        r = requests.get(original, headers={"User-Agent": UA}, timeout=120, stream=True)
        r.raise_for_status()
        with open(caminho, "wb") as f:
            for bloco in r.iter_content(1 << 16):
                f.write(bloco)
    with open(os.path.join(pasta_destino, "creditos.txt"), "a", encoding="utf-8") as f:
        f.write(f"{nome}.mp4 | {item['titulo']} | {item['autor']} | {item['licenca']} | {item['pagina']}"
                + (" | CREDITO OBRIGATORIO" if item.get("credito_obrigatorio") else "") + "\n")
    return caminho


def buscar(consulta, fontes=None, por_fonte=4):
    """Busca em varias fontes. Retorna (itens, erros)."""
    fontes = fontes or TODAS
    itens, erros = [], {}
    for f in fontes:
        try:
            itens += FUNCOES[f](consulta, por_fonte)
        except Exception as e:
            erros[f] = str(e)[:120]
    return itens, erros


def _ext(url):
    m = re.search(r"\.(jpe?g|png|webp|tiff?)(?:$|\?)", url.lower())
    return "." + (m.group(1).replace("jpeg", "jpg") if m else "jpg")


def _slug(txt):
    txt = re.sub(r"[^\w\s-]", "", txt.lower())
    return re.sub(r"[\s_-]+", "-", txt).strip("-")[:40] or "img"


def baixar(item, pasta_destino, prefixo=""):
    """Baixa a imagem para pasta_destino e registra o credito em creditos.txt."""
    os.makedirs(pasta_destino, exist_ok=True)
    nome = f"{prefixo}{item['fonte']}_{_slug(item['titulo'])}{_ext(item['original'])}"
    caminho = os.path.join(pasta_destino, nome)
    urls = [item["original"]]
    if item["fonte"] == "nasa":
        urls.append(item["original"].replace("~large", "~orig"))
    ultimo_erro = None
    for u in urls:
        try:
            r = requests.get(u, headers={"User-Agent": UA}, timeout=60, stream=True)
            r.raise_for_status()
            with open(caminho, "wb") as f:
                for bloco in r.iter_content(65536):
                    f.write(bloco)
            break
        except Exception as e:
            ultimo_erro = e
    else:
        raise RuntimeError(f"nao baixou {item['id']}: {ultimo_erro}")

    linha = f"{nome} | {item['titulo']} | {item['autor']} | {item['licenca']} | {item['pagina']}\n"
    with open(os.path.join(pasta_destino, "creditos.txt"), "a", encoding="utf-8") as f:
        f.write(linha)
    return caminho


def creditos_para_descricao(pasta_destino):
    """Monta o bloco de creditos para colar na descricao (so o que exige credito)."""
    arq = os.path.join(pasta_destino, "creditos.txt")
    if not os.path.exists(arq):
        return ""
    linhas = []
    for l in open(arq, encoding="utf-8"):
        partes = [p.strip() for p in l.split("|")]
        if len(partes) < 5:
            continue
        _, titulo, autor, lic, pag = partes
        if any(k in lic.lower() for k in ["public domain", "cc0"]):
            continue
        linhas.append(f"- \"{titulo}\" by {autor}, {lic} ({pag})")
    if not linhas:
        return ""
    return "Image credits:\n" + "\n".join(sorted(set(linhas)))


# ================================================================ SONS (Openverse)
# Efeitos sonoros com licenca comercial (Freesound, Wikimedia etc. via Openverse).
# Para o Canal Um: sons curtos e suaves (whoosh leve, pop, papel, clique).

def openverse_sons(consulta, n=10, duracao_max_seg=10):
    d = _get("https://api.openverse.org/v1/audio/", {
        "q": consulta, "license_type": "commercial", "page_size": min(40, n * 3), "mature": "false",
    })
    out = []
    for o in d.get("results", []):
        lic = f"CC {o.get('license', '').upper()} {o.get('license_version', '')}".strip()
        if o.get("license") in ("pdm", "cc0"):
            lic = "Public domain" if o.get("license") == "pdm" else "CC0"
        if not _licenca_ok(lic) or not o.get("url"):
            continue
        dur = (o.get("duration") or 0) / 1000
        if duracao_max_seg and dur and dur > duracao_max_seg:
            continue
        out.append({
            "id": f"som:{o['id']}",
            "fonte": "openverse-" + str(o.get("source") or o.get("provider") or "audio"),
            "titulo": _limpa(o.get("title")),
            "autor": _limpa(o.get("creator")) or "desconhecido",
            "licenca": lic,
            "credito_obrigatorio": o.get("license") not in ("pdm", "cc0"),
            "duracao_seg": round(dur, 1) if dur else None,
            "formato": o.get("filetype") or "",
            "tags": [t.get("name") for t in (o.get("tags") or [])][:8],
            "original": o["url"],
            "pagina": o.get("foreign_landing_url", ""),
        })
        if len(out) >= n:
            break
    return out


def baixar_som(item, pasta_destino, nome=None):
    """Baixa o som e anota o credito em creditos.txt da pasta."""
    os.makedirs(pasta_destino, exist_ok=True)
    m = re.search(r"\.(mp3|wav|ogg|flac|m4a|aiff?)(?:$|\?)", item["original"].lower())
    ext = "." + (m.group(1) if m else (item.get("formato") or "mp3"))
    base = _slug(nome) if nome else _slug(item["titulo"])
    caminho = os.path.join(pasta_destino, base + ext)
    n = 2
    while os.path.exists(caminho):
        caminho = os.path.join(pasta_destino, f"{base}_{n}{ext}"); n += 1
    r = requests.get(item["original"], headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    open(caminho, "wb").write(r.content)
    linha = f"{os.path.basename(caminho)} | {item['titulo']} | {item['autor']} | {item['licenca']} | {item['pagina']}\n"
    with open(os.path.join(pasta_destino, "creditos.txt"), "a", encoding="utf-8") as f:
        f.write(linha)
    return caminho
