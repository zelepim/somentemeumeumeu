#!/usr/bin/env python3
"""
Converte o roteiro (dividido em cenas) em um único áudio narrado,
usando edge-tts (gratuito, vozes neurais da Microsoft).

Também gera:
  - output/subtitles.srt  -> legendas PALAVRA-A-PALAVRA (poucas
                             palavras por vez), sincronizadas com o
                             tempo real da fala via transcrição do
                             próprio áudio (faster-whisper)
  - output/timeline.json  -> início/fim (em segundos) de cada CENA,
                             usado por assemble_video.py para saber
                             quanto tempo cada imagem de fundo fica na
                             tela (não precisa da mesma precisão
                             palavra-a-palavra: estimativa proporcional
                             por tamanho de texto é suficiente aqui)
"""
import asyncio
import json
import os
import pathlib
import subprocess
import sys
import urllib.request

import edge_tts
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"

# Voz em português do Brasil. Trocada de pt-BR-AntonioNeural pra essa
# (mais nova, lançada depois das duas originais do edge-tts) após o
# usuário reportar a narração como "nada chamativa" — a Microsoft só
# oferece vozes "neurais" padrão aqui (sem estilos emocionais tipo
# "animado"/"cheerful" que a Azure vende separadamente), então o teto
# de melhoria "de graça" é trocar de voz + ajustar ritmo/tom abaixo.
# Não dá pra validar entonação sem ouvir — isso o usuário precisa
# confirmar no próximo vídeo. Outras opções, se essa não agradar:
# pt-BR-FranciscaNeural (feminina, mais antiga/neutra),
# pt-BR-MacerioMultilingualNeural (masculina, mais nova).
VOICE = "pt-BR-ThalitaNeural"

# Quantas palavras aparecem por legenda de cada vez (estilo "legenda dinâmica")
WORDS_PER_CAPTION = 3


ELEVENLABS_MODEL = "eleven_multilingual_v2"  # modelo com melhor suporte a português


