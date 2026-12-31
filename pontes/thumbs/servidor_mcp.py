"""
octopus.ia - ponte MCP "thumbs"
Gera thumbnails com o ChatGPT Images pelo Codex CLI (usa a assinatura do
ChatGPT, sem chave de API). Cada thumb e salva em <pasta_video>/05-thumbs/.
"""

import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as FastMCP

mcp = FastMCP("thumbs")
NOME_OK = re.compile(r"^[a-zA-Z0-9_-]{1,60}$")
LIMITE_SEGUNDOS = 600


def _codex():
    caminho = shutil.which("codex") or shutil.which("codex.cmd")
    if not caminho:
        raise RuntimeError("Codex nao encontrado. Instale com: npm i -g @openai/codex  e depois: codex login")
    return caminho


def _modelo():
    """O "terra" mais novo que a conta aceita hoje (a OpenAI aposenta os antigos). Lista do proprio Codex."""
    m = os.environ.get("THUMBS_CODEX_MODEL")
    if not m:
        try:
            with open(os.path.join(os.path.expanduser("~"), ".codex", "models_cache.json"), encoding="utf-8") as f:
                ts = [x["slug"] for x in json.load(f)["models"] if x.get("visibility") == "list" and re.fullmatch(r"gpt-[\d.]+-terra", x["slug"])]
            m = max(ts, key=lambda x: [int(v) for v in re.findall(r"\d+", x)]) if ts else ""
        except (OSError, ValueError, KeyError):
            m = ""
    return ["-m", m] if m else []


def _gerar(nome, prompt, pasta):
    arquivo = os.path.join(pasta, f"{nome}.png")
    if os.path.exists(arquivo):
        base, n = nome, 2
        while os.path.exists(os.path.join(pasta, f"{base}_{n}.png")):
            n += 1
        nome = f"{base}_{n}"
        arquivo = os.path.join(pasta, f"{nome}.png")
    pedido = (f"$imagegen {prompt.strip()}\n\n"
              f"Generate exactly one image in 16:9 landscape. Save it as {nome}.png in the current folder. "
              f"Do not create any other files.")
    inicio = time.time()
    try:
        r = subprocess.run(
            [_codex(), "exec", "--skip-git-repo-check", "-s", "workspace-write",
             # modelo escolhido aqui: o app do Codex muda o padrao do config.toml para modelos que este CLI nao aceita
             *_modelo(),
             "-c", "model_reasoning_effort=low", "-"],
            input=pedido, text=True, encoding="utf-8", errors="replace",
            cwd=pasta, capture_output=True, timeout=LIMITE_SEGUNDOS,
        )
    except subprocess.TimeoutExpired:
        return {"nome": nome, "ok": False, "erro": f"passou de {LIMITE_SEGUNDOS // 60} minutos"}
    except Exception as e:
        return {"nome": nome, "ok": False, "erro": str(e)[:200]}
    if os.path.exists(arquivo):
        return {"nome": nome, "ok": True, "arquivo": arquivo, "segundos": round(time.time() - inicio)}
    final = (r.stdout or "")[-600:] + (r.stderr or "")[-400:]
    if re.search(r"usage limit|rate limit|limite", final, re.I):
        erro = "Limite do plano do ChatGPT/Codex atingido. Tente mais tarde ou gere no app."
    else:
        erro = "O Codex terminou sem salvar a imagem. Fim da saida: " + final.strip()[-300:]
    return {"nome": nome, "ok": False, "erro": erro}


@mcp.tool()
def gerar_thumbs(thumbs: list[dict], pasta_video: str) -> str:
    """Gera thumbnails no ChatGPT Images (gpt-image-2) via Codex, todas ao mesmo tempo.

    thumbs: lista de {"nome": "thumb-a", "prompt": "prompt completo em ingles"}.
            Normalmente 3 (para teste A/B). O prompt ja deve trazer composicao,
            texto da thumb entre aspas ou em maiusculas, e terminar com
            "text fully visible, not overlapping, YouTube thumbnail, 16:9".
    pasta_video: pasta do video, ex.: C:/Users/VOCE/octopus-ia/videos/AAAA-MM-DD - Titulo
                 As imagens vao para <pasta_video>/05-thumbs/<nome>.png.

    Cada thumb leva cerca de 1 a 2 minutos; gera em paralelo. Depois de gerar,
    abra os arquivos (Read) e confira se o texto saiu certo antes de mostrar ao Dono.
    """
    if not thumbs:
        return "Nenhuma thumb pedida."
    pasta = os.path.join(pasta_video, "05-thumbs")
    os.makedirs(pasta, exist_ok=True)
    vistos, fila = set(), []
    for i, t in enumerate(thumbs, 1):
        nome = str(t.get("nome") or f"thumb-{i}").strip()
        prompt = str(t.get("prompt") or "").strip()
        if not NOME_OK.match(nome):
            return f"Nome invalido: {nome!r}. Use letras, numeros, hifen ou sublinhado."
        if nome.lower() in vistos:
            return f"Nome repetido: {nome}."
        if not prompt:
            return f"Prompt vazio em {nome}."
        vistos.add(nome.lower())
        fila.append((nome, prompt))
        # guarda o prompt junto, para reaproveitar ou ajustar depois
        with open(os.path.join(pasta, "prompts.txt"), "a", encoding="utf-8") as f:
            f.write(f"### {nome}\n{prompt}\n\n")
    with ThreadPoolExecutor(max_workers=min(3, len(fila))) as ex:
        resultados = list(ex.map(lambda p: _gerar(p[0], p[1], pasta), fila))
    return json.dumps({"pasta": pasta, "resultados": resultados}, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    mcp.run()
