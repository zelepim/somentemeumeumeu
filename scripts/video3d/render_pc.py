#!/usr/bin/env python3
"""
Pede o render do vídeo final ao PC do criador (runner self-hosted com placa
de vídeo, workflow render.yml do repositório privado do pack) e espera.

- Se o PC não pegar a tarefa em ESPERA_PC_MIN minutos (desligado/offline),
  cancela o pedido e responde pc=nao → o workflow renderiza na nuvem.
- Se o PC renderizar com sucesso, responde pc=sim e run_id=<id> para o
  workflow baixar o artefato "video-render".

Variáveis: GH_PAT_FOR_SECRETS (precisa de Actions: Read and write no
repositório do pack), PACK_REPO, SLUG, CAPA_T, GITHUB_RUN_ID, GITHUB_OUTPUT.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

REPO = os.environ.get("PACK_REPO") or "zelepim/zelepim-pack-3d"
API = f"https://api.github.com/repos/{REPO}/actions"
ESPERA_PC_MIN = float(os.environ.get("ESPERA_PC_MIN") or 8)
LIMITE_RENDER_MIN = float(os.environ.get("LIMITE_RENDER_MIN") or 75)


def log(m):
    print(f"[render_pc] {m}", flush=True)


def gh(metodo, url, corpo=None):
    req = urllib.request.Request(
        url, method=metodo, data=json.dumps(corpo).encode() if corpo is not None else None,
        headers={"Authorization": f"Bearer {os.environ['GH_PAT_FOR_SECRETS']}",
                 "Accept": "application/vnd.github+json", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        dados = r.read()
        return json.loads(dados) if dados else {}


def saida(**kv):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")
    log(" ".join(f"{k}={v}" for k, v in kv.items()))


def main():
    slug, capa_t = os.environ["SLUG"], os.environ.get("CAPA_T", "1.5")
    marca = f"nuvem-{os.environ.get('GITHUB_RUN_ID', 'manual')}"
    try:
        gh("POST", f"{API}/workflows/render.yml/dispatches",
           {"ref": "main", "inputs": {"projeto": slug, "capa_t": str(capa_t), "id": marca}})
    except urllib.error.HTTPError as e:
        log(f"Não consegui pedir o render ao PC (HTTP {e.code}: {e.read()[:200]!r}); renderizando na nuvem.")
        return saida(pc="nao")

    run = None
    for _ in range(20):  # acha a execução criada pelo pedido (o nome leva a marca)
        time.sleep(6)
        runs = gh("GET", f"{API}/workflows/render.yml/runs?event=workflow_dispatch&per_page=10").get("workflow_runs", [])
        run = next((r for r in runs if marca in (r.get("display_title") or r.get("name") or "")), None)
        if run:
            break
    if not run:
        log("O pedido de render não apareceu no GitHub; renderizando na nuvem.")
        return saida(pc="nao")
    rid = run["id"]
    log(f"Pedido enviado ao PC (execução {rid}). Esperando o PC pegar a tarefa...")

    inicio = time.time()
    comecou = None
    while True:
        r = gh("GET", f"{API}/runs/{rid}")
        status = r.get("status")
        if status == "completed":
            break
        if status in ("queued", "waiting", "pending", "requested") and comecou is None:
            if time.time() - inicio > ESPERA_PC_MIN * 60:
                log(f"O PC não respondeu em {ESPERA_PC_MIN:.0f} min (desligado ou sem internet); cancelando e renderizando na nuvem.")
                try:
                    gh("POST", f"{API}/runs/{rid}/cancel")
                except urllib.error.HTTPError:
                    pass
                return saida(pc="nao")
        elif comecou is None:
            comecou = time.time()
            log("O PC começou a renderizar.")
        if comecou and time.time() - comecou > LIMITE_RENDER_MIN * 60:
            log(f"O render no PC passou de {LIMITE_RENDER_MIN:.0f} min; cancelando e renderizando na nuvem.")
            try:
                gh("POST", f"{API}/runs/{rid}/cancel")
            except urllib.error.HTTPError:
                pass
            return saida(pc="nao")
        time.sleep(20)

    if r.get("conclusion") == "success":
        minutos = (time.time() - (comecou or inicio)) / 60
        log(f"Render no PC concluído em {minutos:.1f} min.")
        return saida(pc="sim", run_id=rid)
    log(f"O render no PC terminou com '{r.get('conclusion')}' (veja {r.get('html_url')}); renderizando na nuvem.")
    return saida(pc="nao")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # qualquer problema com o PC não pode derrubar o vídeo do dia
        log(f"Erro inesperado ({exc}); renderizando na nuvem.")
        saida(pc="nao")
    sys.exit(0)
