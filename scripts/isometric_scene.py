#!/usr/bin/env python3
"""
Desenha cenas no estilo "infográfico 3D isométrico" (campo em grade
vista de cima em ângulo, objetos baixo-poli simples, plaquinha com o
título no topo) — o estilo visto em vídeos de dados/curiosidades tipo
"1 hectare: soja x boi x peixe". Tudo em Pillow puro (polígonos com
sombreamento simples pra simular profundidade), sem motor 3D nenhum.

Cada CENA do roteiro vira uma imagem estática (igual uma "foto" no
pipeline original) com 1-2 objetos genéricos escolhidos por palavras-
chave do image_query daquela cena. Essa imagem depois passa pelo MESMO
efeito de zoom (Ken Burns) e MESMA legenda/áudio do pipeline com fotos
reais — ver assemble_video_isometric.py.

Não tenta ilustrar literalmente o fato histórico (isso exigiria IA
generativa de verdade) — é um cenário genérico e consistente, do jeito
que o canal de referência também reaproveita os mesmos elementos
visuais (fardo de soja, trator, vaca, peixe) pra qualquer vídeo da
série.
"""
import math
import pathlib
import re
import textwrap

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
UPSCALE_W, UPSCALE_H = 1620, 2880  # mesma margem extra usada no Ken Burns de assemble_video.py

SKY_TOP = (140, 195, 250)
SKY_BOTTOM = (210, 235, 255)
GRASS_A = (120, 190, 90)
GRASS_B = (108, 178, 80)
PATH_COLOR = (205, 175, 120)

TILE_W = 260
TILE_H = 130
GRID_COLS = 6
GRID_ROWS = 8


def find_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if pathlib.Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _shade(color: tuple, factor: float) -> tuple:
    return tuple(max(0, min(255, int(c * factor))) for c in color)


def _iso_to_screen(col: float, row: float, origin_x: float, origin_y: float) -> tuple:
    x = origin_x + (col - row) * (TILE_W / 2)
    y = origin_y + (col + row) * (TILE_H / 2)
    return x, y


def _vertical_gradient(draw: ImageDraw.ImageDraw, width: int, height: int, top, bottom) -> None:
    for y in range(height):
        t = y / max(height - 1, 1)
        color = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)


def draw_ground(width: int, height: int, origin_x: float, origin_y: float, path_col: int = 2) -> Image.Image:
    img = Image.new("RGB", (width, height), SKY_TOP)
    draw = ImageDraw.Draw(img)
    horizon = int(height * 0.30)
    _vertical_gradient(draw, width, horizon, SKY_TOP, SKY_BOTTOM)
    draw.rectangle([0, horizon, width, height], fill=GRASS_A)

    for row in range(GRID_ROWS):
        for col in range(GRID_COLS):
            cx, cy = _iso_to_screen(col, row, origin_x, origin_y)
            pts = [
                (cx, cy - TILE_H / 2),
                (cx + TILE_W / 2, cy),
                (cx, cy + TILE_H / 2),
                (cx - TILE_W / 2, cy),
            ]
            if col == path_col:
                color = PATH_COLOR
            else:
                color = GRASS_A if (col + row) % 2 == 0 else GRASS_B
            draw.polygon(pts, fill=color)

    return img


def draw_tree(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float = 1.0) -> None:
    trunk_w = int(14 * scale)
    trunk_h = int(55 * scale)
    draw.rectangle([x - trunk_w / 2, y - trunk_h, x + trunk_w / 2, y], fill=(110, 72, 42))
    leaf_r = int(55 * scale)
    draw.ellipse([x - leaf_r, y - trunk_h - leaf_r * 1.3, x + leaf_r, y - trunk_h + leaf_r * 0.3], fill=(45, 140, 60))


def _draw_iso_box(draw: ImageDraw.ImageDraw, cx: float, ground_y: float, half_w: float, half_h: float,
                   height: float, color: tuple) -> None:
    """Caixa isométrica simples (3 faces visíveis), usada como base pra
    quase todos os "objetos" da cena (prédio, baú, livro, etc.)."""
    top_color = _shade(color, 1.25)
    left_color = _shade(color, 0.6)
    right_color = _shade(color, 0.85)

    apex_y = ground_y - height
    top_pts = [(cx, apex_y - half_h), (cx + half_w, apex_y), (cx, apex_y + half_h), (cx - half_w, apex_y)]
    left_pts = [(cx - half_w, apex_y), (cx, apex_y + half_h), (cx, apex_y + half_h + height), (cx - half_w, apex_y + height)]
    right_pts = [(cx, apex_y + half_h), (cx + half_w, apex_y), (cx + half_w, apex_y + height), (cx, apex_y + half_h + height)]

    draw.polygon(left_pts, fill=left_color)
    draw.polygon(right_pts, fill=right_color)
    draw.polygon(top_pts, fill=top_color)


