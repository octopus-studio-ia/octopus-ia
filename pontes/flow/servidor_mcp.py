"""
octopus.ia - ponte MCP "flow"
Liga o Claude Code a extensao Flow Imagens (Chrome).

A fila mora na ponte fixa (ponte_http.py, porta 8765), que o app liga ao abrir.
Estas ferramentas so conversam com ela; se ela estiver desligada, sao elas que ligam.
Assim a fila nao se perde quando o Claude termina uma mensagem.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as FastMCP

PONTE = "http://127.0.0.1:8765"
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ponte_http.py")

mcp = FastMCP("flow")


def _req(caminho, corpo=None, tempo=10):
    dados = None if corpo is None else json.dumps(corpo).encode("utf-8")
    r = urllib.request.Request(PONTE + caminho, data=dados,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=tempo) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except Exception:
            return {"erro": f"HTTP {e.code}"}


def ligar_ponte():
    """Liga a ponte fixa se ela nao estiver respondendo. Ela continua ligada depois."""
    try:
        return _req("/api/ping", tempo=2)
    except Exception:
        pass
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    for extra in ((0x01000000,) if os.name == "nt" else ()) + (0,):  # tenta sair do job do Claude
        try:
            subprocess.Popen([sys.executable, SCRIPT], creationflags=flags | extra,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True)
            break
        except OSError:
            continue
    for _ in range(20):
        time.sleep(0.25)
        try:
            return _req("/api/ping", tempo=2)
        except Exception:
            pass
    return None


@mcp.tool()
def flow_gerar_imagens(prompts: list[dict], pasta_video: str) -> str:
    """Manda uma lista de prompts para o Google Flow pela extensao Flow Imagens.

    prompts: lista de {"nome": "cena03-objeto-janela", "texto": "prompt em ingles..."}.
             nome = letras, numeros, hifen ou sublinhado (vira o nome do arquivo).
    pasta_video: pasta do video. As imagens vao para <pasta_video>/06-imagens/flow/.

    A fila fica guardada na ponte fixa: NAO reenvie se o Claude for reiniciado ou a
    conversa limpa; use flow_status para ver o andamento. Mandar a mesma lista de novo
    para o mesmo video devolve a tarefa que ja existe.
    """
    if not ligar_ponte():
        return "Nao consegui ligar a ponte do Flow (porta 8765). Peca ao Dono para fechar e abrir o app."
    r = _req("/api/criar", {"prompts": prompts, "pasta_video": pasta_video})
    if r.get("erro"):
        return r["erro"]
    aviso = "" if r.get("extensao_conectada") else (
        " ATENCAO: a extensao nao falou com a ponte nos ultimos 40 s. "
        "Ela abre o Flow sozinha; se continuar assim, peca ao Dono para abrir o Chrome "
        "e ligar 'Claude pode mandar prompts' na extensao. A tarefa fica guardada ate la.")
    return (f"Tarefa {r['id']} com {len(prompts)} prompts.{aviso} A extensao envia e baixa sozinha: "
            "NAO acompanhe, siga agora para o download do Storyblocks. Confira a pasta do Flow uma vez so, na Fase 8.")


@mcp.tool()
def flow_status(tarefa_id: str | None = None) -> str:
    """Mostra o andamento da tarefa (ou da mais recente): status, mensagem do Flow,
    imagens ja salvas na pasta do video e falhas."""
    if not ligar_ponte():
        return "A ponte do Flow esta desligada e nao consegui ligar."
    q = f"?id={tarefa_id}" if tarefa_id else ""
    return json.dumps(_req("/api/status" + q), ensure_ascii=False, indent=1)


@mcp.tool()
def flow_cancelar(tarefa_id: str) -> str:
    """Cancela uma tarefa (para a fila na extensao)."""
    if not ligar_ponte():
        return "A ponte do Flow esta desligada."
    r = _req("/api/cancelar", {"id": tarefa_id})
    return r.get("msg") or r.get("erro") or "ok"


if __name__ == "__main__":
    mcp.run()