def synthesize_elevenlabs(text: str, out_path: pathlib.Path) -> bool:
    """Gera a narração via API da ElevenLabs (paga, vozes bem mais
    naturais/expressivas que o edge-tts gratuito) quando
    ELEVENLABS_API_KEY e ELEVENLABS_VOICE_ID estão configuradas (ver
    README.md). Retorna False em qualquer falha — sem chave, chave
    inválida, erro de rede, etc. — pro chamador cair no fallback
    gratuito (edge-tts), seguindo o mesmo padrão de robustez do resto
    do projeto: nenhum provedor externo pode quebrar o pipeline
    sozinho."""
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    voice_id = os.environ.get("ELEVENLABS_VOICE_ID")
    if not api_key or not voice_id:
        return False

    try:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        payload = json.dumps({
            "text": text,
            "model_id": ELEVENLABS_MODEL,
            "voice_settings": {
                # stability mais baixa + style mais alto = entonação mais
                # variada/expressiva (menos "robotizada"), foi exatamente
                # o que o usuário pediu pra narração
                "stability": 0.4,
                "similarity_boost": 0.8,
                "style": 0.6,
                "use_speaker_boost": True,
            },
        }).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload, method="POST",
            headers={
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            audio_bytes = resp.read()
        if not audio_bytes:
            raise RuntimeError("resposta vazia da API")
        out_path.write_bytes(audio_bytes)
        return True
    except Exception as exc:
        print(f"[generate_audio] Aviso: ElevenLabs falhou ({exc}) — usando edge-tts gratuito.", file=sys.stderr)
        return False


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
    preenchidos (foi exatamente isso que quebrou numa execução
    anterior)."""
    # +15% de ritmo: narração mais rápida/com mais energia, prende mais
    # atenção em formato curto (Shorts/Reels) do que o ritmo neutro
    voices_to_try = [VOICE, "pt-BR-AntonioNeural"]  # fallback se a voz nova não existir no edge-tts
    last_error = None
    for voice in voices_to_try:
        try:
            communicate = edge_tts.Communicate(text, voice, rate="+15%", pitch="+2Hz")
            with open(out_path, "wb") as audio_file:
                wrote_audio = False
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio_file.write(chunk["data"])
                        wrote_audio = True
            if not wrote_audio:
                raise RuntimeError("nenhum áudio retornado pelo edge-tts")
            if voice != VOICE:
                print(f"[generate_audio] Aviso: voz '{VOICE}' falhou, usando fallback '{voice}'.", file=sys.stderr)
            return
        except Exception as exc:
            last_error = exc
            print(f"[generate_audio] Aviso: voz '{voice}' falhou ({exc}).", file=sys.stderr)
    raise RuntimeError(f"Não foi possível gerar narração com nenhuma voz testada: {last_error}")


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


def build_scene_timeline(scenes: list[dict], total_duration: float) -> list[dict]:
    """Distribui o tempo total do áudio entre as CENAS (não palavras),
    proporcional ao tamanho em caracteres do texto de cada uma — usado
    só para saber quanto tempo cada imagem de fundo fica na tela, onde
    um pequeno desalinhamento não é perceptível."""
    full_text = " ".join(s["narration"] for s in scenes)
    avg_per_char = total_duration / max(len(full_text), 1)

    timeline = []
    cursor_chars = 0
    for idx, scene in enumerate(scenes, start=1):
        start_time = cursor_chars * avg_per_char
        cursor_chars += len(scene["narration"]) + 1
        end_time = min(cursor_chars * avg_per_char, total_duration)
        timeline.append({
            "index": idx,
            "narration": scene["narration"],
            "image_query": scene["image_query"],
            "start": round(start_time, 3),
            "end": round(end_time, 3),
        })
    return timeline


def load_audio_as_array(audio_path: pathlib.Path, sample_rate: int = 16000) -> np.ndarray:
    """Decodifica o áudio para PCM float32 mono via ffmpeg, em vez de
    deixar o faster-whisper decodificar sozinho (ele usa a biblioteca
    PyAV internamente). Numa execução real em produção isso quebrou com
    "open() got an unexpected keyword argument 'metadata_errors'" —
    incompatibilidade entre a versão do pacote av instalada e o que o
    faster-whisper espera. Passando um array numpy já pronto, o
    faster-whisper pula esse caminho de decodificação (só decodifica
    via av quando recebe um caminho de arquivo)."""
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(audio_path),
        "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-",
    ]
    result = subprocess.run(cmd, capture_output=True, check=True)
    return np.frombuffer(result.stdout, dtype=np.float32)


def transcribe_word_timestamps(audio_path: pathlib.Path) -> list[dict]:
    """Transcreve o áudio já gerado com faster-whisper para obter o
    tempo real de início/fim de cada palavra falada. Isso é bem mais
    confiável que os marcadores de palavra do edge-tts (já vimos eles
    virem vazios numa execução anterior). Retorna lista vazia em
    qualquer falha, para o chamador cair num fallback proporcional."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("[generate_audio] faster-whisper não disponível — "
              "legendas vão usar estimativa proporcional em vez de tempo real.", file=sys.stderr)
        return []

    try:
        audio_array = load_audio_as_array(audio_path)
        model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(audio_array, language="pt", word_timestamps=True)
        words = []
        for segment in segments:
            for w in segment.words or []:
                word_text = (w.word or "").strip()
                if word_text:
                    words.append({"word": word_text, "start": w.start, "end": w.end})
        return words
    except Exception as exc:
        print(f"[generate_audio] Aviso: transcrição falhou ({exc}) — "
              f"legendas vão usar estimativa proporcional.", file=sys.stderr)
        return []


