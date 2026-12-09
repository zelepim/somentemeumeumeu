#!/usr/bin/env python3
"""
Desenha uma cena estilo "Roblox storytime" (o formato de vídeo meme com
dois personagens blocados sentados num banco, parados, enquanto uma
história é narrada e legendada) — tudo gerado via Pillow, sem precisar
de nenhum motor 3D (Blender/Roblox Studio seriam pesados demais para
rodar de graça no GitHub Actions).

Não há sincronização labial: no formato real esses avatares não têm
boca visível e ficam praticamente parados, só balançando levemente e
piscando — é essa quietude que dá o efeito. Por isso a "animação" aqui
é só um pequeno balanço (bob) e piscadas ocasionais, geradas como uma
curta sequência de frames que depois é repetida (loop) pelo ffmpeg até
cobrir a duração inteira do áudio.
"""
import math
import pathlib

from PIL import Image, ImageDraw

WIDTH, HEIGHT = 1080, 1920

SKY_TOP = (120, 180, 255)
SKY_BOTTOM = (200, 230, 255)
GROUND_COLOR = (90, 170, 90)
BENCH_COLOR = (120, 80, 50)
BENCH_DARK = (90, 58, 34)

# dois personagens com cores diferentes, como nos vídeos de referência
CHARACTERS = [
    {"shirt": (60, 120, 220), "pants": (40, 40, 60), "skin": (255, 204, 140), "x_ratio": 0.33},
    {"shirt": (220, 70, 70), "pants": (60, 60, 60), "skin": (255, 204, 140), "x_ratio": 0.67},
]

GROUND_Y_RATIO = 0.80
BENCH_TOP_RATIO = 0.74


def _vertical_gradient(draw: ImageDraw.ImageDraw, width: int, height: int, top, bottom) -> None:
    for y in range(height):
        t = y / max(height - 1, 1)
        color = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)


