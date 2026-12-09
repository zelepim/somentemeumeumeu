#!/usr/bin/env python3
"""
Coleta o engajamento dos vídeos do canal no YouTube e no TikTok, cruza com
os vídeos feitos pelo pipeline 3D (data/assuntos_3d_usados.json) e gera:

  data/engajamento.json      números mais recentes de cada vídeo
  data/pontuacao_temas.json  nota média por tema (usada para sortear temas)
  data/aprendizados_3d.md    o que está funcionando, escrito pelo Claude a
                             partir dos números (usado no próximo roteiro)

Cada plataforma é opcional: se faltar permissão ou der erro, ela é pulada
com um aviso e o resto continua.

Variáveis: YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN, TIKTOK_CLIENT_KEY/
SECRET/REFRESH_TOKEN, GH_PAT_FOR_SECRETS, GITHUB_REPOSITORY,
ANTHROPIC_API_KEY (opcional, para os aprendizados), CLAUDE_MODEL.
"""
import datetime
import json
import os
import pathlib
import re
import sys
import unicodedata
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
DATA = ROOT / "data"
USADOS = DATA / "assuntos_3d_usados.json"
HOJE = datetime.datetime.now(datetime.timezone.utc)


def log(m):
    print(f"[engajamento] {m}", flush=True)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


# ---------------------------------------------------------------- YouTube

def coletar_youtube() -> dict:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials(
        token=None, refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"], client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
    )
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    canal = yt.channels().list(part="contentDetails,statistics", mine=True).execute()["items"][0]
    uploads = canal["contentDetails"]["relatedPlaylists"]["uploads"]

    ids, token = [], None
    while len(ids) < 300:
        r = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token).execute()
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            break

    videos = {}
    for k in range(0, len(ids), 50):
        r = yt.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(ids[k:k + 50])).execute()
        for v in r.get("items", []):
            st = v.get("statistics", {})
            videos[v["id"]] = {
                "id": v["id"], "titulo": v["snippet"]["title"], "publicado": v["snippet"]["publishedAt"],
                "privacidade": v["status"].get("privacyStatus"),
                "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                "comentarios": int(st.get("commentCount", 0)),
            }

    # retenção (YouTube Analytics): precisa da permissão yt-analytics.readonly
    try:
        ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
        rep = ya.reports().query(
            ids="channel==MINE", startDate="2024-01-01", endDate=HOJE.date().isoformat(),
            metrics="views,averageViewDuration,averageViewPercentage,shares,subscribersGained",
            dimensions="video", sort="-views", maxResults=200,
        ).execute()
        cols = [c["name"] for c in rep.get("columnHeaders", [])]
        for linha in rep.get("rows", []):
            d = dict(zip(cols, linha))
            if d["video"] in videos:
                videos[d["video"]].update({
                    "duracao_media_assistida_s": d.get("averageViewDuration"),
                    "porcentagem_media_assistida": d.get("averageViewPercentage"),
                    "compartilhamentos": d.get("shares"), "inscritos_ganhos": d.get("subscribersGained"),
                })
    except Exception as exc:
        log(f"Aviso: retenção do YouTube indisponível ({str(exc)[:200]}).")

    return {"inscritos": int(canal["statistics"].get("subscriberCount", 0)), "videos": list(videos.values())}


# ---------------------------------------------------------------- TikTok

def _tiktok_post(url, token, corpo):
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}") from None