def build_word_level_timed_words(full_narration: str, audio_path: pathlib.Path, total_duration: float) -> list[dict]:
    """Retorna uma lista de {"word", "start", "end"} para cada palavra
    do roteiro ORIGINAL (não da transcrição), com os tempos reais
    obtidos via transcrição do áudio quando possível.

    Usamos o texto original (não o transcrito) para exibir na tela,
    porque a transcrição pode errar acentuação/pontuação — só usamos
    os TEMPOS da transcrição, mapeando por posição. Se a contagem de
    palavras da transcrição vier muito diferente do roteiro original
    (sinal de que algo saiu errado), descartamos e caímos no fallback
    proporcional por caractere."""
    original_words = full_narration.split()
    if not original_words:
        return []

    whisper_words = transcribe_word_timestamps(audio_path)

    count_diff = abs(len(whisper_words) - len(original_words))
    tolerance = max(3, int(len(original_words) * 0.15))
    if whisper_words and count_diff <= tolerance:
        n = min(len(whisper_words), len(original_words))
        timed = [
            {"word": original_words[i], "start": whisper_words[i]["start"], "end": whisper_words[i]["end"]}
            for i in range(n)
        ]
        # se a transcrição tiver vindo com menos palavras, cobre o resto
        # proporcionalmente no tempo restante, para não perder texto
        if n < len(original_words):
            remaining = original_words[n:]
            start = timed[-1]["end"] if timed else 0.0
            per_word = (total_duration - start) / max(len(remaining), 1)
            for i, word in enumerate(remaining):
                timed.append({
                    "word": word,
                    "start": start + i * per_word,
                    "end": start + (i + 1) * per_word,
                })
        print(f"[generate_audio] Sincronização palavra-a-palavra via transcrição: "
              f"{len(whisper_words)} palavras reconhecidas.")
        return timed

    # fallback: distribui proporcionalmente por caractere (igual ao
    # método antigo, só que por palavra em vez de por cena)
    print("[generate_audio] Usando estimativa proporcional para as legendas "
          "(transcrição indisponível ou contagem de palavras muito diferente).")
    full_text = " ".join(original_words)
    avg_per_char = total_duration / max(len(full_text), 1)
    timed = []
    cursor = 0
    for word in original_words:
        start = cursor * avg_per_char
        cursor += len(word) + 1
        end = min(cursor * avg_per_char, total_duration)
        timed.append({"word": word, "start": start, "end": end})
    return timed


def build_caption_srt(timed_words: list[dict], srt_path: pathlib.Path, words_per_caption: int = WORDS_PER_CAPTION) -> None:
    srt_lines = []
    idx = 1
    for i in range(0, len(timed_words), words_per_caption):
        group = timed_words[i:i + words_per_caption]
        start = group[0]["start"]
        end = group[-1]["end"]
        text = " ".join(w["word"] for w in group)
        srt_lines.append(str(idx))
        srt_lines.append(f"{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}")
        srt_lines.append(text)
        srt_lines.append("")
        idx += 1
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")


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

    if synthesize_elevenlabs(full_narration, audio_path):
        print("[generate_audio] Narração gerada via ElevenLabs.")
    else:
        print(f"[generate_audio] Gerando narração com a voz {VOICE} (edge-tts, gratuito)...")
        asyncio.run(synthesize(full_narration, audio_path))
    print(f"[generate_audio] Áudio salvo em {audio_path}")

    duration = get_audio_duration(audio_path)
    print(f"[generate_audio] Duração real do áudio: {duration:.1f}s")

    timeline = build_scene_timeline(scenes, duration)
    timeline_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[generate_audio] Timeline de {len(timeline)} cenas salva em {timeline_path}")

    timed_words = build_word_level_timed_words(full_narration, audio_path, duration)
    if not timed_words:
        print("ERRO: não foi possível gerar nenhuma legenda.", file=sys.stderr)
        sys.exit(1)

    build_caption_srt(timed_words, srt_path)
    if srt_path.stat().st_size == 0:
        print("ERRO: legendas ficaram vazias — abortando antes de gerar um vídeo quebrado.", file=sys.stderr)
        sys.exit(1)
    print(f"[generate_audio] Legendas salvas em {srt_path} ({len(timed_words)} palavras)")


if __name__ == "__main__":
    main()
