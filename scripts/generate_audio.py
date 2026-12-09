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


async def synthesize(text: str, out_path: pathlib.Path) -> list[dict]:
    """Gera o áudio e retorna a lista de word-boundaries do edge-tts
    (usadas para alinhar as legendas ao áudio real)."""
    communicate = edge_tts.Communicate(text, VOICE, rate="+0%")
    boundaries = []
    with open(out_path, "wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                boundaries.append(chunk)
    return boundaries


def build_srt(narration: str, boundaries: list[dict], srt_path: pathlib.Path) -> None:
    """Agrupa o texto em legendas por frase. Usa a duração total real
    do áudio (a partir do último word-boundary do edge-tts) para
    distribuir o tempo de cada frase proporcionalmente ao seu tamanho
    em caracteres — simples e suficientemente preciso para legendas
    de frase inteira (diferente de legenda palavra-a-palavra)."""
    sentences = split_sentences(narration)
    if not boundaries or not sentences:
        srt_path.write_text("", encoding="utf-8")
        return

    total_duration = boundaries[-1]["offset"] / 10_000_000 + boundaries[-1]["duration"] / 10_000_000
    avg_per_char = total_duration / max(len(narration), 1)

    srt_lines = []
    cursor = 0
    for idx, sentence in enumerate(sentences, start=1):
        start_time = cursor * avg_per_char
        cursor += len(sentence) + 1
        end_time = cursor * avg_per_char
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
    boundaries = asyncio.run(synthesize(narration, audio_path))
    print(f"[generate_audio] Áudio salvo em {audio_path}")

    build_srt(narration, boundaries, srt_path)
    print(f"[generate_audio] Legendas salvas em {srt_path}")


if __name__ == "__main__":
    main()