def coletar_tiktok() -> dict:
    from upload_tiktok import refresh_access_token, update_refresh_token_secret

    rt = os.environ["TIKTOK_REFRESH_TOKEN"]
    tok = refresh_access_token(os.environ["TIKTOK_CLIENT_KEY"], os.environ["TIKTOK_CLIENT_SECRET"], rt)
    novo = tok.get("refresh_token", rt)
    if novo != rt:
        update_refresh_token_secret(novo)  # o token gira a cada uso: guarda o novo
    acesso = tok["access_token"]
    escopos = tok.get("scope", "")
    if "video.list" not in escopos:
        raise RuntimeError(f"o login do TikTok não tem a permissão video.list (tem: {escopos}).")

    campos = "id,title,video_description,create_time,duration,view_count,like_count,comment_count,share_count,share_url"
    videos, cursor = [], None
    for _ in range(15):
        corpo = {"max_count": 20, **({"cursor": cursor} if cursor else {})}
        r = _tiktok_post(f"https://open.tiktokapis.com/v2/video/list/?fields={campos}", acesso, corpo)
        dados = r.get("data", {})
        for v in dados.get("videos", []):
            videos.append({
                "id": v["id"], "titulo": v.get("title") or v.get("video_description", "")[:120],
                "descricao": v.get("video_description", ""),
                "publicado": datetime.datetime.fromtimestamp(v["create_time"], datetime.timezone.utc).isoformat(),
                "views": v.get("view_count", 0), "likes": v.get("like_count", 0),
                "comentarios": v.get("comment_count", 0), "compartilhamentos": v.get("share_count", 0),
                "link": v.get("share_url"),
            })
        if not dados.get("has_more"):
            break
        cursor = dados.get("cursor")
    seguidores = None
    if "user.info.stats" in escopos:
        try:
            req = urllib.request.Request("https://open.tiktokapis.com/v2/user/info/?fields=follower_count,likes_count,video_count",
                                         headers={"Authorization": f"Bearer {acesso}"})
            seguidores = json.loads(urllib.request.urlopen(req, timeout=60).read())["data"]["user"].get("follower_count")
        except Exception as exc:
            log(f"Aviso: seguidores do TikTok indisponíveis ({exc}).")
    return {"seguidores": seguidores, "videos": videos}


# ---------------------------------------------------------------- análise

