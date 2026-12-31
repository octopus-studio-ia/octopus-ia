"""
octopus.ia - ponte do Flow (servidor fixo)

Fica ligada o tempo todo (o app liga ao abrir). A extensao Flow Imagens conversa
com ela em http://127.0.0.1:8765, e as ferramentas do Claude (servidor_mcp.py)
tambem. Como ela nao depende do Claude, a fila nao se perde quando o Claude
termina uma mensagem ou a conversa e limpa.
"""

import json
import os
import re
import shutil
import sys
import threading
import time
import unicodedata
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORTA = 8765
AQUI = os.path.dirname(os.path.abspath(__file__))
ESTADO = os.path.join(AQUI, "estado.json")
LOG = os.path.join(AQUI, "ponte.log")

trava = threading.Lock()
tarefas = {}
ordem = []
cancelar = set()
ultimo_contato = 0.0
NOME_OK = re.compile(r"^[a-zA-Z0-9_-]{1,60}$")


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def _salvar():
    try:
        tmp = ESTADO + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"tarefas": tarefas, "ordem": ordem}, f, ensure_ascii=False)
        os.replace(tmp, ESTADO)
    except Exception as e:
        log(f"erro ao salvar estado: {e}")


def _carregar():
    try:
        with open(ESTADO, encoding="utf-8") as f:
            d = json.load(f)
        tarefas.update(d.get("tarefas", {}))
        ordem.extend(i for i in d.get("ordem", []) if i in tarefas)
    except Exception:
        pass


def pasta_temp(pasta_video):
    """Subpasta de Downloads so deste video: octopus-temp/<data - titulo>."""
    nome = os.path.basename(os.path.normpath(pasta_video)) or "video"
    nome = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    nome = re.sub(r"[^A-Za-z0-9 _-]+", "-", nome)
    nome = re.sub(r"[- ]{2,}", " - ", nome).strip(" -")[:70] or "video"
    return "octopus-temp/" + nome


def _destino_padrao():
    for tid in reversed(ordem):
        if tarefas[tid].get("destino"):
            return tid, tarefas[tid]
    return None, None


def criar(prompts, pasta_video):
    vistos, limpos = set(), []
    for i, p in enumerate(prompts, 1):
        nome = str(p.get("nome", "")).strip() or f"cena{i:02d}"
        texto = str(p.get("texto", "")).strip()
        if not NOME_OK.match(nome):
            return None, f"Nome invalido: {nome!r}. Use letras, numeros, hifen ou sublinhado."
        if nome.lower() in vistos:
            return None, f"Nome repetido: {nome}."
        if not texto:
            return None, f"Prompt vazio em {nome}."
        vistos.add(nome.lower())
        limpos.append({"nome": nome, "texto": texto})
    destino = os.path.join(pasta_video, "06-imagens", "flow")
    with trava:
        # evita mandar a mesma fila duas vezes para o mesmo video
        for tid in ordem:
            t = tarefas[tid]
            if t["destino"] == destino and t["status"] in ("na fila", "rodando", "pausada") \
                    and [p["nome"] for p in t["prompts"]] == [p["nome"] for p in limpos]:
                return tid, None
        tid = uuid.uuid4().hex[:8]
        tarefas[tid] = {
            "id": tid, "prompts": limpos, "status": "na fila", "mensagem": "",
            "destino": destino, "temp": pasta_temp(pasta_video),
            "arquivos": [], "falhas": [], "fila": [], "criada": time.time(),
        }
        ordem.append(tid)
        _salvar()
    log(f"tarefa {tid} criada: {len(limpos)} prompts -> {destino}")
    return tid, None


def resumo(tid=None):
    with trava:
        if not tarefas:
            return {"erro": "Nenhuma tarefa ainda."}
        t = tarefas.get(tid) if tid else tarefas[ordem[-1]]
        if not t:
            return {"erro": "Tarefa nao encontrada."}
        return {
            "tarefa": t["id"], "status": t["status"], "mensagem_da_extensao": t["mensagem"],
            "salvas": f"{len(t['arquivos'])} de {len(t['prompts'])}",
            "pasta": t["destino"], "arquivos": [os.path.basename(a) for a in t["arquivos"]],
            "falhas": t["falhas"],
            "extensao_conectada": time.time() - ultimo_contato < 40,
        }


