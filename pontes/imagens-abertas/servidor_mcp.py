"""
octopus.ia - ponte MCP "imagens-abertas"
Liga o buscador de imagens abertas ao Claude Code.

Ferramentas:
  buscar_imagens   -> procura nas fontes e baixa previas pequenas para o Claude olhar
  baixar_imagens   -> baixa as escolhidas em alta para a pasta do video
  creditos_video   -> bloco de creditos para colar na descricao
"""

import json
import os
import shutil

import requests
try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as FastMCP

import fontes

PASTA = os.path.dirname(os.path.abspath(__file__))
PREVIAS = os.path.join(PASTA, "_previas")
CACHE = os.path.join(PASTA, "ultima_busca.json")

mcp = FastMCP("imagens-abertas")


def _salva_cache(itens):
    antigo = {}
    if os.path.exists(CACHE):
        try:
            antigo = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            antigo = {}
    for it in itens:
        antigo[it["id"]] = it
    # guarda so os 300 mais recentes
    chaves = list(antigo)[-300:]
    json.dump({k: antigo[k] for k in chaves}, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)


@mcp.tool()
def buscar_imagens(consulta: str, fontes_escolhidas: list[str] | None = None, por_fonte: int = 4) -> str:
    """Busca imagens livres para uso comercial (dominio publico, CC0, CC BY, CC BY-SA).

    consulta: termos em INGLES, curtos e concretos (ex.: "Cornell University campus",
              "Apollo 11 Moon", "ancient Egypt statue", "doctor examining patient").
    fontes_escolhidas: qualquer combinacao de wikimedia, nasa, met, artic, openverse, loc (Library of Congress: fotos historicas dos EUA, dominio publico),
              smithsonian. Vazio = todas.
              Dica: lugares/pessoas/universidades -> wikimedia, openverse;
              espaco/ciencia -> nasa; arte antiga/Egito -> met, artic, smithsonian.
              Fotos genericas (animais, pessoas, casa, objetos) vem da Envato e do Storyblocks, nao daqui.
    por_fonte: quantas por fonte (padrao 4).

    Retorna a lista com id, fonte, titulo, licenca e o caminho da PREVIA local.
    Abra as previas (Read) para escolher antes de baixar.
    """
    itens, erros = fontes.buscar(consulta, fontes_escolhidas, por_fonte)
    if os.path.isdir(PREVIAS):
        shutil.rmtree(PREVIAS, ignore_errors=True)
    os.makedirs(PREVIAS, exist_ok=True)
    for i, it in enumerate(itens, 1):
        try:
            r = requests.get(it["preview"], headers={"User-Agent": fontes.UA}, timeout=20)
            r.raise_for_status()
            caminho = os.path.join(PREVIAS, f"{i:02d}_{it['fonte']}.jpg")
            open(caminho, "wb").write(r.content)
            it["previa_local"] = caminho
        except Exception:
            it["previa_local"] = None
    _salva_cache(itens)
    resumo = [{k: it[k] for k in ("id", "fonte", "titulo", "autor", "licenca", "credito_obrigatorio", "previa_local")}
              for it in itens]
    return json.dumps({"consulta": consulta, "total": len(itens), "itens": resumo, "fontes_com_erro": erros},
                      ensure_ascii=False, indent=1)


@mcp.tool()
def baixar_imagens(ids: list[str], pasta_video: str, cena: int | None = None) -> str:
    """Baixa em alta as imagens escolhidas (ids vindos de buscar_imagens).

    pasta_video: pasta do video, ex.: C:/Users/VOCE/Central/videos/AAAA-MM-DD - Titulo
                 As imagens vao para <pasta_video>/06-imagens/abertas/ e o credito
                 de cada uma entra em creditos.txt na mesma pasta.
    cena: numero da cena do roteiro (vira prefixo do arquivo: cena03_...).
    """
    if not os.path.exists(CACHE):
        return "Nenhuma busca feita ainda. Use buscar_imagens primeiro."
    cache = json.load(open(CACHE, encoding="utf-8"))
    destino = os.path.join(pasta_video, "06-imagens", "abertas")
    prefixo = f"cena{cena:02d}_" if cena is not None else ""
    ok, falhas = [], {}
    for i in ids:
        it = cache.get(i)
        if not it:
            falhas[i] = "id nao encontrado na ultima busca"
            continue
        try:
            ok.append(fontes.baixar(it, destino, prefixo))
        except Exception as e:
            falhas[i] = str(e)[:150]
    return json.dumps({"baixadas": ok, "falhas": falhas, "pasta": destino}, ensure_ascii=False, indent=1)


@mcp.tool()
def creditos_video(pasta_video: str) -> str:
    """Devolve o bloco 'Image credits' para colar no fim da descricao do YouTube
    (so as imagens CC BY / CC BY-SA, que exigem credito)."""
    bloco = fontes.creditos_para_descricao(os.path.join(pasta_video, "06-imagens", "abertas"))
    return bloco or "Nenhuma imagem deste video exige credito."


