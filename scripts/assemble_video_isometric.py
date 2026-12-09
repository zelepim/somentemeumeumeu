#!/usr/bin/env python3
"""
Monta a versão "infográfico 3D isométrico" do vídeo: pra cada CENA do
roteiro, desenha um cenário no estilo visto em vídeos de
dados/curiosidades (campo em grade isométrica, 1-2 objetos baixo-poli
genéricos escolhidos pelas palavras-chave da cena, plaquinha com o
título) — ver scripts/isometric_scene.py.

Diferente da primeira versão (que usava uma imagem estática por cena
com zoom Ken Burns), agora cada cena tem um PERSONAGEM ANIMADO andando
de um lado a outro e "interagindo" (gesto de braço) perto dos objetos.
A animação é renderizada como um loop curto (poucos segundos de
frames) e depois repetida/esticada via ffmpeg até cobrir a duração
real daquela cena — a mesma técnica usada no pipeline "estilo Roblox",
bem mais leve que renderizar frame a frame a cena inteira.

Reaproveita a MESMA narração/legenda de generate_audio.py e a MESMA
concatenação + queima de legenda/áudio de assemble_video.py.
"""
import json
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from assemble_video import (  # reaproveita o que já existe
    FPS,
    HEIGHT,
    OUTPUT_DIR,
    SCENES_DIR,
    WIDTH,
    burn_subtitles_and_audio,
    concat_scenes,
)
from assemble_video_roblox import loop_clip_to_duration  # reaproveita o helper de "esticar" o loop
from isometric_scene import render_scene_frames

# Usa o MESMO fps do resto do pipeline (25) — não só por consistência:
# o TikTok rejeita vídeo com frame rate "estranho"/baixo demais
# (erro "frame_rate_check_failed"), então não dá pra economizar
# renderizando a 15fps como numa primeira tentativa.
FRAMES_FPS = FPS
LOOP_SECONDS = 4.0  # igual ao PACE_PERIOD_S do isometric_scene.py (ida-e-volta completa)


def build_scene_loop_clip(image_query: str, title: str, frames_dir: pathlib.Path, loop_path: pathlib.Path) -> None:
    # Os frames são desenhados na resolução "upscale" (maior, pra dar
    # qualidade), mas o vídeo final precisa sair exatamente em
    # WIDTH x HEIGHT (igual ao que build_scene_clip() já produz pro
    # pipeline "fotos reais") — senão concat_scenes()/burn_subtitles_and_audio()
    # recebem um vídeo com resolução errada.
    render_scene_frames(image_query, title, frames_dir, fps=FRAMES_FPS, loop_seconds=LOOP_SECONDS)
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-framerate", str(FRAMES_FPS),
            "-i", str(frames_dir / "frame_%04d.png"),
            "-vf",
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-pix_fmt", "yuv420p",
            str(loop_path),
        ],
        check=True, capture_output=True, text=True,
    )


def main() -> None:
    script_path = OUTPUT_DIR / "script.json"
    timeline_path = OUTPUT_DIR / "timeline.json"
    audio_path = OUTPUT_DIR / "narration.mp3"
    srt_path = OUTPUT_DIR / "subtitles.srt"

    for required in (script_path, timeline_path, audio_path, srt_path):
        if not required.exists():
            print(f"ERRO: {required} não encontrado. Rode os passos anteriores primeiro.", file=sys.stderr)
            sys.exit(1)

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    title = script_data["title"]
    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    SCENES_DIR.mkdir(parents=True, exist_ok=True)

    scene_clip_paths = []
    for scene in timeline:
        idx = scene["index"]
        duration = max(scene["end"] - scene["start"], 0.5)
        frames_dir = SCENES_DIR / f"iso_frames_{idx:03d}"
        loop_path = SCENES_DIR / f"iso_loop_{idx:03d}.mp4"
        clip_path = SCENES_DIR / f"iso_scene_{idx:03d}.mp4"

        print(f"[assemble_video_isometric] Cena {idx}: '{scene['image_query']}' ({duration:.1f}s) — renderizando animação...")
        build_scene_loop_clip(scene["image_query"], title, frames_dir, loop_path)
        loop_clip_to_duration(loop_path, duration, clip_path)
        scene_clip_paths.append(clip_path)

    concatenated_path = OUTPUT_DIR / "iso_concatenated.mp4"
    print(f"[assemble_video_isometric] Concatenando {len(scene_clip_paths)} cenas...")
    concat_scenes(scene_clip_paths, concatenated_path)

    final_path = OUTPUT_DIR / "final_isometric.mp4"
    burn_subtitles_and_audio(str(concatenated_path), audio_path, srt_path, final_path)
    print(f"[assemble_video_isometric] Vídeo final salvo em {final_path}")


if __name__ == "__main__":
    main()
