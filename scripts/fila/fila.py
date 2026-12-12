"""Fila de publicação de vídeos prontos (feitos no PC com o pack 3D).

Cada item de data/fila_publicacao.json tem um horário ("quando"). O workflow
fila_publicacao.yml é disparado nos horários marcados e publica UM vídeo por
execução: o primeiro item cuja hora já chegou e que ainda falta em alguma
plataforma. O vídeo fica no branch "fila/<slug>" (pronto/video.mp4 e
pronto/capa.png); depois de publicado nas duas plataformas o branch é apagado.

Uso:
  python scripts/fila/fila.py escolher    # escolhe o item e monta output/script.json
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


def escolher():
    dados = carregar()
    forcado = (os.environ.get("SLUG") or "").strip()
    escolhido = None
    for item in dados["itens"]:
        if forcado:
            if item["slug"] == forcado:
                escolhido = item
                break
            continue
        quando = datetime.datetime.fromisoformat(item["quando"])
        if falta(item) and quando <= agora() + TOLERANCIA:
            escolhido = item
            break

    if not escolhido:
        resumo("Nenhum vídeo da fila está na hora agora.")
        saida("slug", "")
        return

    OUTPUT.mkdir(exist_ok=True)
    script = {
        "title": escolhido["titulo"],
        "description": escolhido["descricao"],
        "tags": escolhido["tags"],
        "tiktok_caption": escolhido["legenda_tiktok"],
    }
    (OUTPUT / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    saida("slug", escolhido["slug"])
    saida("youtube", "feito" if escolhido.get("youtube") else "pendente")
    saida("tiktok", "feito" if escolhido.get("tiktok") else "pendente")
    resumo(f"### Fila: {escolhido['titulo']}\n- slug: `{escolhido['slug']}`\n- horário marcado: {escolhido['quando']}")


def registrar():
    slug = os.environ["SLUG"]
    yt, tt = os.environ.get("YT_OUTCOME", ""), os.environ.get("TT_OUTCOME", "")
    dados = carregar()
    item = next(i for i in dados["itens"] if i["slug"] == slug)
    hoje = agora().isoformat(timespec="seconds")

    if yt == "success":
        log = OUTPUT / "youtube.log"
        url = ""
        if log.exists():
            m = re.search(r"https://youtu\.be/\S+", log.read_text(encoding="utf-8", errors="ignore"))
            url = m.group(0) if m else ""
        item["youtube"] = url or "publicado"
        item["youtube_em"] = hoje
    if tt == "success":
        item["tiktok"] = "rascunho enviado"
        item["tiktok_em"] = hoje

    concluido = not falta(item)
    if concluido:
        item["status"] = "publicado"
        # histórico usado pelo relatório semanal de engajamento
        usados = json.loads(USADOS.read_text(encoding="utf-8")) if USADOS.exists() else []
        if not any(u.get("slug") == slug for u in usados):
            usados.append({"assunto": item["titulo"], "slug": slug, "titulo": item["titulo"],
                           "origem": "pc", "duracao": item.get("duracao"),
                           "data": agora().date().isoformat(), "publicado": True})
            USADOS.write_text(json.dumps(usados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    salvar(dados)

    resumo(f"- YouTube: {item.get('youtube') or 'FALHOU (fica para a próxima execução)'}")
    resumo(f"- TikTok: {item.get('tiktok') or 'FALHOU (fica para a próxima execução)'}")
    if item.get("tiktok") and tt == "success":
        resumo(f"- Legenda para o TikTok: `{item['legenda_tiktok']}`")
    resumo(f"- Comentário para fixar: `{item['comentario']}`")
    saida("concluido", "sim" if concluido else "nao")
    if not concluido:
        sys.exit(1)


def status():
    for item in carregar()["itens"]:
        estado = "ok" if not falta(item) else ("parcial" if item.get("youtube") or item.get("tiktok") else "pendente")
        print(f"{item['quando']}  {estado:8}  {item['slug']}")


if __name__ == "__main__":
    {"escolher": escolher, "registrar": registrar, "status": status}[sys.argv[1]]()