@mcp.tool()
def buscar_videos_banco(consulta: str, fontes_escolhidas: list[str] | None = None, por_fonte: int = 6) -> str:
    """Busca VIDEOS de ACERVO HISTORICO (dominio publico), otimo para videos de historia:
    fabricas, ruas e cidades de epoca. Cena comum vem da Envato e do Storyblocks.

    consulta: em INGLES, curta e concreta ("old factory 1910", "city street 1900").
    fontes_escolhidas (vazio = as duas):
      archive (Archive.org / Prelinger, filmes antigos LONGOS: duracao_seg e do filme inteiro) e
      wikimedia (videos do Commons, muitos do National Archives dos EUA).
    Retorna id, fonte, titulo, duracao, largura e a PREVIA local (miniatura) para olhar antes de baixar.
    """
    itens, erros = fontes.buscar_videos(consulta, fontes_escolhidas, por_fonte)
    pasta = os.path.join(PASTA, "_previas_video")
    shutil.rmtree(pasta, ignore_errors=True)
    os.makedirs(pasta, exist_ok=True)
    for i, it in enumerate(itens, 1):
        try:
            r = requests.get(it["preview"], headers={"User-Agent": fontes.UA}, timeout=20)
            r.raise_for_status()
            caminho = os.path.join(pasta, f"{i:02d}_{it['fonte']}.jpg")
            open(caminho, "wb").write(r.content)
            it["previa_local"] = caminho
        except Exception:
            it["previa_local"] = None
    _salva_cache(itens)
    resumo = [{k: it.get(k) for k in ("id", "fonte", "titulo", "duracao_seg", "largura", "previa_local")} for it in itens]
    return json.dumps({"consulta": consulta, "total": len(itens), "videos": resumo, "fontes_com_erro": erros},
                      ensure_ascii=False, indent=1)


@mcp.tool()
def baixar_videos_banco(videos: list[dict], pasta_video: str) -> str:
    """Baixa os videos escolhidos em buscar_videos_banco para <pasta_video>/09-banco/.

    videos: lista de {"id": "archive-video:123", "nome": "B01_wall-street"} (nome vira o arquivo;
            use B01, B02... para nao confundir com o Storyblocks). Baixar ANTES do conv.py.
            Archive.org (filme longo): mande tambem "trecho": [inicio_seg, fim_seg] (ex.: [312, 330])
            para baixar so aquela parte; sem trecho, pega os primeiros 60 s.
    """
    if not os.path.exists(CACHE):
        return "Nenhuma busca feita ainda. Use buscar_videos_banco primeiro."
    cache = json.load(open(CACHE, encoding="utf-8"))
    destino = os.path.join(pasta_video, "09-banco")
    ok, falhas = [], {}
    for v in videos:
        it = cache.get(v.get("id", ""))
        if not it:
            falhas[v.get("id", "?")] = "id nao encontrado na ultima busca"
            continue
        try:
            if v.get("trecho"):
                it = dict(it, trecho=v["trecho"])
            ok.append(fontes.baixar_video(it, destino, fontes._slug(v.get("nome") or it["titulo"])))
        except Exception as e:
            falhas[v["id"]] = str(e)[:150]
    return json.dumps({"baixados": ok, "falhas": falhas, "pasta": destino}, ensure_ascii=False, indent=1)


SONS_PADRAO = os.path.join(os.path.dirname(os.path.dirname(PASTA)), "sons")


@mcp.tool()
def buscar_sons(consulta: str, quantidade: int = 10, duracao_max_seg: float = 10) -> str:
    """Busca efeitos sonoros com licenca comercial no Openverse (Freesound, Wikimedia...).

    consulta: em INGLES e concreta: "soft whoosh", "paper page turn", "bubble pop",
              "bird chirp", "camera shutter", "soft click", "gentle chime".
    Estilo do Canal Um: sons SUTIS e curtos. Nada de impacto alto, explosao,
    riser agressivo ou som de "video de tecnologia".
    duracao_max_seg: descarta sons mais longos que isso (padrao 10 s).

    Retorna id, titulo, autor, licenca, duracao e tags. O Claude nao escuta o audio:
    escolha pelo titulo/tags/duracao e, se o Earshot estiver ligado, use-o para ouvir.
    """
    itens = fontes.openverse_sons(consulta, quantidade, duracao_max_seg)
    _salva_cache(itens)
    resumo = [{k: it[k] for k in ("id", "titulo", "autor", "licenca", "credito_obrigatorio",
                                   "duracao_seg", "tags")} for it in itens]
    return json.dumps({"consulta": consulta, "total": len(itens), "sons": resumo}, ensure_ascii=False, indent=1)


@mcp.tool()
def baixar_sons(sons: list[dict], pasta: str | None = None) -> str:
    """Baixa sons escolhidos em buscar_sons.

    sons: lista de {"id": "som:...", "nome": "whoosh-suave-01"} (nome opcional, vira o nome do arquivo).
    pasta: padrao = biblioteca fixa C:/Users/VOCE/octopus-ia/sons (organize em subpastas:
           sons/whoosh, sons/pop, sons/papel, sons/natureza...). Para um video especifico,
           use <pasta_video>/04-trilha/sfx.
    O credito de cada som vai para creditos.txt na mesma pasta.
    """
    if not os.path.exists(CACHE):
        return "Nenhuma busca feita ainda. Use buscar_sons primeiro."
    cache = json.load(open(CACHE, encoding="utf-8"))
    destino = pasta or SONS_PADRAO
    ok, falhas = [], {}
    for s in sons:
        it = cache.get(s.get("id", ""))
        if not it:
            falhas[s.get("id", "?")] = "id nao encontrado na ultima busca"
            continue
        try:
            ok.append(fontes.baixar_som(it, destino, s.get("nome")))
        except Exception as e:
            falhas[s["id"]] = str(e)[:150]
    return json.dumps({"baixados": ok, "falhas": falhas, "pasta": destino}, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    mcp.run()
