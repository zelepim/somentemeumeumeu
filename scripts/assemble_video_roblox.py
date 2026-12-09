#!/usr/bin/env python3
"""
Monta a versão "estilo Roblox" do vídeo: os dois personagens blocados
sentados no banco (scripts/roblox_character.py), parados/balançando,
com a MESMA narração e legenda palavra-a-palavra já geradas por
generate_audio.py a partir do MESMO roteiro (output/script.json) usado
na versão com fotos reais (assemble_video.py) — só muda a parte visual.

Diferente da versão com fotos, aqui não há troca de cenário por cena:
o fundo é fixo (igual ao formato real desses vídeos "storytime"), e só
os personagens têm uma animação sutil (balanço + piscadas), renderizada
como poucos segundos de frames e repetida em loop pelo ffmpeg até
cobrir a narração inteira — bem mais leve que renderizar frame a frame
a narração inteira.
"""
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from assemble_video import burn_subtitles_and_audio  # reaproveita a queima de legenda+áudio
from roblox_character import render_idle_frames

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"
FRAMES_DIR = OUTPUT_DIR / "roblox_frames"

FPS = 25
LOOP_SECONDS = 3.0  # duração da animação curta que é repetida em loop


def get_audio_duration(audio_path: pathlib.Path) -> float:
    # duplicado de generate_audio.py (não importamos de lá para não
    # precisar do edge-tts só para medir a duração de um arquivo já
    # pronto — mantém este script independente)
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


def build_idle_loop_clip(out_path: pathlib.Path) -> None:
    n_frames = max(int(round(LOOP_SECONDS * FPS)), 1)
    print(f"[assemble_video_roblox] Renderizando {n_frames} frames de animação (loop de {LOOP_SECONDS}s)...")
    render_idle_frames(n_frames, FPS, FRAMES_DIR)

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-framerate", str(FPS),
            "-i", str(FRAMES_DIR / "frame_%04d.png"),
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-pix_fmt", "yuv420p",
            str(out_path),
        ],
        check=True, capture_output=True, text=True,
    )


def loop_clip_to_duration(loop_path: pathlib.Path, duration: float, out_path: pathlib.Path) -> None:
    """Repete o clipe curto em loop até cobrir a duração do áudio,
    usando -stream_loop (muito mais rápido que re-renderizar frames)."""
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-stream_loop", "-1",
            "-i", str(loop_path),
            "-t", str(duration),
            "-c", "copy",
            str(out_path),
        ],
        check=True, capture_output=True, text=True,
    )


def main() -> None:
    audio_path = OUTPUT_DIR / "narration.mp3"
    srt_path = OUTPUT_DIR / "subtitles.srt"

    for required in (audio_path, srt_path):
        if not required.exists():
            print(f"ERRO: {required} não encontrado. Rode generate_script.py e generate_audio.py primeiro.", file=sys.stderr)
            sys.exit(1)

    duration = get_audio_duration(audio_path)
    print(f"[assemble_video_roblox] Duração do áudio: {duration:.1f}s")

    idle_loop_path = OUTPUT_DIR / "roblox_idle_loop.mp4"
    build_idle_loop_clip(idle_loop_path)

    looped_path = OUTPUT_DIR / "roblox_looped.mp4"
    loop_clip_to_duration(idle_loop_path, duration, looped_path)

    final_path = OUTPUT_DIR / "final_roblox.mp4"
    burn_subtitles_and_audio(str(looped_path), audio_path, srt_path, final_path)
    print(f"[assemble_video_roblox] Vídeo final salvo em {final_path}")


if __name__ == "__main__":
    main()
