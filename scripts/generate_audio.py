#!/usr/bin/env python3
"""
Converte o texto do roteiro em áudio narrado usando edge-tts (gratuito,
vozes neurais da Microsoft, sem necessidade de chave de API).
Também gera um arquivo de legendas .srt com timestamps aproximados
por sentença, usado depois pelo assembler de vídeo.
"""
import asyncio
import json
import pathlib
import re
import subprocess
import sys

import edge_tts

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"

# Voz em português do Brasil, masculina. Alternativa feminina: pt-BR-FranciscaNeural
VOICE = "pt-BR-AntonioNeural"


def split_sentences(text: str) -> list[str]:
    # separa em frases por pontuação, mantendo o delimitador
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p]


def format_srt_timestamp(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


async def synthesize(text: str, out_path: pathlib.Path) -> None:
    """Gera o arquivo de áudio narrado. Não depende dos eventos
    'WordBoundary' do edge-tts para nada essencial, porque esses
    eventos nem sempre vêm preenchidos (varia por voz/texto) — a
    duração real do áudio é medida depois, direto do arquivo, via
    ffprobe (build_srt), que é sempre confiável."""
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


def build_srt(narration: str, total_duration: float, srt_path: pathlib.Path) -> None:
    """Agrupa o texto em legendas por frase, distribuindo o tempo
    proporcionalmente ao tamanho de cada frase em caracteres sobre a
    duração real do áudio (medida via ffprobe) — simples e
    suficientemente preciso para legendas de frase inteira (diferente
    de legenda palavra-a-palavra)."""
    sentences = split_sentences(narration)
    if not sentences or total_duration <= 0:
        srt_path.write_text("", encoding="utf-8")
        return

    avg_per_char = total_duration / max(len(narration), 1)

    srt_lines = []
    cursor = 0
    for idx, sentence in enumerate(sentences, start=1):
        start_time = cursor * avg_per_char
        cursor += len(sentence) + 1
        end_time = min(cursor * avg_per_char, total_duration)
        srt_lines.append(str(idx))
        srt_lines.append(f"{format_srt_timestamp(start_time)} --> {format_srt_timestamp(end_time)}")
        srt_lines.append(sentence.strip())
        srt_lines.append("")

    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")


def main() -> None:
    script_path = OUTPUT_DIR / "script.json"
    if not script_path.exists():
        print("ERRO: output/script.json não encontrado. Rode generate_script.py primeiro.", file=sys.stderr)
        sys.exit(1)

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    narration = script_data["narration"]

    audio_path = OUTPUT_DIR / "narration.mp3"
    srt_path = OUTPUT_DIR / "subtitles.srt"

    print(f"[generate_audio] Gerando narração com a voz {VOICE}...")
    asyncio.run(synthesize(narration, audio_path))
    print(f"[generate_audio] Áudio salvo em {audio_path}")

    duration = get_audio_duration(audio_path)
    print(f"[generate_audio] Duração real do áudio: {duration:.1f}s")

    build_srt(narration, duration, srt_path)
    if srt_path.stat().st_size == 0:
        print("ERRO: legendas ficaram vazias — abortando antes de gerar um vídeo quebrado.", file=sys.stderr)
        sys.exit(1)
    print(f"[generate_audio] Legendas salvas em {srt_path}")


if __name__ == "__main__":
    main()