def draw_background(width: int = WIDTH, height: int = HEIGHT) -> Image.Image:
    """Cena fixa: céu em degradê, chão verde, banco de madeira — tudo em
    blocos sólidos, no estilo "low poly" do Roblox. Gerada uma única
    vez e reaproveitada em todos os frames (o vídeo não troca de
    cenário, só os personagens balançam — igual ao formato real)."""
    img = Image.new("RGB", (width, height), SKY_TOP)
    draw = ImageDraw.Draw(img)

    ground_y = int(height * GROUND_Y_RATIO)
    _vertical_gradient(draw, width, ground_y, SKY_TOP, SKY_BOTTOM)

    # sol/lua simples (bloco redondo) no canto
    sun_r = int(width * 0.09)
    draw.ellipse(
        [width * 0.72 - sun_r, height * 0.10 - sun_r, width * 0.72 + sun_r, height * 0.10 + sun_r],
        fill=(255, 240, 180),
    )

    # nuvens (blocos retangulares arredondados)
    for cx_ratio, cy_ratio, w_ratio in [(0.22, 0.16, 0.30), (0.55, 0.22, 0.22)]:
        cw = int(width * w_ratio)
        ch = int(cw * 0.45)
        cx = int(width * cx_ratio)
        cy = int(height * cy_ratio)
        draw.rounded_rectangle([cx - cw // 2, cy - ch // 2, cx + cw // 2, cy + ch // 2], radius=ch // 2, fill=(255, 255, 255))

    # chão
    draw.rectangle([0, ground_y, width, height], fill=GROUND_COLOR)
    # faixa um pouco mais escura simulando sombra/grama em camadas (bem Roblox)
    draw.rectangle([0, ground_y, width, ground_y + int(height * 0.015)], fill=(70, 140, 70))

    # algumas árvores blocadas nas laterais, pra preencher a cena
    for tx_ratio, scale in [(0.08, 1.0), (0.92, 0.85)]:
        trunk_w = int(width * 0.03 * scale)
        trunk_h = int(height * 0.09 * scale)
        tx = int(width * tx_ratio)
        trunk_top = ground_y - trunk_h
        draw.rectangle([tx - trunk_w // 2, trunk_top, tx + trunk_w // 2, ground_y], fill=(110, 70, 40))
        leaf_r = int(width * 0.09 * scale)
        draw.ellipse(
            [tx - leaf_r, trunk_top - leaf_r * 1.4, tx + leaf_r, trunk_top + leaf_r * 0.4],
            fill=(50, 150, 60),
        )

    # banco (o elemento central do formato "storytime")
    bench_top = int(height * BENCH_TOP_RATIO)
    bench_bottom = bench_top + int(height * 0.025)
    bench_left = int(width * 0.18)
    bench_right = int(width * 0.82)
    draw.rectangle([bench_left, bench_top, bench_right, bench_bottom], fill=BENCH_COLOR)
    # pernas do banco
    leg_w = int(width * 0.025)
    for lx in (bench_left + leg_w, bench_right - leg_w):
        draw.rectangle([lx - leg_w // 2, bench_bottom, lx + leg_w // 2, ground_y], fill=BENCH_DARK)
    # encosto
    backrest_h = int(height * 0.14)
    draw.rectangle(
        [bench_left, bench_top - backrest_h, bench_right, bench_top],
        fill=BENCH_COLOR,
    )

    return img


def _draw_character(draw: ImageDraw.ImageDraw, cx: int, seat_y: int, scale: float, char: dict, bob: float, eyes_closed: bool) -> None:
    """Desenha um personagem blocado sentado, visto de frente.
    cx = centro horizontal; seat_y = altura do assento (onde a coxa
    encosta); bob = deslocamento vertical sutil (balanço de respiração);
    eyes_closed = True no frame de piscada."""
    head_w = int(180 * scale)
    head_h = int(170 * scale)
    torso_w = int(220 * scale)
    torso_h = int(260 * scale)
    thigh_h = int(70 * scale)
    shin_h = int(110 * scale)
    arm_w = int(55 * scale)

    y = seat_y + bob

    # coxas (sentado: bloco horizontal saindo do torso até a borda do banco)
    thigh_top = y - thigh_h
    draw.rounded_rectangle(
        [cx - torso_w // 2, thigh_top, cx + torso_w // 2, y],
        radius=int(14 * scale), fill=char["pants"],
    )
    # canelas, descendo até o chão à frente do banco
    shin_y0 = y
    shin_y1 = y + shin_h
    for sx in (cx - torso_w // 4, cx + torso_w // 4):
        draw.rounded_rectangle(
            [sx - int(35 * scale), shin_y0, sx + int(35 * scale), shin_y1],
            radius=int(10 * scale), fill=char["pants"],
        )
        # pé
        draw.rounded_rectangle(
            [sx - int(40 * scale), shin_y1 - int(10 * scale), sx + int(45 * scale), shin_y1 + int(18 * scale)],
            radius=int(8 * scale), fill=(30, 30, 30),
        )

    # torso
    torso_bottom = thigh_top
    torso_top = torso_bottom - torso_h
    draw.rounded_rectangle(
        [cx - torso_w // 2, torso_top, cx + torso_w // 2, torso_bottom],
        radius=int(18 * scale), fill=char["shirt"],
    )

    # braços (caídos ao lado do corpo, mãos no colo)
    arm_top = torso_top + int(10 * scale)
    arm_bottom = thigh_top + int(20 * scale)
    for ax in (cx - torso_w // 2 - arm_w // 2, cx + torso_w // 2 + arm_w // 2):
        draw.rounded_rectangle(
            [ax - arm_w // 2, arm_top, ax + arm_w // 2, arm_bottom],
            radius=int(14 * scale), fill=char["shirt"],
        )
        # mão
        draw.ellipse(
            [ax - arm_w // 2, arm_bottom - int(10 * scale), ax + arm_w // 2, arm_bottom + int(30 * scale)],
            fill=char["skin"],
        )

    # cabeça
    head_bottom = torso_top + int(8 * scale)
    head_top = head_bottom - head_h
    draw.rounded_rectangle(
        [cx - head_w // 2, head_top, cx + head_w // 2, head_bottom],
        radius=int(26 * scale), fill=char["skin"],
    )

    # olhos
    eye_y = head_top + int(head_h * 0.45)
    eye_dx = int(head_w * 0.22)
    eye_w = int(16 * scale)
    for ex in (cx - eye_dx, cx + eye_dx):
        if eyes_closed:
            draw.line([(ex - eye_w, eye_y), (ex + eye_w, eye_y)], fill=(30, 30, 30), width=max(int(6 * scale), 2))
        else:
            draw.ellipse([ex - eye_w, eye_y - eye_w, ex + eye_w, eye_y + eye_w], fill=(30, 30, 30))


def render_idle_frames(n_frames: int, fps: int, out_dir: pathlib.Path) -> list[pathlib.Path]:
    """Gera uma sequência curta de frames (ex.: ~3s) com um balanço sutil
    e piscadas fora de sincronia entre os dois personagens, para depois
    ser repetida em loop pelo ffmpeg até cobrir a narração inteira."""
    out_dir.mkdir(parents=True, exist_ok=True)
    background = draw_background()

    seat_y = int(HEIGHT * BENCH_TOP_RATIO) - 6
    bob_amplitude = 4.0
    period_frames = n_frames  # um ciclo completo de balanço por loop

    paths = []
    for i in range(n_frames):
        frame = background.copy()
        draw = ImageDraw.Draw(frame)

        for ci, char in enumerate(CHARACTERS):
            phase = ci * math.pi  # personagens fora de fase
            bob = bob_amplitude * math.sin(2 * math.pi * i / period_frames + phase)
            # piscada curta e independente por personagem, não sincronizada
            blink_frame = (i + ci * 17) % max(int(fps * 2.6), 1)
            eyes_closed = blink_frame in (0, 1)
            cx = int(WIDTH * char["x_ratio"])
            _draw_character(draw, cx, seat_y, scale=1.0, char=char, bob=bob, eyes_closed=eyes_closed)

        frame_path = out_dir / f"frame_{i:04d}.png"
        frame.save(frame_path)
        paths.append(frame_path)

    return paths
