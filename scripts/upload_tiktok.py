"""
Publica o vídeo final no TikTok via Content Posting API (Direct Post).

Reaproveita o vídeo já montado por assemble_video.py (ou as variantes
_roblox / _isometric) e o título do roteiro gerado por generate_script.py.

Particularidade importante do TikTok: o refresh_token é ROTATIVO — a cada
troca por um access_token novo, o antigo refresh_token é invalidado e um
novo é emitido (válido por 180 dias a partir do uso). Por isso, depois de
publicar com sucesso, este script tenta reescrever o secret
TIKTOK_REFRESH_TOKEN do próprio repositório no GitHub com o valor novo,
usando um Personal Access Token guardado em GH_PAT_FOR_SECRETS. Se esse
PAT não estiver configurado (ou a atualização falhar por qualquer motivo),
o vídeo ainda é publicado normalmente — só que o próximo run vai falhar
ao tentar renovar o token, porque o secret ficou desatualizado. Nesse
caso, o aviso aparece no log pedindo pra gerar um novo refresh_token
manualmente (mesmo fluxo OAuth do setup inicial).

Como as outras integrações do projeto (ElevenLabs, YouTube), qualquer
falha aqui é não-fatal pro pipeline: imprime um aviso e sai sem lançar
exceção, pra não derrubar a geração/publicação no YouTube por causa do
TikTok.
"""

import base64
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

OUTPUT_DIR = pathlib.Path(os.environ.get("OUTPUT_DIR") or "output")

TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
CREATOR_INFO_URL = "https://open.tiktokapis.com/v2/post/publish/creator_info/query/"
INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
# Modo "rascunho": o vídeo vai para a caixa de entrada do TikTok e o dono da
# conta conclui a postagem no app (pode ser pública mesmo sem app auditado).
INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"

# Ordem de preferência de privacidade. Enquanto o app não passa pela
# auditoria da TikTok, a própria plataforma restringe a visibilidade dos
# posts (normalmente só o autor vê), mesmo pedindo PUBLIC_TO_EVERYONE —
# então pedimos o mais aberto disponível e deixamos a TikTok aplicar a
# restrição dela.
PRIVACY_PREFERENCE = [
    os.environ.get("TIKTOK_PRIVACY_LEVEL") or "",
    "PUBLIC_TO_EVERYONE",
    "MUTUAL_FOLLOW_FRIENDS",
    "FOLLOWER_OF_CREATOR",
    "SELF_ONLY",
]

MAX_SINGLE_CHUNK_BYTES = 64 * 1000 * 1000  # 64MB, limite de chunk único
CHUNK_SIZE_FOR_LARGE_VIDEOS = 50 * 1000 * 1000  # 50MB por chunk em vídeos grandes


def _read_http_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read().decode("utf-8", errors="replace")
    except Exception:
        return "(sem corpo de resposta)"