def prop_building(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, color: tuple) -> None:
    _draw_iso_box(draw, x, y, 70 * scale, 35 * scale, 160 * scale, color)
    # telhado (caixa achatada por cima)
    _draw_iso_box(draw, x, y - 160 * scale, 80 * scale, 40 * scale, 30 * scale, _shade(color, 0.75))


def prop_person(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, color: tuple) -> None:
    _draw_iso_box(draw, x, y, 22 * scale, 11 * scale, 60 * scale, color)
    head_r = 16 * scale
    head_cy = y - 60 * scale - head_r
    draw.ellipse([x - head_r, head_cy - head_r, x + head_r, head_cy + head_r], fill=(255, 210, 160))


def prop_ship(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, color: tuple) -> None:
    # casco alongado e achatado (bem mais largo que alto/fundo, pra
    # parecer um barco e não uma caixa/baú)
    hull_half_w, hull_half_h, hull_height = 130 * scale, 55 * scale, 22 * scale
    _draw_iso_box(draw, x, y, hull_half_w, hull_half_h, hull_height, color)
    deck_y = y - hull_height
    mast_h = 140 * scale
    mast_top = deck_y - mast_h
    draw.line([(x, deck_y), (x, mast_top)], fill=(90, 60, 40), width=max(int(7 * scale), 2))
    draw.polygon(
        [(x, mast_top), (x, mast_top + 80 * scale), (x + 65 * scale, mast_top + 50 * scale)],
        fill=(250, 250, 245),
    )


def prop_coins(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, color: tuple) -> None:
    for i in range(4):
        _draw_iso_box(draw, x, y - i * 16 * scale, 35 * scale, 18 * scale, 14 * scale, color)


def prop_book(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, color: tuple) -> None:
    _draw_iso_box(draw, x, y, 55 * scale, 35 * scale, 16 * scale, color)
    _draw_iso_box(draw, x, y - 16 * scale, 50 * scale, 30 * scale, 8 * scale, (245, 235, 210))


def prop_flag(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, color: tuple) -> None:
    pole_h = 150 * scale
    draw.line([(x, y), (x, y - pole_h)], fill=(90, 60, 40), width=max(int(6 * scale), 2))
    draw.polygon(
        [(x, y - pole_h), (x, y - pole_h + 45 * scale), (x + 65 * scale, y - pole_h + 22 * scale)],
        fill=color,
    )


def prop_question(draw: ImageDraw.ImageDraw, x: float, y: float, scale: float, color: tuple) -> None:
    _draw_iso_box(draw, x, y, 45 * scale, 24 * scale, 45 * scale, color)
    bubble_r = 42 * scale
    bubble_cy = y - 45 * scale - bubble_r - 10 * scale
    draw.ellipse([x - bubble_r, bubble_cy - bubble_r, x + bubble_r, bubble_cy + bubble_r], fill=(255, 255, 255))
    font = find_font(int(bubble_r * 1.1))
    text = "?"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((x - tw / 2 - bbox[0], bubble_cy - th / 2 - bbox[1]), text, font=font, fill=(220, 60, 60))


# palavras-chave (em inglês, igual aos image_query gerados pela IA) -> (função do objeto, cor)
PROP_RULES = [
    (("war", "battle", "army", "soldier", "weapon", "sword", "fight"), prop_person, (90, 110, 130)),
    (("king", "queen", "emperor", "ruler", "noble", "throne"), prop_person, (120, 60, 140)),
    (("ship", "sea", "ocean", "sail", "navy", "voyage", "expedition", "boat"), prop_ship, (150, 110, 70)),
    (("gold", "coin", "treasure", "money", "wealth", "trade"), prop_coins, (230, 190, 60)),
    (("castle", "palace", "city", "building", "temple", "pyramid", "fortress"), prop_building, (170, 150, 140)),
    (("book", "manuscript", "letter", "document", "scroll", "writing", "library"), prop_book, (160, 60, 50)),
    (("flag", "nation", "empire", "revolution", "independence"), prop_flag, (200, 60, 60)),
    (("mystery", "unknown", "lost", "ancient", "discover", "ruins"), prop_question, (120, 150, 190)),
]
DEFAULT_PROP = (prop_question, (140, 140, 150))


