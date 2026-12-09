#!/usr/bin/env python3
"""
Monta o vídeo final (vertical, 1080x1920) a partir de:
  - output/timeline.json   (cenas com texto, termo de busca e tempos)
  - output/narration.mp3   (áudio gerado pelo generate_audio.py)
  - output/subtitles.srt   (legendas geradas pelo generate_audio.py)

Para cada cena, busca uma foto real relacionada ao "image_query"
daquela cena — tenta Pixabay primeiro (PIXABAY_API_KEY), depois
Pexels (PEXELS_API_KEY) — e aplica um efeito de zoom suave (Ken
Burns) na duração exata da cena.

Se nenhuma das duas estiver configurada ou ambas falharem, cai num
fundo gerado proceduralmente (gradiente colorido, sem nenhuma
dependência externa) — o pipeline nunca quebra por falta de chave,
só fica menos bonito.
"""
import json
import os
import pathlib
import subprocess
import sys
import urllib.parse
import urllib.request

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"
SCENES_DIR = OUTPUT_DIR / "scenes"

WIDTH, HEIGHT = 1080, 1920
UPSCALE_W, UPSCALE_H = 1620, 2880  # margem extra para o zoom não "estourar" a borda
FPS = 25


def fetch_openverse_photo(query: str, dest_path: pathlib.Path) -> bool:
    """Openverse agrega vários bancos de imagem livres (Wikimedia Commons,
    Flickr sob licença CC, museus, etc.) e não exige chave de API — tentamos
    aqui primeiro porque Pixabay costuma bloquear (403) requisições vindas
    de IPs de datacenter como os do GitHub Actions."""
    try:
        q = urllib.parse.quote(query)
        url = f"https://api.openverse.org/v1/images/?q={q}&license_type=commercial&page_size=5"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "auto-history-channel/1.0 (pipeline educacional de video, github actions)"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        results = data.get("results", [])
        if not results:
            print(f"[assemble_video] Openverse não achou foto para '{query}'.", file=sys.stderr)
            return False
        photo_url = results[0].get("url") or results[0].get("thumbnail")
        if not photo_url:
            return False
        urllib.request.urlretrieve(photo_url, dest_path)
        return True
    except Exception as exc:
        print(f"[assemble_video] Aviso: Openverse falhou para '{query}' ({exc}).", file=sys.stderr)
        return False


def fetch_pixabay_photo(query: str, dest_path: pathlib.Path) -> bool:
    api_key = os.environ.get("PIXABAY_API_KEY")
    if not api_key:
        return False
    try:
        q = urllib.parse.quote(query)
        url = (
            f"https://pixabay.com/api/?key={api_key}&q={q}"
            "&image_type=photo&orientation=vertical&safesearch=true&per_page=3"
        )
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        hits = data.get("hits", [])
        if not hits:
            print(f"[assemble_video] Pixabay não achou foto para '{query}'.", file=sys.stderr)
            return False
        photo_url = hits[0]["largeImageURL"]
        urllib.request.urlretrieve(photo_url, dest_path)
        return True
    except Exception as exc:
        print(f"[assemble_video] Aviso: Pixabay falhou para '{query}' ({exc}).", file=sys.stderr)
        return False


def fetch_pexels_photo(query: str, dest_path: pathlib.Path) -> bool:
    api_key = os.environ.get("PEXELS_API_KEY")
    if not api_key:
        return False
    try:
        q = urllib.parse.quote(query)
        url = f"https://api.pexels.com/v1/search?query={q}&orientation=portrait&per_page=1"
        req = urllib.request.Request(url, headers={"Authorization": api_key})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        photos = data.get("photos", [])
        if not photos:
            print(f"[assemble_video] Pexels não achou foto para '{query}', usando fundo gerado.", file=sys.stderr)
            return False
        photo_url = photos[0]["src"]["large2x"]
        urllib.request.urlretrieve(photo_url, dest_path)
        return True
    except Exception as exc:  # qualquer falha aqui -> cai no fallback procedural
        print(f"[assemble_video] Aviso: Pexels falhou para '{query}' ({exc}). Usando fundo gerado.", file=sys.stderr)
        return False


