#!/usr/bin/env python3
"""
Monta o vídeo final (vertical, 1080x1920) a partir de:
  - output/narration.mp3   (áudio gerado pelo generate_audio.py)
  - output/subtitles.srt   (legendas geradas pelo generate_audio.py)
  - output/script.json     (título, usado na thumbnail)

Fundo: por padrão, gera um gradiente animado proceduralmente via ffmpeg
(sem precisar de nenhuma chave de API nem banco de imagens externo).
Se as variáveis PEXELS_API_KEY estiver definida, tenta baixar um clipe
de banco de vídeo gratuito (Pexels) relacionado ao tema, como fundo
em vez do gradiente — mas o pipeline funciona 100% sem isso.
"""
import json
import os
import pathlib
import subprocess
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"

WIDTH, HEIGHT = 1080, 1920


def get_audio_duration(audio_path: pathlib.Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True, text=True, check=True,
    )
    return float(result.stdout.strip())


def try_download_pexels_clip(topic: str, dest: pathlib.Path) -> bool:
    api_key = os.environ.get("PEXELS_API_KEY")
    if not api_key:
        return False
    try:
        query = urllib.parse.quote(topic.split(" ")[0:3] and " ".join(topic.split(" ")[:3]) or topic)
        url = f"https://api.pexels.com/videos/search?query={query}&orientation=portrait&per_page=1"
        req = urllib.request.Request(url, headers={"Authorization": api_key})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        videos = data.get("videos", [])
        if not videos:
            return False
        video_files = videos[0]["video_files"]
        # pega o arquivo de maior qualidade em retrato
        best = max(video_files, key=lambda f: f.get("height", 0))
        urllib.request.urlretrieve(best["link"], dest)
        return True
    except Exception as exc:  # qualquer falha aqui -> cai no fallback de gradiente
        print(f"[assemble_video] Aviso: download do Pexels falhou ({exc}). Usando gradiente.", file=sys.stderr)
        return False


def build_background(duration: float, topic: str, bg_path: pathlib.Path) -> str:
    """Retorna o caminho do vídeo de fundo pronto (com duração >= duration)."""
    raw_clip = OUTPUT_DIR / "bg_raw.mp4"
    if try_download_pexels_clip(topic, raw_clip):
        # recorta/escala/faz loop do clipe baixado para preencher a duração e o formato vertical
        subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(raw_clip),
                "-t", str(duration),
                "-vf", f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}",
                "-an", str(bg_path),
            ],
            check=True,
        )
        return str(bg_path)

    # Fallback: gradiente animado gerado proceduralmente, sem nenhuma dependência externa
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i",
            (
                f"color=c=0x1a1a2e:s={WIDTH}x{HEIGHT}:d={duration}[base];"
                f"[base]noise=alls=6:allf=t,hue=h=sin(2*PI*t/20)*30:s=1"
            ),
            "-t", str(duration),
            str(bg_path),
        ],
        check=True,
    )
    return str(bg_path)


def burn_subtitles_and_audio(bg_path: str, audio_path: pathlib.Path, srt_path: pathlib.Path, out_path: pathlib.Path) -> None:
    subtitle_style = (
        "FontName=Arial,FontSize=14,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=3,Outline=2,"
        "Alignment=2,MarginV=120"
    )
    # escapa o caminho para o filtro do ffmpeg (necessário no Windows e com caracteres especiais)
    srt_filter_path = str(srt_path).replace("\\", "/").replace(":", "\\:")

    vf = f"subtitles='{srt_filter_path}':force_style='{subtitle_style}'"

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", bg_path,
            "-i", str(audio_path),
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "23",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            str(out_path),
        ],
        check=True,
    )


def main() -> None:
    script_path = OUTPUT_DIR / "script.json"
    audio_path = OUTPUT_DIR / "narration.mp3"
    srt_path = OUTPUT_DIR / "subtitles.srt"

    for required in (script_path, audio_path, srt_path):
        if not required.exists():
            print(f"ERRO: {required} não encontrado. Rode os passos anteriores primeiro.", file=sys.stderr)
            sys.exit(1)

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    duration = get_audio_duration(audio_path)
    print(f"[assemble_video] Duração do áudio: {duration:.1f}s")

    bg_path = OUTPUT_DIR / "background.mp4"
    build_background(duration + 1, script_data.get("topic", script_data["title"]), bg_path)
    print(f"[assemble_video] Fundo pronto: {bg_path}")

    final_path = OUTPUT_DIR / "final.mp4"
    burn_subtitles_and_audio(str(bg_path), audio_path, srt_path, final_path)
    print(f"[assemble_video] Vídeo final salvo em {final_path}")


if __name__ == "__main__":
    main()
