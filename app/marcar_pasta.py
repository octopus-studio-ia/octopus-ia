# -*- coding: utf-8 -*-
"""Mostra o canal na pasta do video no Explorador do Windows: icone do canal + nome
comecando pelo canal (ex.: "CANAL QUATRO 01.01 - Titulo do video..."). A pasta NAO e renomeada
de verdade (o caminho continua igual), so muda o que o Windows mostra, por um desktop.ini.

Uso manual:  python marcar_pasta.py            -> marca todas as pastas de videos
             python marcar_pasta.py "<pasta>"  -> marca uma"""
import ctypes
import json
import os
import re
import sys

APP = os.path.dirname(os.path.abspath(__file__))
VIDEOS = os.path.join(os.path.dirname(APP), "videos")
OCULTO, SISTEMA, LEITURA = 0x2, 0x4, 0x1
RUIM = 0xFFFFFFFF


def _ler(p, padrao):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def _icone(cid):
    """canais/<id>.png vira canais/<id>.ico (refeito se a foto do canal mudar)."""
    png, ico = (os.path.join(APP, "canais", cid + e) for e in (".png", ".ico"))
    if not os.path.exists(png):
        return ico if os.path.exists(ico) else ""
    if not os.path.exists(ico) or os.path.getmtime(ico) < os.path.getmtime(png):
        from PIL import Image
        Image.open(png).convert("RGBA").resize((256, 256)).save(
            ico, sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    return ico


def _texto(pasta):
    est = _ler(os.path.join(pasta, "_app", "estado.json"), None)
    if not est:
        return None
    cid = est.get("canal") or "canal1"
    canal = next((c for c in _ler(os.path.join(APP, "canais.json"), []) if c.get("id") == cid), {})
    base = os.path.basename(pasta)
    data = est.get("data") or base[:10]
    m = re.match(r"\d{4}-(\d{2})-(\d{2})$", data)
    titulo = re.sub(r"\s+", " ", est.get("titulo") or base).strip()
    nome = (canal.get("nome") or cid).upper() + (f" {m[2]}.{m[1]}" if m else "") + " - " + titulo
    linhas = ["[.ShellClassInfo]", "LocalizedResourceName=" + nome]
    ico = _icone(cid)
    if ico:
        linhas.append(f"IconResource={ico},0")
    return "\r\n".join(linhas) + "\r\n"


def marcar(pasta):
    """Devolve True se mudou algo. Nunca derruba quem chamou."""
    try:
        pasta = os.path.abspath(pasta)
        txt = _texto(pasta)
        if not txt:
            return False
        k = ctypes.windll.kernel32
        k.GetFileAttributesW.restype = ctypes.c_uint32
        ini = os.path.join(pasta, "desktop.ini")
        try:
            with open(ini, encoding="utf-16", newline="") as f:
                igual = f.read() == txt
        except (OSError, UnicodeError):
            igual = False
        at = k.GetFileAttributesW(pasta)
        if igual and at != RUIM and at & LEITURA:
            return False
        if os.path.exists(ini):
            k.SetFileAttributesW(ini, 0x80)
        with open(ini, "w", encoding="utf-16", newline="") as f:
            f.write(txt)
        k.SetFileAttributesW(ini, OCULTO | SISTEMA)
        if at != RUIM:
            k.SetFileAttributesW(pasta, at | LEITURA)   # e o que faz o Windows ler o desktop.ini
        # avisa o Explorador para redesenhar a pasta e a lista
        n = ctypes.windll.shell32.SHChangeNotify
        n(0x00002000, 0x0005, ctypes.c_wchar_p(pasta), None)
        n(0x00001000, 0x1005, ctypes.c_wchar_p(os.path.dirname(pasta)), None)
        return True
    except Exception as e:
        print("marcar_pasta:", e, file=sys.stderr)
        return False


def marcar_todas(raiz=VIDEOS):
    if not os.path.isdir(raiz):
        return 0
    return sum(marcar(os.path.join(raiz, n)) for n in os.listdir(raiz) if os.path.isdir(os.path.join(raiz, n)))


if __name__ == "__main__":
    print("marcadas:", marcar(sys.argv[1]) if len(sys.argv) > 1 else marcar_todas())
