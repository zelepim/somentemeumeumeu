#!/usr/bin/env python3
"""
Monta a versão "infográfico 3D isométrico" do vídeo: pra cada CENA do
roteiro, desenha uma imagem estática no estilo visto em vídeos de
dados/curiosidades (campo em grade isométrica, 1-2 objetos baixo-poli
genéricos escolhidos pelas palavras-chave da cena, plaquinha com o
título) — ver scripts/isometric_scene.py.

Reaproveita a MESMA narração/legenda de generate_audio.py e o MESMO
efeito de zoom (Ken Burns) + concatenação + queima de legenda/áudio de
assemble_video.py — só a origem da imagem de cada cena muda (desenhada
na hora em vez de baixada de um banco de fotos).
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from assemble_video import (  # reaproveita o que já existe
    OUTPUT_DIR,
    SCENES_DIR,
    build_scene_clip,
    burn_subtitles_and_audio,
    concat_scenes,
)
from isometric_scene import render_scene_image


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
        image_path = SCENES_DIR / f"iso_scene_{idx:03d}.jpg"
        clip_path = SCENES_DIR / f"iso_scene_{idx:03d}.mp4"

        render_scene_image(scene["image_query"], title, image_path)
        print(f"[assemble_video_isometric] Cena {idx}: '{scene['image_query']}' ({duration:.1f}s)")
        build_scene_clip(image_path, duration, clip_path, idx)
        scene_clip_paths.append(clip_path)

    concatenated_path = OUTPUT_DIR / "iso_concatenated.mp4"
    print(f"[assemble_video_isometric] Concatenando {len(scene_clip_paths)} cenas...")
    concat_scenes(scene_clip_paths, concatenated_path)

    final_path = OUTPUT_DIR / "final_isometric.mp4"
    burn_subtitles_and_audio(str(concatenated_path), audio_path, srt_path, final_path)
    print(f"[assemble_video_isometric] Vídeo final salvo em {final_path}")


if __name__ == "__main__":
    main()