def _post_json(url: str, payload: dict, access_token: str | None = None, timeout: int = 60) -> dict:
    headers = {"Content-Type": "application/json; charset=UTF-8"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST", headers=headers
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = _read_http_error_body(exc)
        raise RuntimeError(f"HTTP {exc.code} ao chamar {url}: {body}") from None


def _post_form(url: str, fields: dict, timeout: int = 60) -> dict:
    import urllib.parse as _uparse

    body = _uparse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = _read_http_error_body(exc)
        raise RuntimeError(f"HTTP {exc.code} ao chamar {url}: {body}") from None


def refresh_access_token(client_key: str, client_secret: str, refresh_token: str) -> dict:
    """Troca o refresh_token atual por um access_token novo (e um refresh_token novo)."""
    data = _post_form(
        TOKEN_URL,
        {
            "client_key": client_key,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
    )
    if "access_token" not in data:
        raise RuntimeError(f"Falha ao renovar access_token: {data}")
    return data


def query_creator_info(access_token: str) -> dict:
    result = _post_json(CREATOR_INFO_URL, {}, access_token=access_token)
    if result.get("error", {}).get("code") not in (None, "ok"):
        raise RuntimeError(f"Falha ao consultar creator_info: {result}")
    return result["data"]


def pick_privacy_level(options: list) -> str:
    for candidate in PRIVACY_PREFERENCE:
        if candidate and candidate in options:
            return candidate
    if options:
        return options[0]
    raise RuntimeError("Nenhuma privacy_level_options retornada pela TikTok.")


def init_direct_post(access_token: str, title: str, video_size: int, privacy_level: str) -> dict:
    if video_size <= MAX_SINGLE_CHUNK_BYTES:
        chunk_size = video_size
        total_chunk_count = 1
    else:
        chunk_size = CHUNK_SIZE_FOR_LARGE_VIDEOS
        total_chunk_count = video_size // chunk_size
        if video_size % chunk_size != 0:
            total_chunk_count += 1

    payload = {
        "post_info": {
            "title": title[:2200],
            "privacy_level": privacy_level,
            "disable_duet": False,
            "disable_comment": False,
            "disable_stitch": False,
        },
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunk_count,
        },
    }
    result = _post_json(INIT_URL, payload, access_token=access_token)
    if result.get("error", {}).get("code") != "ok":
        raise RuntimeError(f"Falha ao iniciar publicação: {result}")
    return result["data"]


def _source_info(video_size: int) -> dict:
    if video_size <= MAX_SINGLE_CHUNK_BYTES:
        chunk_size, total = video_size, 1
    else:
        chunk_size = CHUNK_SIZE_FOR_LARGE_VIDEOS
        total = video_size // chunk_size + (1 if video_size % chunk_size else 0)
    return {"source": "FILE_UPLOAD", "video_size": video_size, "chunk_size": chunk_size, "total_chunk_count": total}


def init_inbox_upload(access_token: str, video_size: int) -> dict:
    result = _post_json(INBOX_INIT_URL, {"source_info": _source_info(video_size)}, access_token=access_token)
    if result.get("error", {}).get("code") != "ok":
        raise RuntimeError(f"Falha ao iniciar envio para a caixa de entrada: {result}")
    return result["data"]


def upload_video_file(upload_url: str, video_path: pathlib.Path, video_size: int) -> None:
    chunk_size = min(video_size, CHUNK_SIZE_FOR_LARGE_VIDEOS if video_size > MAX_SINGLE_CHUNK_BYTES else video_size)
    with open(video_path, "rb") as f:
        offset = 0
        while offset < video_size:
            remaining = video_size - offset
            this_chunk = min(chunk_size, remaining)
            # Garante que o último chunk absorva qualquer sobra, em vez de
            # criar um chunk menor que 5MB (não permitido pela TikTok).
            if remaining - this_chunk < 5 * 1000 * 1000 and remaining != this_chunk:
                this_chunk = remaining
            chunk_bytes = f.read(this_chunk)
            last_byte = offset + len(chunk_bytes) - 1
            req = urllib.request.Request(
                upload_url,
                data=chunk_bytes,
                method="PUT",
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk_bytes)),
                    "Content-Range": f"bytes {offset}-{last_byte}/{video_size}",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=300) as resp:
                    resp.read()
            except urllib.error.HTTPError as exc:
                body = _read_http_error_body(exc)
                raise RuntimeError(f"HTTP {exc.code} ao enviar chunk do vídeo: {body}") from None
            offset += len(chunk_bytes)


def poll_status(access_token: str, publish_id: str, attempts: int = 10, delay_s: int = 6) -> dict:
    for _ in range(attempts):
        result = _post_json(STATUS_URL, {"publish_id": publish_id}, access_token=access_token)
        data = result.get("data", {})
        status = data.get("status")
        if status in ("PUBLISH_COMPLETE", "FAILED", "SEND_TO_USER_INBOX"):
            return data
        time.sleep(delay_s)
    return {"status": "TIMEOUT"}