class Ponte(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, codigo, corpo):
        dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def _corpo(self):
        tamanho = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(tamanho) or b"{}")

    def do_GET(self):
        global ultimo_contato
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path == "/api/ping":
            return self._json(200, {"ok": True, "extensao_conectada": time.time() - ultimo_contato < 40})
        if url.path == "/api/status":
            return self._json(200, resumo(q.get("id", [None])[0]))
        if url.path != "/tarefa":
            return self._json(404, {})
        ultimo_contato = time.time()
        livre = q.get("livre", ["0"])[0] == "1"
        with trava:
            for tid in list(cancelar):
                t = tarefas.get(tid)
                cancelar.discard(tid)
                if t and t["status"] in ("rodando", "pausada"):
                    t["status"] = "cancelada"
                    _salvar()
                    return self._json(200, {"cancelar": tid})
            if livre:
                for tid in ordem:
                    t = tarefas[tid]
                    if t["status"] == "na fila":
                        t["status"] = "rodando"
                        t["iniciada"] = time.time()
                        _salvar()
                        log(f"tarefa {tid} entregue a extensao")
                        return self._json(200, {"id": tid, "prompts": t["prompts"],
                                                "pasta": t.get("temp") or "octopus-temp"})
        return self._json(200, {})

    def do_POST(self):
        try:
            corpo = self._corpo()
        except Exception:
            return self._json(400, {"erro": "json invalido"})
        caminho = urlparse(self.path).path

        if caminho == "/api/criar":
            tid, erro = criar(corpo.get("prompts") or [], corpo.get("pasta_video") or "")
            if erro:
                return self._json(400, {"erro": erro})
            return self._json(200, {"id": tid, "extensao_conectada": time.time() - ultimo_contato < 40})
        if caminho == "/api/cancelar":
            tid = corpo.get("id")
            with trava:
                t = tarefas.get(tid)
                if not t:
                    return self._json(404, {"erro": "Tarefa nao encontrada."})
                if t["status"] == "na fila":
                    t["status"] = "cancelada"
                    _salvar()
                    return self._json(200, {"msg": "Cancelada antes de comecar."})
                cancelar.add(tid)
            return self._json(200, {"msg": "Pedido de cancelamento enviado; a extensao para em ate 3 s."})

        with trava:
            t = tarefas.get(corpo.get("tarefa"))
            if not t and caminho == "/baixado":
                _, t = _destino_padrao()
            if not t:
                return self._json(404, {"erro": "tarefa desconhecida"})
            if caminho == "/status":
                t["mensagem"] = corpo.get("mensagem", "")
                t["fila"] = corpo.get("prompts", t.get("fila", []))
                if corpo.get("erro"):
                    t["status"] = "erro"
                elif t["status"] == "rodando" and not corpo.get("running"):
                    t["status"] = "concluida" if len(t["arquivos"]) >= len(t["prompts"]) else "pausada"
                elif t["status"] == "pausada" and corpo.get("running"):
                    t["status"] = "rodando"
                _salvar()
                return self._json(200, {"ok": True})
            if caminho == "/baixado":
                origem = corpo.get("caminho", "")
                os.makedirs(t["destino"], exist_ok=True)
                destino = os.path.join(t["destino"], os.path.basename(origem))
                try:
                    for _ in range(20):
                        if os.path.exists(origem):
                            break
                        time.sleep(0.5)
                    shutil.move(origem, destino)
                    if destino not in t["arquivos"]:
                        t["arquivos"].append(destino)
                    _salvar()
                    try:  # apaga a subpasta temporaria quando esvaziar
                        os.rmdir(os.path.dirname(origem))
                    except OSError:
                        pass
                    return self._json(200, {"ok": True, "destino": destino})
                except Exception as e:
                    t["falhas"].append(f"{os.path.basename(origem)}: {e}")
                    _salvar()
                    log(f"falha ao mover {origem}: {e}")
                    return self._json(500, {"erro": str(e)})
        return self._json(404, {})


def main():
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", PORTA), Ponte)
    except OSError:
        return  # ja tem uma ponte ligada: tudo certo
    _carregar()
    log("ponte ligada")
    servidor.serve_forever()


if __name__ == "__main__":
    main()