def pick_props(image_query: str) -> list:
    # \b (fronteira de palavra) evita falso positivo tipo "viking"
    # bater com a palavra-chave "king" (substring simples pegaria isso)
    words = set(re.findall(r"[a-z]+", image_query.lower()))
    matched = []
    for keywords, fn, color in PROP_RULES:
        if words & set(keywords):
            matched.append((fn, color))
    if not matched:
        matched.append(DEFAULT_PROP)
    return matched[:2]


def draw_title_pill(draw: ImageDraw.ImageDraw, width: int, title: str) -> None:
    font = find_font(34)
    wrapped = textwrap.fill(title, width=34)
    lines = wrapped.split("\n")[:2]
    line_h = 44
    pad_x, pad_y = 36, 22
    max_w = max(draw.textbbox((0, 0), line, font=font)[2] for line in lines)
    box_w = max_w + pad_x * 2
    box_h = line_h * len(lines) + pad_y * 2
    box_x0 = (width - box_w) / 2
    box_y0 = 90
    draw.rounded_rectangle(
        [box_x0, box_y0, box_x0 + box_w, box_y0 + box_h], radius=box_h / 2, fill=(255, 255, 255)
    )
    y = box_y0 + pad_y
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        draw.text(((width - tw) / 2, y), line, font=font, fill=(30, 30, 30))
        y += line_h


# --- personagem animado (anda de um lado a outro perto dos props e,
# nos extremos do trajeto, "interage" levantando um braço, tipo
# apontando/examinando o objeto) ------------------------------------

PACE_PERIOD_S = 4.0    # segundos pra uma ida-e-volta completa
STEP_PERIOD_S = 0.5    # segundos por passada (perna indo e voltando)
PACE_AMPLITUDE_TILES = 1.3  # quão longe anda pra cada lado, em "tiles"


def draw_walking_character(draw: ImageDraw.ImageDraw, anchor_x: float, anchor_y: float,
                            scale: float, body_color: tuple, t: float) -> None:
    """Personagem "chibi" baixo-poli (tronco + cabeça grande + 2 pernas +
    2 braços) que anda de um lado a outro em torno de anchor_x/anchor_y,
    com ciclo de passada procedural (sem sprites) e um gesto de braço
    levantado perto dos extremos do trajeto, pra sugerir "interação"
    com os objetos da cena. t é o tempo em segundos dentro do loop.

    Visual inspirado em vídeos de referência no estilo "storytime"
    baixo-poli (cabeça bem maior que o corpo, contorno escuro grosso
    tipo cartoon, carinha simples) — sem copiar nenhum personagem
    específico, só a linguagem visual geral do gênero."""
    skin_color = (250, 210, 170)
    outline_color = (35, 30, 25)

    pace_phase = 2 * math.pi * t / PACE_PERIOD_S
    pace_offset = math.sin(pace_phase)  # -1..1
    dx, dy = _iso_to_screen(pace_offset * PACE_AMPLITUDE_TILES, 0, 0, 0)
    x = anchor_x + dx * scale
    y = anchor_y + dy * scale

    walk_phase = 2 * math.pi * t / STEP_PERIOD_S
    leg_swing = math.sin(walk_phase)
    bob = abs(math.sin(walk_phase)) * 7 * scale

    # perto dos extremos do passeio, levanta um braço (interação/gesto)
    raise_amount = max(0.0, (abs(pace_offset) - 0.75) / 0.25)

    unit = 11 * scale
    outline_w = max(int(unit * 0.16), 2)

    leg_w, leg_h = unit * 0.85, unit * 1.7
    for sign in (-1, 1):
        lx = x + sign * unit * 0.55 + leg_swing * sign * unit * 0.55
        ly = y - bob
        draw.rectangle(
            [lx - leg_w / 2, ly - leg_h, lx + leg_w / 2, ly],
            fill=_shade(body_color, 0.55), outline=outline_color, width=outline_w,
        )

    torso_w, torso_h = unit * 2.1, unit * 2.6
    ty = y - bob - leg_h
    draw.rounded_rectangle(
        [x - torso_w / 2, ty - torso_h, x + torso_w / 2, ty], radius=unit * 0.4,
        fill=body_color, outline=outline_color, width=outline_w,
    )

    arm_w, arm_h = unit * 0.65, unit * 1.7
    for sign in (-1, 1):
        ax = x + sign * torso_w * 0.72 - leg_swing * sign * unit * 0.4
        ay = ty - torso_h * 0.15
        this_raise = raise_amount if sign == 1 else 0.0  # só o braço direito levanta
        ay_top = ay - arm_h - this_raise * unit * 2.2
        ax_top = ax + this_raise * unit * 0.8
        draw.line([(ax, ay), (ax_top, ay_top)], fill=_shade(body_color, 0.8), width=max(int(arm_w), 2))
        draw.ellipse(
            [ax_top - arm_w / 2, ay_top - arm_w / 2, ax_top + arm_w / 2, ay_top + arm_w / 2],
            fill=skin_color, outline=outline_color, width=max(outline_w - 1, 1),
        )

    # cabeça bem maior que o corpo (proporção "chibi" do estilo de referência)
    head_r = unit * 1.3
    head_cy = ty - torso_h - head_r * 0.85
    draw.ellipse(
        [x - head_r, head_cy - head_r, x + head_r, head_cy + head_r],
        fill=skin_color, outline=outline_color, width=outline_w,
    )

    # carinha simples (dois olhos + boca), sempre virada pro lado do passeio
    face_dir = 1 if dx >= 0 else -1
    eye_dx = head_r * 0.35
    eye_dy = -head_r * 0.05
    eye_r = max(unit * 0.16, 2)
    for sign in (-1, 1):
        ex = x + sign * eye_dx * 0.8 + face_dir * head_r * 0.08
        ey = head_cy + eye_dy
        draw.ellipse([ex - eye_r, ey - eye_r, ex + eye_r, ey + eye_r], fill=outline_color)
    mouth_y = head_cy + head_r * 0.42
    mouth_half_w = head_r * 0.22
    draw.line(
        [(x - mouth_half_w + face_dir * head_r * 0.08, mouth_y),
         (x + mouth_half_w + face_dir * head_r * 0.08, mouth_y)],
        fill=outline_color, width=max(int(unit * 0.12), 2),
    )