def dias_desde(iso):
    try:
        return max(1.0, (HOJE - datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds() / 86400)
    except Exception:
        return 1.0


def achar(titulo, videos, campos=("titulo",)):
    alvo = norm(titulo)
    if not alvo:
        return None
    for v in videos:
        for c in campos:
            t = norm(v.get(c, ""))
            if t and (alvo in t or t in alvo):
                return v
    return None


def cruzar(usados, yt, tk):
    linhas = []
    for u in usados:
        titulo = u.get("titulo") or ""
        y = achar(titulo, yt["videos"]) if yt else None
        t = achar(titulo, tk["videos"], ("titulo", "descricao")) if tk else None
        if not y and not t:
            continue
        views = (y or {}).get("views", 0) + (t or {}).get("views", 0)
        inter = sum((v or {}).get(k, 0) or 0 for v in (y, t) for k in ("likes", "comentarios", "compartilhamentos"))
        idade = min(dias_desde((y or t)["publicado"]), 30)
        linhas.append({
            "titulo": titulo, "tema": u.get("tema"), "assunto": u.get("assunto"), "gancho": u.get("gancho", ""),
            "data": u.get("data"), "views_youtube": (y or {}).get("views"), "views_tiktok": (t or {}).get("views"),
            "porcentagem_assistida_youtube": (y or {}).get("porcentagem_media_assistida"),
            "views_por_dia": round(views / idade, 1),
            "interacao_por_view": round(inter / views, 4) if views else 0,
        })
    if linhas:  # nota 0 a 100: alcance (views/dia) + retenção + interação, relativas ao melhor vídeo
        mx_vpd = max(l["views_por_dia"] for l in linhas) or 1
        mx_int = max(l["interacao_por_view"] for l in linhas) or 1
        for l in linhas:
            ret = (l["porcentagem_assistida_youtube"] or 50) / 100
            l["nota"] = round(100 * (0.5 * l["views_por_dia"] / mx_vpd + 0.3 * ret + 0.2 * l["interacao_por_view"] / mx_int), 1)
    return sorted(linhas, key=lambda l: -l.get("nota", 0))


def pontuar_temas(linhas):
    por_tema = {}
    for l in linhas:
        if l.get("tema"):
            por_tema.setdefault(l["tema"], []).append(l["nota"])
    return {t: {"nota_media": round(sum(n) / len(n), 1), "videos": len(n)} for t, n in por_tema.items()}


def escrever_aprendizados(linhas):
    arq = DATA / "aprendizados_3d.md"
    if len(linhas) < 3 or not os.environ.get("ANTHROPIC_API_KEY"):
        arq.write_text("# Aprendizados do público\n\nAinda há poucos vídeos com dados (menos de 3); os roteiros seguem só as regras do pack.\n", encoding="utf-8")
        return
    import anthropic
    client = anthropic.Anthropic()
    tabela = json.dumps(linhas, ensure_ascii=False, indent=1)
    with client.messages.stream(
        model=os.environ.get("CLAUDE_MODEL_BARATO") or "claude-haiku-5-5", max_tokens=3000, thinking={"type": "disabled"},
        messages=[{"role": "user", "content": f"""Estes são os vídeos do canal (curiosidades históricas em animação 3D, Shorts/TikTok de 60 a 120 s) com seus números. "nota" é de 0 a 100 (alcance por dia, retenção e interação, relativos ao melhor vídeo).

{tabela}

Escreva em português do Brasil um markdown curto chamado "Aprendizados do público" com:
1. Até 5 observações concretas do que funciona e do que não funciona (temas, tipo de assunto, estilo de gancho, título), sempre citando os vídeos que sustentam cada uma.
2. Até 5 orientações práticas para os próximos roteiros.
Não invente padrões que os números não mostram; se os dados forem poucos ou parecidos demais, diga isso."""}],
    ) as s:
        texto = "".join(b.text for b in s.get_final_message().content if b.type == "text")
    arq.write_text(texto.strip() + f"\n\n_Atualizado em {HOJE.date().isoformat()} com {len(linhas)} vídeos._\n", encoding="utf-8")


# ---------------------------------------------------------------- principal

def main():
    yt = tk = None
    if os.environ.get("YOUTUBE_REFRESH_TOKEN"):
        try:
            yt = coletar_youtube()
            log(f"YouTube: {len(yt['videos'])} vídeos, {yt['inscritos']} inscritos.")
        except Exception as exc:
            log(f"Aviso: YouTube pulado ({str(exc)[:300]}).")
    if os.environ.get("TIKTOK_REFRESH_TOKEN"):
        try:
            tk = coletar_tiktok()
            log(f"TikTok: {len(tk['videos'])} vídeos, {tk['seguidores']} seguidores.")
        except Exception as exc:
            log(f"Aviso: TikTok pulado ({str(exc)[:300]}).")

    usados = json.loads(USADOS.read_text(encoding="utf-8")) if USADOS.exists() else []
    linhas = cruzar(usados, yt, tk)
    (DATA / "engajamento.json").write_text(json.dumps({
        "coletado_em": HOJE.isoformat(), "youtube": yt, "tiktok": tk, "videos_do_pipeline": linhas,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (DATA / "pontuacao_temas.json").write_text(json.dumps(pontuar_temas(linhas), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    try:
        escrever_aprendizados(linhas)
    except Exception as exc:
        log(f"Aviso: aprendizados não gerados ({str(exc)[:200]}).")

    resumo = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo:
        with open(resumo, "a", encoding="utf-8") as f:
            f.write(f"## Engajamento da semana\n\nYouTube: {yt['inscritos'] if yt else '—'} inscritos · "
                    f"TikTok: {tk['seguidores'] if tk and tk['seguidores'] is not None else '—'} seguidores\n\n")
            f.write("| Nota | Vídeo | Views/dia | % assistida (YT) | Tema |\n|---|---|---|---|---|\n")
            for l in linhas:
                f.write(f"| {l['nota']} | {l['titulo']} | {l['views_por_dia']} | {l['porcentagem_assistida_youtube'] or '—'} | {l['tema']} |\n")
            ap = DATA / "aprendizados_3d.md"
            if ap.exists():
                f.write("\n" + ap.read_text(encoding="utf-8"))
    log(f"Pronto: {len(linhas)} vídeos do pipeline com dados.")


if __name__ == "__main__":
    main()
