#!/usr/bin/env python3
"""
Gera um roteiro curto de curiosidade histórica usando a API da Anthropic.
Sorteia um tema de uma lista para variar o conteúdo a cada execução,
e evita repetir temas já usados (lê/grava history.json).
"""
import os
import sys
import json
import random
import pathlib
from datetime import datetime, timezone

import anthropic

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"
HISTORY_FILE = ROOT / "data" / "used_topics.json"

TOPIC_POOL = [
    "um evento histórico pouco conhecido que mudou o curso da guerra",
    "uma invenção antiga que era mais avançada do que imaginamos",
    "um erro de tradução que mudou a história",
    "uma cidade perdida redescoberta recentemente",
    "um costume estranho de uma civilização antiga",
    "uma coincidência histórica assustadora",
    "um mistério arqueológico ainda sem explicação",
    "uma decisão política que teve consequência inesperada séculos depois",
    "um animal que mudou o rumo de uma guerra ou expedição",
    "uma doença que mudou o curso da história humana",
    "um objeto antigo com uma função surpreendente",
    "uma lenda que acabou sendo parcialmente verdadeira",
    "um erro de cálculo ou engenharia com consequências históricas",
    "uma figura histórica esquecida que teve um papel decisivo",
    "um ritual antigo com uma explicação científica moderna",
]

SYSTEM_PROMPT = """Você é um roteirista especializado em vídeos curtos (Shorts/Reels) de curiosidades históricas.
Escreva roteiros narrativos, envolventes, com gancho forte nos primeiros 3 segundos, em português do Brasil.
Nunca invente fatos — baseie-se em eventos e registros históricos reais e verificáveis.
Não inclua direções de cena, apenas o texto que será narrado."""


def load_used_topics() -> list[str]:
    if HISTORY_FILE.exists():
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    return []


def save_used_topic(topic: str) -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    used = load_used_topics()
    used.append(topic)
    # mantém só os últimos 200 para não crescer pra sempre
    used = used[-200:]
    HISTORY_FILE.write_text(json.dumps(used, ensure_ascii=False, indent=2), encoding="utf-8")


def pick_topic() -> str:
    used = set(load_used_topics())
    available = [t for t in TOPIC_POOL if t not in used] or TOPIC_POOL
    return random.choice(available)


def generate_script(client: anthropic.Anthropic, topic: str, duration_seconds: int = 60) -> dict:
    words_target = int(duration_seconds * 2.5)  # ~2.5 palavras/seg de narração

    user_prompt = f"""Tema: {topic}

Escreva um roteiro narrativo para um vídeo curto, com aproximadamente {words_target} palavras
(para caber em ~{duration_seconds} segundos de narração falada), DIVIDIDO EM CENAS.

Cada cena é uma frase ou grupo curto de frases (1-3 frases) que será narrado enquanto uma
imagem de fundo correspondente aparece na tela. Para cada cena, além do texto narrado,
dê um termo de busca de banco de imagens em INGLÊS (2-4 palavras, bem concreto e visual,
ex: "ancient roman soldiers", "terracotta warriors excavation", "medieval castle ruins") —
evite termos abstratos, prefira substantivos concretos e fotografáveis.

Responda em JSON válido, sem markdown, no formato exato:
{{
  "title": "título curto e chamativo para o vídeo (máx 80 caracteres)",
  "description": "descrição para o YouTube, 2-3 frases, incluindo 3-5 hashtags relevantes no final",
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5"],
  "scenes": [
    {{"narration": "texto da primeira cena, 1-3 frases", "image_query": "termo de busca em inglês"}},
    {{"narration": "texto da segunda cena, 1-3 frases", "image_query": "outro termo de busca em inglês"}}
  ]
}}

Gere entre 5 e 10 cenas, cada uma com 1-3 frases. A soma de todas as narrations deve
somar aproximadamente {words_target} palavras no total."""

    message = client.messages.create(
        model="claude-sonnet-5",
        max_tokens=2000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_prompt}],
    )

    # a resposta pode vir com um bloco de "pensamento" (thinking) antes do
    # texto final, então procuramos especificamente o bloco de texto em vez
    # de assumir que é sempre o primeiro item de content
    text_blocks = [block.text for block in message.content if block.type == "text"]
    if not text_blocks:
        raise RuntimeError(f"Resposta da API não trouxe nenhum bloco de texto: {message.content!r}")
    raw_text = text_blocks[0].strip()
    # remove possíveis cercas de código, caso o modelo adicione
    if raw_text.startswith("```"):
        raw_text = raw_text.strip("`")
        if raw_text.startswith("json"):
            raw_text = raw_text[4:]
        raw_text = raw_text.strip()

    data = json.loads(raw_text)

    scenes = data.get("scenes")
    if not scenes or not isinstance(scenes, list):
        raise RuntimeError(f"Resposta da API não trouxe 'scenes' válido: {data!r}")
    for scene in scenes:
        if not scene.get("narration") or not scene.get("image_query"):
            raise RuntimeError(f"Cena incompleta na resposta da API: {scene!r}")

    data["topic"] = topic
    data["generated_at"] = datetime.now(timezone.utc).isoformat()
    return data


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("ERRO: variável de ambiente ANTHROPIC_API_KEY não definida.", file=sys.stderr)
        sys.exit(1)

    duration = int(os.environ.get("VIDEO_DURATION_SECONDS", "60"))

    client = anthropic.Anthropic(api_key=api_key)
    topic = pick_topic()
    print(f"[generate_script] Tema sorteado: {topic}")

    script_data = generate_script(client, topic, duration)
    save_used_topic(topic)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "script.json"
    out_path.write_text(json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8")

    total_words = sum(len(s["narration"].split()) for s in script_data["scenes"])
    print(f"[generate_script] Roteiro salvo em {out_path}")
    print(f"[generate_script] Título: {script_data['title']}")
    print(f"[generate_script] {len(script_data['scenes'])} cenas, {total_words} palavras no total")


if __name__ == "__main__":
    main()
