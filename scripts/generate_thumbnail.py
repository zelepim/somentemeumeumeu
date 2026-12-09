#!/usr/bin/env python3
"""
Gera uma thumbnail simples (1280x720) a partir do título do roteiro,
usando apenas Pillow (sem chamadas de API externas).
"""
import json
import os
import pathlib
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"

WIDTH, HEIGHT = 1280, 720
BG_COLOR = (20, 20, 40)
ACCENT_COLOR = (255, 200, 60)
TEXT_COLOR = (255, 255, 255)


def find_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if pathlib.Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def main() -> None:
    script_path = OUTPUT_DIR / "script.json"
    if not script_path.exists():
        print("ERRO: output/script.json não encontrado.", file=sys.stderr)
        sys.exit(1)

    script_data = json.loads(script_path.read_text(encoding="utf-8"))
    title = script_data["title"].upper()

    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img)

    # faixa de destaque no topo
    draw.rectangle([0, 0, WIDTH, 18], fill=ACCENT_COLOR)

    font = find_font(72)
    wrapped = textwrap.fill(title, width=18)
    lines = wrapped.split("\n")

    line_height = 86
    total_text_height = line_height * len(lines)
    y = (HEIGHT - total_text_height) // 2

    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        text_width = bbox[2] - bbox[0]
        x = (WIDTH - text_width) // 2
        # contorno preto para legibilidade sobre qualquer fundo
        for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3)]:
            draw.text((x + dx, y + dy), line, font=font, fill=(0, 0, 0))
        draw.text((x, y), line, font=font, fill=TEXT_COLOR)
        y += line_height

    # THUMBNAIL_PATH permite gerar a thumbnail em outro arquivo (usado
    # pelo pipeline Roblox, que roda em paralelo ao pipeline com fotos
    # reais e não pode sobrescrever a thumbnail dele)
    out_path = pathlib.Path(os.environ.get("THUMBNAIL_PATH") or (OUTPUT_DIR / "thumbnail.png"))
    img.save(out_path)
    print(f"[generate_thumbnail] Thumbnail salva em {out_path}")


if __name__ == "__main__":
    main()