def build_scene_base(image_query: str) -> tuple:
    """Monta o fundo da cena (céu, grade, árvores, props) e devolve a
    imagem junto com o ponto de ancoragem onde o personagem anda, pra
    ser reaproveitada por várias chamadas (uma imagem estática ou os N
    frames de uma animação), sem redesenhar o cenário inteiro de novo
    a cada frame."""
    origin_x = UPSCALE_W / 2
    origin_y = UPSCALE_H * 0.26
    img = draw_ground(UPSCALE_W, UPSCALE_H, origin_x, origin_y)
    draw = ImageDraw.Draw(img)

    draw_tree(draw, UPSCALE_W * 0.06, UPSCALE_H * 0.26, scale=2.4)
    draw_tree(draw, UPSCALE_W * 0.94, UPSCALE_H * 0.23, scale=2.0)

    props = pick_props(image_query)
    # mesma soma col+row => mesma altura na tela, só espelhado
    # esquerda/direita (projeção isométrica: y depende de col+row)
    anchor_tiles = [(2, 4), (4, 2)]
    for (fn, color), (col, row) in zip(props, anchor_tiles):
        x, y = _iso_to_screen(col, row, origin_x, origin_y)
        fn(draw, x, y + TILE_H / 2, 2.6, color)

    # ponto de ancoragem do personagem: centralizado (col-row=0, mesma
    # coluna x dos dois props) e mais perto da "câmera" (col+row maior)
    # que eles, pra andar no espaço entre/na frente dos dois sem
    # sobrepor nenhum
    char_x, char_y = _iso_to_screen(4, 4, origin_x, origin_y)
    char_y += TILE_H / 2

    return img, char_x, char_y


def render_scene_image(image_query: str, title: str, dest_path: pathlib.Path) -> None:
    img, char_x, char_y = build_scene_base(image_query)
    draw = ImageDraw.Draw(img)
    draw_walking_character(draw, char_x, char_y, 2.3, (70, 90, 170), t=0.0)
    draw_title_pill(draw, UPSCALE_W, title)
    img.save(dest_path, quality=92)


def render_scene_frames(image_query: str, title: str, out_dir: pathlib.Path,
                         fps: int = 15, loop_seconds: float = PACE_PERIOD_S) -> list:
    """Renderiza uma sequência curta de frames (o personagem andando de
    um lado a outro, um ciclo completo de ida-e-volta) pra essa cena.
    O cenário (fundo/props/título) é desenhado uma única vez e reusado
    em todos os frames — só o personagem é redesenhado a cada um."""
    out_dir.mkdir(parents=True, exist_ok=True)
    base, char_x, char_y = build_scene_base(image_query)
    draw_title_pill(ImageDraw.Draw(base), UPSCALE_W, title)

    n_frames = max(int(round(loop_seconds * fps)), 1)
    paths = []
    for i in range(n_frames):
        frame = base.copy()
        draw = ImageDraw.Draw(frame)
        t = i / fps
        draw_walking_character(draw, char_x, char_y, 2.3, (70, 90, 170), t=t)
        frame_path = out_dir / f"frame_{i:04d}.png"
        frame.save(frame_path)
        paths.append(frame_path)
    return paths
