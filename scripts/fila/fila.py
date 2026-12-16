"""Fila de publicação de vídeos prontos (feitos no PC com o pack 3D).

Cada item de data/fila_publicacao.json tem um horário ("quando"). O workflow
fila_publicacao.yml é disparado nos horários marcados e publica UM vídeo por
execução: o primeiro item cuja hora já chegou e que ainda falta em alguma
plataforma. O vídeo fica no branch "fila/<slug>" (pronto/video.mp4 e
pronto/capa.png); depois de publicado nas duas plataformas o branch é apagado.

Uso:
  python scripts/fila/fila.py escolher    # escolhe o vídeo da vez de cada plataforma
  python scripts/fila/fila.py registrar   # grava o resultado (YT_OUTCOME/TT_OUTCOME)
  python scripts/fila/fila.py status      # mostra a fila
"""

import datetime
import json
import os
import pathlib
import re
import subprocess
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[2]
FILA = RAIZ / "data" / "fila_publicacao.json"
USADOS = RAIZ / "data" / "assuntos_3d_usados.json"
OUTPUT = RAIZ / "output"
TOLERANCIA = datetime.timedelta(minutes=20)  # aceita disparo um pouco adiantado


def agora():
    return datetime.datetime.now(datetime.timezone.utc)


def carregar():
    return json.loads(FILA.read_text(encoding="utf-8"))


def salvar(dados):
    FILA.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def saida(chave, valor):
    arq = os.environ.get("GITHUB_OUTPUT")
    if arq:
        with open(arq, "a", encoding="utf-8") as f:
            f.write(f"{chave}={valor}\n")


def resumo(texto):
    print(texto)
    arq = os.environ.get("GITHUB_STEP_SUMMARY")
    if arq:
        with open(arq, "a", encoding="utf-8") as f:
            f.write(texto + "\n")


def falta(item):
    return not item.get("youtube") or not item.get("tiktok")


def _script(item, destino):
    destino.mkdir(parents=True, exist_ok=True)
    script = {
        "title": item["titulo"],
        "description": item["descricao"],
        "tags": item["tags"],
        "tiktok_caption": item["legenda_tiktok"],
    }
    (destino / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")


def escolher():
    """Escolhe, para cada plataforma, o primeiro vídeo cuja hora chegou e que
    ainda falta nela. Assim, se uma plataforma estiver com problema, a outra
    continua seguindo a agenda."""
    dados = carregar()
    forcado = (os.environ.get("SLUG") or "").strip()
    yt = tt = None
    for item in dados["itens"]:
        if forcado:
            if item["slug"] == forcado:
                yt = item if not item.get("youtube") else None
                tt = item if not item.get("tiktok") else None
                break
            continue
        quando = datetime.datetime.fromisoformat(item["quando"])
        if quando > agora() + TOLERANCIA:
            break
        if yt is None and not item.get("youtube"):
            yt = item
        if tt is None and not item.get("tiktok"):
            tt = item

    saida("slug_yt", yt["slug"] if yt else "")
    saida("slug_tt", tt["slug"] if tt else "")
    if yt:
        _script(yt, OUTPUT / "yt")
        resumo(f"### YouTube: {yt['titulo']} (`{yt['slug']}`, marcado para {yt['quando']})")
    if tt:
        _script(tt, OUTPUT / "tt")
        resumo(f"### TikTok: {tt['titulo']} (`{tt['slug']}`, marcado para {tt['quando']})")
    if not yt and not tt:
        resumo("Nenhum vídeo da fila está na hora agora.")


def registrar():
    dados = carregar()
    por_slug = {i["slug"]: i for i in dados["itens"]}
    hoje = agora().isoformat(timespec="seconds")
    falhou = False
    mexidos = []

    slug_yt, yt = os.environ.get("SLUG_YT", ""), os.environ.get("YT_OUTCOME", "")
    if slug_yt:
        item = por_slug[slug_yt]
        mexidos.append(item)
        url = ""
        log = OUTPUT / "youtube.log"
        if log.exists():
            m = re.search(r"Vídeo publicado: (https://youtu\.be/\S+)", log.read_text(encoding="utf-8", errors="ignore"))
            url = m.group(1) if m else ""
        if yt == "success" and url:
            item["youtube"] = url
            item["youtube_em"] = hoje
            resumo(f"- YouTube: {item['titulo']} → {url}")
        else:
            falhou = True
            resumo(f"- YouTube: FALHOU em {item['titulo']} (fica na fila)")

    slug_tt, tt = os.environ.get("SLUG_TT", ""), os.environ.get("TT_OUTCOME", "")
    if slug_tt:
        item = por_slug[slug_tt]
        mexidos.append(item)
        if tt == "success":
            item["tiktok"] = "rascunho enviado"
            item["tiktok_em"] = hoje
            resumo(f"- TikTok: rascunho de {item['titulo']} enviado")
            resumo(f"- Legenda para o TikTok: `{item['legenda_tiktok']}`")
            resumo(f"- Comentário para fixar: `{item['comentario']}`")
        else:
            falhou = True
            resumo(f"- TikTok: FALHOU em {item['titulo']} (fica na fila)")

    apagar = []
    for item in {id(i): i for i in mexidos}.values():
        if not falta(item):
            item["status"] = "publicado"
            apagar.append(item["slug"])
            usados = json.loads(USADOS.read_text(encoding="utf-8")) if USADOS.exists() else []
            if not any(u.get("slug") == item["slug"] for u in usados):
                usados.append({"assunto": item["titulo"], "slug": item["slug"], "titulo": item["titulo"],
                               "origem": "pc", "duracao": item.get("duracao"),
                               "data": agora().date().isoformat(), "publicado": True})
                USADOS.write_text(json.dumps(usados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    salvar(dados)
    saida("apagar", " ".join(apagar))
    saida("falhou", "sim" if falhou else "nao")


def status():
    for item in carregar()["itens"]:
        estado = "ok" if not falta(item) else ("parcial" if item.get("youtube") or item.get("tiktok") else "pendente")
        print(f"{item['quando']}  {estado:8}  {item['slug']}")


if __name__ == "__main__":
    {"escolher": escolher, "registrar": registrar, "status": status}[sys.argv[1]]()