def update_refresh_token_secret(new_refresh_token: str, nome_secret: str = "TIKTOK_REFRESH_TOKEN") -> bool:
    """Grava um valor num secret do repositório (padrão: TIKTOK_REFRESH_TOKEN),
    usando o PAT GH_PAT_FOR_SECRETS."""
    pat = os.environ.get("GH_PAT_FOR_SECRETS")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not pat or not repo:
        print(
            "[upload_tiktok] Aviso: GH_PAT_FOR_SECRETS não configurado — "
            "não foi possível salvar o novo refresh_token automaticamente. "
            "O próximo run provavelmente vai falhar ao renovar o token.",
            file=sys.stderr,
        )
        return False
    try:
        from nacl import encoding, public
    except ImportError:
        print(
            "[upload_tiktok] Aviso: biblioteca PyNaCl ausente — não foi possível "
            "criptografar o novo refresh_token para salvar como secret.",
            file=sys.stderr,
        )
        return False

    api_base = f"https://api.github.com/repos/{repo}/actions/secrets"
    req = urllib.request.Request(
        f"{api_base}/public-key",
        headers={"Authorization": f"Bearer {pat}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        key_data = json.loads(resp.read().decode("utf-8"))

    public_key = public.PublicKey(key_data["key"].encode("utf-8"), encoding.Base64Encoder())
    sealed_box = public.SealedBox(public_key)
    encrypted = sealed_box.encrypt(new_refresh_token.encode("utf-8"))
    encrypted_b64 = base64.b64encode(encrypted).decode("utf-8")

    body = json.dumps({"encrypted_value": encrypted_b64, "key_id": key_data["key_id"]}).encode("utf-8")
    req = urllib.request.Request(
        f"{api_base}/{nome_secret}",
        data=body,
        method="PUT",
        headers={
            "Authorization": f"Bearer {pat}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()
    return True


def renovar_somente() -> int:
    """Só renova o token (sem publicar nada) e salva o refresh_token novo no
    secret. Usado pelo workflow tiktok_renovar_token.yml para testar a
    configuração e manter o token sempre válido. Retorna o código de saída
    (diferente de 0 quando o token está inválido, pra run ficar vermelha)."""
    client_key = os.environ.get("TIKTOK_CLIENT_KEY")
    client_secret = os.environ.get("TIKTOK_CLIENT_SECRET")
    refresh_token = os.environ.get("TIKTOK_REFRESH_TOKEN")
    if not client_key or not client_secret or not refresh_token:
        print("[upload_tiktok] ERRO: TIKTOK_CLIENT_KEY/CLIENT_SECRET/REFRESH_TOKEN não configurados.", file=sys.stderr)
        return 1
    try:
        token_data = refresh_access_token(client_key, client_secret, refresh_token)
    except Exception as exc:
        print(
            f"[upload_tiktok] ERRO: o refresh_token atual não funciona mais ({exc}). "
            "Refaça o login do TikTok (oauth-callback) e rode o workflow de troca de código.",
            file=sys.stderr,
        )
        return 1
    new_refresh_token = token_data.get("refresh_token", refresh_token)
    dias = int(token_data.get("refresh_expires_in", 0)) // 86400
    print(f"[upload_tiktok] Token renovado. O refresh_token vale por mais ~{dias} dias.")
    if new_refresh_token == refresh_token:
        print("[upload_tiktok] O TikTok devolveu o mesmo refresh_token; nada a salvar.")
        return 0
    try:
        salvo = update_refresh_token_secret(new_refresh_token)
    except urllib.error.HTTPError as exc:
        dica = " O token GH_PAT_FOR_SECRETS precisa da permissão 'Secrets: Read and write' neste repositório." if exc.code in (401, 403, 404) else ""
        print(f"[upload_tiktok] ERRO: o GitHub recusou salvar o secret (HTTP {exc.code}).{dica}", file=sys.stderr)
        return 1
    if salvo:
        print("[upload_tiktok] Secret TIKTOK_REFRESH_TOKEN atualizado.")
        return 0
    print("[upload_tiktok] ERRO: não consegui salvar o refresh_token novo (veja o aviso acima).", file=sys.stderr)
    return 1


def main() -> None:
    if "--so-renovar" in sys.argv:
        sys.exit(renovar_somente())

    client_key = os.environ.get("TIKTOK_CLIENT_KEY")
    client_secret = os.environ.get("TIKTOK_CLIENT_SECRET")
    refresh_token = os.environ.get("TIKTOK_REFRESH_TOKEN")
    if not client_key or not client_secret or not refresh_token:
        print(
            "[upload_tiktok] TIKTOK_CLIENT_KEY/CLIENT_SECRET/REFRESH_TOKEN não "
            "configurados — pulando publicação no TikTok.",
            file=sys.stderr,
        )
        return

    video_path = pathlib.Path(os.environ.get("VIDEO_PATH") or (OUTPUT_DIR / "final.mp4"))
    if not video_path.exists():
        print(f"[upload_tiktok] Aviso: vídeo não encontrado em {video_path}, pulando.", file=sys.stderr)
        return

    script_path = OUTPUT_DIR / "script.json"
    title = "Você sabia? #curiosidades #história"
    if script_path.exists():
        try:
            script_data = json.loads(script_path.read_text(encoding="utf-8"))
            base_title = script_data.get("title", "").strip()
            if script_data.get("tiktok_caption"):
                title = script_data["tiktok_caption"].strip()
            elif base_title:
                title = f"{base_title} #curiosidades #historia #shorts"
        except Exception as exc:
            print(f"[upload_tiktok] Aviso: não li o título do script.json ({exc}), usando título padrão.", file=sys.stderr)

    try:
        print("[upload_tiktok] Renovando access_token...")
        token_data = refresh_access_token(client_key, client_secret, refresh_token)
        access_token = token_data["access_token"]
        new_refresh_token = token_data.get("refresh_token", refresh_token)

        modo = (os.environ.get("TIKTOK_MODO") or "direto").strip().lower()
        if modo == "rascunho":
            video_size = video_path.stat().st_size
            print(f"[upload_tiktok] Enviando para a caixa de entrada do TikTok (rascunho, {video_size} bytes)...")
            init_data = init_inbox_upload(access_token, video_size)
            upload_video_file(init_data["upload_url"], video_path, video_size)
            status_data = poll_status(access_token, init_data["publish_id"])
            status = status_data.get("status")
            if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
                print("[upload_tiktok] Rascunho entregue: abra a notificação na caixa de entrada do TikTok e toque em Postar.")
                print(f"[upload_tiktok] Legenda sugerida: {title}")
                resumo = os.environ.get("GITHUB_STEP_SUMMARY")
                if resumo:
                    with open(resumo, "a", encoding="utf-8") as f:
                        f.write("## TikTok: vídeo na sua caixa de entrada\n\n"
                                "Abra o TikTok, toque na notificação do rascunho, cole a legenda abaixo, "
                                "escolha **Todos** em quem pode ver e toque em **Postar**.\n\n"
                                f"```\n{title}\n```\n")
            else:
                print(f"[upload_tiktok] Aviso: status do rascunho não confirmado ({status}): {status_data.get('fail_reason')}", file=sys.stderr)
            if new_refresh_token != refresh_token and update_refresh_token_secret(new_refresh_token):
                print("[upload_tiktok] Secret TIKTOK_REFRESH_TOKEN atualizado para o próximo run.")
            return

        print("[upload_tiktok] Consultando informações do criador...")
        creator_info = query_creator_info(access_token)
        privacy_level = pick_privacy_level(creator_info.get("privacy_level_options", []))
        print(f"[upload_tiktok] Usando privacy_level={privacy_level}")

        video_size = video_path.stat().st_size
        print(f"[upload_tiktok] Iniciando publicação ({video_size} bytes)...")
        try:
            init_data = init_direct_post(access_token, title, video_size, privacy_level)
        except RuntimeError as exc:
            # App ainda não auditado pela TikTok: só pode postar como privado,
            # mesmo que a creator_info tenha oferecido um nível mais aberto.
            # Repete automaticamente com SELF_ONLY em vez de falhar, já que
            # isso se resolve sozinho assim que o app for aprovado (nesse
            # caso o erro simplesmente não vai mais ocorrer).
            if "unaudited_client_can_only_post_to_private_accounts" in str(exc) and privacy_level != "SELF_ONLY":
                print(
                    "[upload_tiktok] App ainda não auditado pela TikTok — "
                    "tentando de novo com privacy_level=SELF_ONLY (postagem privada).",
                    file=sys.stderr,
                )
                privacy_level = "SELF_ONLY"
                init_data = init_direct_post(access_token, title, video_size, privacy_level)
            else:
                raise
        publish_id = init_data["publish_id"]
        upload_url = init_data["upload_url"]

        print("[upload_tiktok] Enviando o vídeo...")
        upload_video_file(upload_url, video_path, video_size)

        print("[upload_tiktok] Aguardando confirmação da TikTok...")
        status_data = poll_status(access_token, publish_id)
        status = status_data.get("status")
        if status == "PUBLISH_COMPLETE":
            print("[upload_tiktok] Publicado com sucesso no TikTok.")
        elif status == "FAILED":
            print(f"[upload_tiktok] Aviso: publicação falhou: {status_data.get('fail_reason')}", file=sys.stderr)
        else:
            print(f"[upload_tiktok] Aviso: status final não confirmado ({status}); publish_id={publish_id}", file=sys.stderr)

        if new_refresh_token != refresh_token:
            if update_refresh_token_secret(new_refresh_token):
                print("[upload_tiktok] Secret TIKTOK_REFRESH_TOKEN atualizado para o próximo run.")
    except Exception as exc:
        print(f"[upload_tiktok] Aviso: publicação no TikTok falhou ({exc}) — pipeline continua normalmente.", file=sys.stderr)


if __name__ == "__main__":
    main()