def make_fallback_image(seed: int, dest_path: pathlib.Path, image_query: str = "", title: str = "") -> None:
    """Fallback para quando nenhuma foto real foi encontrada.

    Antes disso era um gradiente colorido liso (sem nenhum elemento visual),
    que ficava feio e genérico demais num vídeo real (publicado sem querer
    assim no TikTok). Agora reaproveita o gerador de cena isométrica 3D
    (isometric_scene.py), que já escolhe automaticamente um "prop" (pessoa,
    navio, castelo, moedas, etc.) a partir das palavras do image_query —
    continua sem nenhuma dependência externa (tudo desenhado com Pillow),
    só que produz uma imagem de verdade em vez de uma cor lisa.
    """
    try:
        import isometric_scene

        isometric_scene.render_scene_image(image_query or "curiosidade histórica", title, dest_path)
        return
    except Exception as exc:
        print(f"[assemble_video] Aviso: fallback isométrico falhou ({exc}). Usando gradiente simples.", file=sys.stderr)

    # fallback do fallback: se até o gerador isométrico falhar por algum
    # motivo inesperado, ainda garante que uma imagem existe pro vídeo
    # não quebrar — gradiente colorido simples, variando a cor pela seed.
    import colorsys

    hue = (seed * 0.17) % 1.0
    top = tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.55, 0.35))
    bottom = tuple(int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.55, 0.12))

    column = Image.new("RGB", (1, UPSCALE_H))
    col_pixels = column.load()
    for y in range(UPSCALE_H):
        t = y / UPSCALE_H
        col_pixels[0, y] = (
            int(top[0] * (1 - t) + bottom[0] * t),
            int(top[1] * (1 - t) + bottom[1] * t),
            int(top[2] * (1 - t) + bottom[2] * t),
        )

    img = column.resize((UPSCALE_W, UPSCALE_H))
    img.save(dest_path, quality=90)


