#!/usr/bin/env python3
"""
Converte o roteiro (dividido em cenas) em um único áudio narrado,
usando edge-tts (gratuito, vozes neurais da Microsoft).

Também gera:
  - output/subtitles.srt  -> legendas por cena, para queimar no vídeo
  - output/timeline.json  -> início/fim (em segundos) de cada cena,
                             usado por assemble_video.py para saber
                             quanto tempo cada imagem de fundo fica na tela
"""
import asyncio
import json
import pathlib
import subprocess
import sys

import edge_tts

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"

# Voz em português do Brasil, masculina. Alternativa feminina: pt-BR-FranciscaNeural
VOICE = "pt-BR-AntonioNeural"


def format_srt_timestamp(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


async def synthesize(text: str, out_path: pathlib.Path) -> None:
    """Gera o arquivo de áudio narrado para o texto completo (todas as
    cenas concatenadas). A duração real é medida depois via ffprobe,
    em vez de depender de eventos do edge-tts que nem sempre vêm
    preenchidos."""
    communicate = edge_tts.Communicate(text, VOICE, rate="+0%")
    with open(out_path, "wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])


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


def build_timeline_and_srt(scenes: list[dict], total_duration: float, srt_path: pathlib.Path) -> list[dict]:
    """Distribui o tempo total do áudio entre as cenas, proporcional
    ao tamanho (em caracteres) do texto de cada uma — simples e
    suficiente para sincronizar legenda e imagem de fundo por cena."""
    full_text = " ".join(s["narration"] for s in scenes)
    avg_per_char = total_duration / max(len(full_text), 1)

    timeline = []
    srt_lines = []
    cursor_chars = 0
    for idx, scene in enumerate(scenes, start=1):
        start_time = cursor_chars * avg_per_char
        cursor_chars += len(scene["narration"]) + 1  # +1 pelo espaço entre cenas
        end_time = min(cursor_chars * avg_per_char, total_duration)

        timeline.append({
            "index": idx,
            "narration": scene["narration"],
            "image_query": scene["image_query"],
            "start": round(start_time, 3),
            "end": round(end_time, 3),
        })

        srt_lines.append(str(idx))
        srt_lines.append(f"{format_srt_timestamp(start_time)} --> {format_srt_timestamp(end_time)}")
        srt_lines.append(scene["narration"].strip())
        srt_lines.append("")

    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    return timeline


def main() -> None:
    script_path = OUTPUT_DIR / "script.json"
    if not script_path.exists():
        print("ERRO: output/script.json não encontrado. Rode generate_script.py primeiro.", file=sys.stderr)
        sys.exit(1)

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    scenes = script_data["scenes"]
    full_narration = " ".join(s["narration"] for s in scenes)

    audio_path = OUTPUT_DIR / "narration.mp3"
    srt_path = OUTPUT_DIR / "subtitles.srt"
    timeline_path = OUTPUT_DIR / "timeline.json"

    print(f"[generate_audio] Gerando narração com a voz {VOICE}...")
    asyncio.run(synthesize(full_narration, audio_path))
    print(f"[generate_audio] Áudio salvo em {audio_path}")

    duration = get_audio_duration(audio_path)
    print(f"[generate_audio] Duração real do áudio: {duration:.1f}s")

    timeline = build_timeline_and_srt(scenes, duration, srt_path)
    if srt_path.stat().st_size == 0:
        print("ERRO: legendas ficaram vazias — abortando antes de gerar um vídeo quebrado.", file=sys.stderr)
        sys.exit(1)

    timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[generate_audio] Legendas salvas em {srt_path}")
    print(f"[generate_audio] Timeline de {len(timeline)} cenas salva em {timeline_path}")


if __name__ == "__main__":
    main()
