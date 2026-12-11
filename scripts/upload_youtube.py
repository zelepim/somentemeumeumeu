#!/usr/bin/env python3
"""
Sobe o vídeo final para o YouTube via YouTube Data API v3.

Autenticação: usa um refresh token OAuth2 gerado uma única vez
manualmente (veja README.md, seção "Gerar refresh token do YouTube").
Não há login interativo aqui — isso é o que permite rodar sem
supervisão dentro do GitHub Actions.

Variáveis de ambiente necessárias:
  YOUTUBE_CLIENT_ID
  YOUTUBE_CLIENT_SECRET
  YOUTUBE_REFRESH_TOKEN
  YOUTUBE_PRIVACY_STATUS   (opcional: "private" | "unlisted" | "public", padrão "private")
"""
import json
import os
import pathlib
import sys

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def build_youtube_client():
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    missing = [name for name, val in [
        ("YOUTUBE_CLIENT_ID", client_id),
        ("YOUTUBE_CLIENT_SECRET", client_secret),
        ("YOUTUBE_REFRESH_TOKEN", refresh_token),
    ] if not val]
    if missing:
        print(f"ERRO: faltam variáveis de ambiente: {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds)


def upload_video(youtube, video_path: pathlib.Path, thumbnail_path: pathlib.Path, script_data: dict) -> str:
    # usa "or" em vez do default do .get(): no GitHub Actions, um secret
    # não configurado ainda chega aqui como string vazia (não ausente),
    # então .get(..., "private") sozinho não pegaria esse caso
    privacy_status = os.environ.get("YOUTUBE_PRIVACY_STATUS") or "private"

    # permite diferenciar o título do pipeline Roblox do pipeline com
    # fotos reais (ex.: " (Roblox)") sem duplicar lógica de upload
    title_suffix = os.environ.get("TITLE_SUFFIX") or ""
    title = (script_data["title"] + title_suffix)[:100]

    body = {
        "snippet": {
            "title": title,
            "description": script_data["description"],
            "tags": script_data.get("tags", []),
            "categoryId": "27",  # Educação
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    # agendamento: com YOUTUBE_PUBLISH_AT (ISO 8601, ex.: 2026-12-11T15:00:00Z)
    # o vídeo sobe privado e o próprio YouTube o deixa público nessa hora
    publicar_em = (os.environ.get("YOUTUBE_PUBLISH_AT") or "").strip()
    if publicar_em:
        body["status"]["privacyStatus"] = "private"
        body["status"]["publishAt"] = publicar_em
        print(f"[upload_youtube] Agendado para ficar público em {publicar_em}")

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"[upload_youtube] Upload: {int(status.progress() * 100)}%")

    video_id = response["id"]
    print(f"[upload_youtube] Vídeo publicado: https://youtu.be/{video_id}")

    if thumbnail_path.exists():
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png"),
        ).execute()
        print("[upload_youtube] Thumbnail customizada aplicada.")

    return video_id


def main() -> None:
    # VIDEO_PATH/THUMBNAIL_PATH permitem reaproveitar este script para
    # publicar a versão "estilo Roblox" (gerada por
    # assemble_video_roblox.py em vez de assemble_video.py), que usa o
    # mesmo roteiro mas arquivos de saída diferentes
    script_path = OUTPUT_DIR / "script.json"
    video_path = pathlib.Path(os.environ.get("VIDEO_PATH") or (OUTPUT_DIR / "final.mp4"))
    thumbnail_path = pathlib.Path(os.environ.get("THUMBNAIL_PATH") or (OUTPUT_DIR / "thumbnail.png"))

    if not script_path.exists() or not video_path.exists():
        print(f"ERRO: {script_path} ou {video_path} não encontrados.", file=sys.stderr)
        sys.exit(1)

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    youtube = build_youtube_client()
    upload_video(youtube, video_path, thumbnail_path, script_data)


if __name__ == "__main__":
    main()