def build_scene_clip(image_path: pathlib.Path, duration: float, out_path: pathlib.Path, pattern_idx: int) -> None:
    """Gera um clipe de vídeo (sem áudio) a partir de uma imagem estática,
    com efeito de zoom suave (Ken Burns). Alterna entre zoom-in e
    zoom-out conforme pattern_idx, para dar variedade entre cenas."""
    n_frames = max(int(round(duration * FPS)), 1)

    if pattern_idx % 2 == 0:
        # zoom-in: começa normal e vai aproximando
        zoom_expr = "min(zoom+0.0012,1.3)"
    else:
        # zoom-out: começa aproximado e vai afastando
        zoom_expr = "if(eq(on,0),1.3,max(1.001,zoom-0.0012))"

    x_expr = "iw/2-(iw/zoom/2)"
    y_expr = "ih/2-(ih/zoom/2)"

    vf = (
        f"scale={UPSCALE_W}:{UPSCALE_H}:force_original_aspect_ratio=increase,"
        f"crop={UPSCALE_W}:{UPSCALE_H},"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d={n_frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
        f"format=yuv420p"
    )

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-loop", "1", "-i", str(image_path),
            "-t", str(duration),
            "-vf", vf,
            "-r", str(FPS),
            "-c:v", "libx264", "-preset", "fast", "-crf", "23",
            str(out_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def concat_scenes(scene_paths: list[pathlib.Path], out_path: pathlib.Path) -> None:
    list_file = OUTPUT_DIR / "concat_list.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for path in scene_paths:
            # escapa aspas simples no caminho, exigido pelo formato do concat demuxer
            escaped = str(path.resolve()).replace("'", "'\\''")
            f.write(f"file '{escaped}'\n")

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy",
            str(out_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def burn_subtitles_and_audio(bg_path: str, audio_path: pathlib.Path, srt_path: pathlib.Path, out_path: pathlib.Path) -> None:
    # legenda curta (poucas palavras por vez, geradas em generate_audio.py)
    # em vez de frases inteiras — testado visualmente: com frase inteira,
    # o texto quebrava em várias linhas e cobria boa parte do vídeo
    #
    # MarginV=30: o filtro "subtitles" do ffmpeg/libass usa por padrão
    # uma resolução de script de 384x288 pra calcular a margem vertical
    # (independente da resolução real do vídeo), então o valor aqui é
    # multiplicado por ~6.67x (1920/288) na hora de desenhar. Testado
    # visualmente nesta sessão, pixel a pixel: MarginV=180 (valor
    # anterior) colocava a legenda no TERÇO SUPERIOR do vídeo, bem longe
    # do rodapé, por causa dessa escala — não é um bug de quebra de
    # linha, é esse fator de escala. MarginV=30 posiciona a legenda
    # corretamente perto do rodapé (~200px de margem real num vídeo de
    # 1920px de altura).
    #
    # BorderStyle=1 (contorno, SEM caixa preenchida): o usuário reportou
    # a legenda anterior (BorderStyle=3, caixa preta opaca cobrindo toda
    # a largura) como "preta e grande" — pesada demais pro estilo
    # Shorts/Reels. Troquei pro visual padrão desse formato: texto branco
    # em negrito com contorno + sombra pretos, sem fundo. Testado
    # visualmente nesta sessão.
    subtitle_style = (
        "FontName=Arial,FontSize=20,Bold=1,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=1,"
        "Alignment=2,MarginV=30"
    )
    srt_filter_path = str(srt_path).replace("\\", "/").replace(":", "\\:")
    vf = f"subtitles='{srt_filter_path}':force_style='{subtitle_style}'"

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", bg_path,
            "-i", str(audio_path),
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "23",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            str(out_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def main() -> None:
    timeline_path = OUTPUT_DIR / "timeline.json"
    audio_path = OUTPUT_DIR / "narration.mp3"
    srt_path = OUTPUT_DIR / "subtitles.srt"

    for required in (timeline_path, audio_path, srt_path):
        if not required.exists():
            print(f"ERRO: {required} não encontrado. Rode os passos anteriores primeiro.", file=sys.stderr)
            sys.exit(1)

    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    SCENES_DIR.mkdir(parents=True, exist_ok=True)

    video_title = ""
    script_path = OUTPUT_DIR / "script.json"
    if script_path.exists():
        try:
            video_title = json.loads(script_path.read_text(encoding="utf-8")).get("title", "")
        except Exception:
            pass

    scene_clip_paths = []
    for scene in timeline:
        idx = scene["index"]
        duration = max(scene["end"] - scene["start"], 0.5)
        image_path = SCENES_DIR / f"scene_{idx:03d}.jpg"
        clip_path = SCENES_DIR / f"scene_{idx:03d}.mp4"

        got_real_photo = fetch_openverse_photo(scene["image_query"], image_path)
        if not got_real_photo:
            got_real_photo = fetch_pixabay_photo(scene["image_query"], image_path)
        if not got_real_photo:
            got_real_photo = fetch_pexels_photo(scene["image_query"], image_path)
        if not got_real_photo:
            make_fallback_image(idx, image_path, image_query=scene["image_query"], title=video_title)

        print(f"[assemble_video] Cena {idx}: '{scene['image_query']}' ({duration:.1f}s)"
              f" [{'foto real' if got_real_photo else 'fundo gerado'}]")
        build_scene_clip(image_path, duration, clip_path, idx)
        scene_clip_paths.append(clip_path)

    concatenated_path = OUTPUT_DIR / "concatenated.mp4"
    print(f"[assemble_video] Concatenando {len(scene_clip_paths)} cenas...")
    concat_scenes(scene_clip_paths, concatenated_path)

    final_path = OUTPUT_DIR / "final.mp4"
    burn_subtitles_and_audio(str(concatenated_path), audio_path, srt_path, final_path)
    print(f"[assemble_video] Vídeo final salvo em {final_path}")


if __name__ == "__main__":
    main()
