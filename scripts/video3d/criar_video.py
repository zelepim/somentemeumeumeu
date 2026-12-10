#!/usr/bin/env python3
"""
Cria um vídeo 3D completo com o pack de vídeos 3D (repositório privado
zelepim/zelepim-pack-3d, clonado em ./pack), seguindo o AGENTE.md do pack, sem
nenhuma intervenção:

  tema (lista do canal, sem repetir) → roteiro com pesquisa na web (Claude)
  → voz ElevenLabs com tempo por palavra (tools/voz.mjs do pack)
  → plano de animação + storyboard.json (Claude) → validador do pack
  → quadros de conferência revisados por visão (Claude) → render final
  em paralelo → capa → metadados de postagem.

Saídas para os passos de publicação: output/final_3d.mp4,
output/capa_3d.png e output/script.json (título, descrição, tags).
Também escreve o slug do projeto em $GITHUB_OUTPUT (slug=...).

Variáveis: ANTHROPIC_API_KEY, ELEVENLABS_API_KEY (obrigatórias);
PACK_DIR (padrão ./pack), CLAUDE_MODEL, ASSUNTO_3D (força um assunto),
CHROME_PATH.
"""
import datetime
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import unicodedata

import anthropic
from PIL import Image, ImageDraw

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACK = pathlib.Path(os.environ.get("PACK_DIR") or ROOT / "pack").resolve()
OUT = ROOT / "output"
DATA = ROOT / "data"
TEMAS = DATA / "temas_3d.json"
USADOS = DATA / "assuntos_3d_usados.json"
MODELO = os.environ.get("CLAUDE_MODEL") or "claude-sonnet-5"                   # roteiro e storyboard
MODELO_BARATO = os.environ.get("CLAUDE_MODEL_BARATO") or "claude-haiku-5-5"     # correções e revisões
# US$ por milhão de tokens (entrada, saída) — estimativa, ajustável por variável de ambiente
PRECOS = {
    MODELO: (float(os.environ.get("PRECO_ENTRADA", 3)), float(os.environ.get("PRECO_SAIDA", 15))),
    MODELO_BARATO: (float(os.environ.get("PRECO_ENTRADA_BARATO", 1)), float(os.environ.get("PRECO_SAIDA_BARATO", 5))),
}
PRECO_BUSCA = 0.01  # US$ por pesquisa na web
GASTO = {}          # modelo -> contadores de tokens desta execução

DUR_MIN, DUR_MAX = 61, 118          # segundos de narração aceitos (60 s a 2 min)
PALAVRAS_POR_SEG = 2.4              # medido com a voz do canal no ElevenLabs
FPS = 30

client = anthropic.Anthropic()


_INICIO = datetime.datetime.now()


def log(msg: str) -> None:
    minutos = (datetime.datetime.now() - _INICIO).total_seconds() / 60
    print(f"[video3d {minutos:5.1f} min] {msg}", flush=True)


def ler(p) -> str:
    return pathlib.Path(p).read_text(encoding="utf-8")


def run(cmd, check=True, cwd=PACK):
    r = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"Falhou: {' '.join(map(str, cmd))}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r


# ---------------------------------------------------------------- Claude

def _contar(modelo, msg):
    u = msg.usage
    g = GASTO.setdefault(modelo, {"entrada": 0, "saida": 0, "cache_escrita": 0, "cache_leitura": 0, "buscas": 0, "chamadas": 0})
    g["entrada"] += u.input_tokens or 0
    g["saida"] += u.output_tokens or 0
    g["cache_escrita"] += getattr(u, "cache_creation_input_tokens", 0) or 0
    g["cache_leitura"] += getattr(u, "cache_read_input_tokens", 0) or 0
    stu = getattr(u, "server_tool_use", None)
    g["buscas"] += (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
    g["chamadas"] += 1


def custo_estimado() -> tuple:
    total, linhas = 0.0, []
    for modelo, g in GASTO.items():
        pe, ps = PRECOS.get(modelo, (3, 15))
        c = (g["entrada"] * pe + g["cache_escrita"] * pe * 2 + g["cache_leitura"] * pe * 0.1 + g["saida"] * ps) / 1e6 \
            + g["buscas"] * PRECO_BUSCA
        total += c
        linhas.append(f"{modelo}: {g['chamadas']} chamadas, entrada {g['entrada']:,} + cache {g['cache_escrita']:,}/{g['cache_leitura']:,} "
                      f"(escrita/leitura), saída {g['saida']:,}, {g['buscas']} buscas ≈ US$ {c:.2f}")
    return total, linhas


def claude(system, messages, max_tokens=16000, busca=False, pensar=None, modelo=None) -> str:
    """Chama o Claude (streaming) e devolve o texto final. Com busca=True,
    usa a ferramenta de busca na web do próprio Claude para conferir fatos.
    `pensar` = esforço de raciocínio ("low", "medium", "high") ou None para
    responder direto. O esforço é sempre explícito: sem ele, o modelo pode
    gastar o limite inteiro pensando e devolver a resposta vazia."""
    modelo = modelo or MODELO
    kwargs = dict(model=modelo, max_tokens=max_tokens, system=system, messages=list(messages))
    if pensar:
        kwargs["thinking"] = {"type": "adaptive"}
        kwargs["extra_body"] = {"output_config": {"effort": pensar}}
    else:
        kwargs["thinking"] = {"type": "disabled"}
    if busca:
        kwargs["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]
    textos = []
    refez_sem_pensar = False
    for _ in range(8):  # "pause_turn": a busca pediu mais tempo; continua de onde parou
        try:
            with client.messages.stream(**kwargs) as s:
                msg = s.get_final_message()
        except anthropic.BadRequestError as exc:
            texto_erro = str(exc).lower()
            if "ttl" in texto_erro:  # cache de 1 hora indisponível: usa o de 5 minutos
                for b in kwargs["system"]:
                    if isinstance(b, dict) and "cache_control" in b:
                        b["cache_control"] = {"type": "ephemeral"}
                continue
            if ("thinking" in texto_erro or "output_config" in texto_erro or "effort" in texto_erro) \
                    and kwargs["thinking"]["type"] != "disabled":
                log(f"Aviso: modo de raciocínio recusado ({exc}); seguindo sem ele.")
                kwargs["thinking"] = {"type": "disabled"}
                kwargs.pop("extra_body", None)
                continue
            if busca and "tools" in kwargs:
                log(f"Aviso: busca na web indisponível ({exc}); seguindo sem ela.")
                kwargs.pop("tools")
                continue
            raise
        _contar(modelo, msg)
        texto = "".join(b.text for b in msg.content if b.type == "text")
        textos.append(texto)
        if msg.stop_reason == "pause_turn":
            kwargs["messages"] = kwargs["messages"] + [{"role": "assistant", "content": msg.content}]
            continue
        if msg.stop_reason == "max_tokens":
            log(f"Aviso: resposta cortada no limite de {kwargs['max_tokens']} tokens.")
            if not "".join(textos).strip() and not refez_sem_pensar:
                # gastou tudo pensando: refaz sem raciocínio e com mais espaço
                refez_sem_pensar = True
                kwargs.update(thinking={"type": "disabled"}, max_tokens=kwargs["max_tokens"] * 2,
                              messages=list(messages))
                kwargs.pop("extra_body", None)
                textos = []
                continue
        return "".join(textos)
    raise RuntimeError("O Claude não terminou a resposta.")


def bloco(texto: str, lang: str) -> str:
    achados = re.findall(rf"```{lang}\s*\n(.*?)\n```", texto, re.S)
    if not achados:
        raise ValueError(f"Resposta sem bloco ```{lang}```: {texto[:400]}")
    return achados[-1]


def json_da_resposta(texto: str) -> dict:
    try:
        return json.loads(bloco(texto, "json"))
    except ValueError:
        ini, fim = texto.find("{"), texto.rfind("}")
        if ini < 0 or fim <= ini:
            raise ValueError("Resposta sem JSON.")
        return json.loads(texto[ini: fim + 1])


def pedir_json(system, messages, texto, max_tokens=16000, modelo=None) -> dict:
    """Lê o JSON da resposta; se não vier (ou vier quebrado), mostra no log o
    que veio e pede de novo só o bloco JSON, sem ferramentas."""
    try:
        return json_da_resposta(texto)
    except ValueError as exc:
        log(f"Resposta sem JSON válido ({exc}). Início: {texto[:300]!r} ... Fim: {texto[-300:]!r}")
    msgs = list(messages) + [
        {"role": "assistant", "content": texto.strip() or "(sem texto)"},
        {"role": "user", "content": "Responda agora SOMENTE com o bloco ```json``` completo, no formato pedido, sem nenhum texto fora dele."},
    ]
    return json_da_resposta(claude(system, msgs, max_tokens=max_tokens, modelo=modelo))


def doc(nome: str, caminho: pathlib.Path, cache=False) -> dict:
    b = {"type": "text", "text": f"<arquivo nome=\"{nome}\">\n{ler(caminho)}\n</arquivo>"}
    if cache:
        b["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    return b


# ---------------------------------------------------------------- tema

def escolher_tema():
    """Na maioria das vezes repete os temas com melhor nota do público
    (data/pontuacao_temas.json, gerado pelo coletor de engajamento); no resto,
    explora o tema menos usado, para continuar testando coisas novas."""
    temas = json.loads(ler(TEMAS))
    usados = json.loads(ler(USADOS)) if USADOS.exists() else []
    contagem = {t: 0 for t in temas}
    for u in usados:
        if u.get("tema") in contagem:
            contagem[u["tema"]] += 1
    ultimo = usados[-1].get("tema") if usados else None
    notas = {}
    arq_notas = DATA / "pontuacao_temas.json"
    if arq_notas.exists():
        notas = {t: v["nota_media"] for t, v in json.loads(ler(arq_notas)).items() if t in contagem and t != ultimo}
    if len(notas) >= 3 and random.random() < 0.6:
        melhores = sorted(notas, key=lambda t: -notas[t])[:3]
        tema = random.choice(melhores)
        log(f"Tema escolhido pelo engajamento (nota {notas[tema]}).")
    else:
        candidatos = {t: c for t, c in contagem.items() if t != ultimo} or contagem
        menor = min(candidatos.values())
        tema = random.choice([t for t, c in candidatos.items() if c == menor])
    return tema, [u["assunto"] for u in usados]


def slugify(s: str) -> str:
    s = unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:40].strip("-") or "video"


# ---------------------------------------------------------------- roteiro

FORMATO_ROTEIRO = """{
  "assunto": "assunto específico em poucas palavras (ex.: Torre de Pisa: a pausa que salvou a torre)",
  "slug": "nome-curto-sem-acentos",
  "titulo": "título do vídeo, até 60 caracteres, curiosidade sem spoiler",
  "gancho_tela": "texto do gancho na tela, MAIÚSCULAS, até 28 caracteres",
  "pergunta_tela": "a MESMA pergunta final da narração, encurtada, MAIÚSCULAS, até 34 caracteres",
  "narracao": "texto falado completo, UMA frase por linha",
  "descricao": "1ª linha: promessa/pergunta do vídeo. 2ª: contexto em uma frase.",
  "hashtags": ["#shorts", "#historia", "#curiosidades"],
  "tags": ["palavra-chave 1", "palavra-chave 2"],
  "comentario_fixado": "a mesma pergunta do final + convite para comentar",
  "fontes": [{"afirmacao": "fato usado no roteiro", "fonte": "nome do site/artigo", "url": "https://..."}],
  "evitado": "o que você descartou por não conseguir confirmar"
}"""


def escrever_roteiro(tema, usados, alvo_s, forcado=None):
    palavras = round(alvo_s * PALAVRAS_POR_SEG)
    system = [
        {"type": "text", "text": "Você é o roteirista do canal descrito em canal.json e segue à risca o AGENTE.md e o roteiro-viral.md do pack de vídeos 3D. Escreve em português do Brasil."},
        doc("docs/roteiro-viral.md", PACK / "docs/roteiro-viral.md"),
        doc("catalog/RESUMO.md", PACK / "catalog/RESUMO.md"),
        doc("config/canal.json", PACK / "config/canal.json", cache=True),
    ]
    pedido = (
        f"Assunto pedido: {forcado}\n" if forcado else
        f"Tema da vez (da lista do canal): {tema}\n"
        "Escolha UM assunto específico, real e verificável dentro desse tema.\n"
    )
    aprendizados = ""
    if (DATA / "aprendizados_3d.md").exists():
        aprendizados = ("\nO que o público do canal tem mostrado (use como guia para o assunto, o gancho e o título, sem copiar vídeos antigos):\n"
                        + ler(DATA / "aprendizados_3d.md") + "\n")
    user = f"""{pedido}{aprendizados}
Assuntos que o canal JÁ fez (não repita nem faça variação muito parecida):
{json.dumps(usados, ensure_ascii=False)}

Regras:
1. O assunto precisa poder ser MOSTRADO em animação 3D simples com o catálogo do pack (obras, máquinas, construções, terra, água, fogo, fumaça, veículos, pessoas trabalhando, formas livres). Evite assuntos que dependem do rosto de pessoas reais, armas ou violência explícita.
2. Pesquise com a busca na web e confirme cada fato. Use só o que conseguir confirmar; registre as fontes.
3. Narração para cerca de {alvo_s} segundos: {palavras} palavras (entre {round(palavras * 0.92)} e {round(palavras * 1.05)}). Siga o roteiro-viral.md: gancho nas 15 primeiras palavras, cadeia problema → solução falando com "você", gancho interno a cada 8–12 s, o dado mais surpreendente depois da metade, frases de até 15 palavras, números por extenso, sem símbolos, siglas difíceis ou parênteses. Termine pagando o gancho, com UMA pergunta fácil de responder e a frase "Conta aqui nos comentários."
4. Nada de "oi pessoal" nem nome do canal. Nada de promessa que o vídeo não cumpre.

Responda com UM bloco ```json``` exatamente neste formato:
{FORMATO_ROTEIRO}"""
    msgs = [{"role": "user", "content": user}]
    texto = claude(system, msgs, max_tokens=24000, busca=True, pensar="low")
    return pedir_json(system, msgs, texto, max_tokens=8000), system, user


def checar_fatos(roteiro) -> dict:
    """Confere com busca na web cada número, data, nome e afirmação da
    narração (modelo barato). Corrige o que estiver errado ou sem
    confirmação, mantendo o tamanho do texto. Roda antes da voz para não
    gastar créditos com um roteiro errado."""
    system = [{"type": "text", "text": "Você é o checador de fatos de um canal de curiosidades históricas. Seja rigoroso: um número errado derruba a credibilidade do canal. Escreve em português do Brasil."}]
    msgs = [{"role": "user", "content": f"""Confira, com a busca na web, CADA número, data, quantidade, nome e afirmação histórica desta narração. Use fontes confiáveis.

Narração:
{roteiro['narracao']}

Fontes que o roteirista citou:
{json.dumps(roteiro.get('fontes', []), ensure_ascii=False)}

Responda com UM bloco ```json``` assim:
{{"erros": [{{"trecho": "...", "problema": "...", "correto": "...", "fonte": "url"}}], "narracao": "a narração inteira corrigida (igual à original se não houver erro), uma frase por linha, com o mesmo tamanho aproximado, números por extenso", "pergunta_tela": "{roteiro['pergunta_tela']}"}}
Se um fato não puder ser confirmado, troque por algo confirmado ou retire. Mantenha o gancho, o estilo e a pergunta final."""}]
    texto = claude(system, msgs, max_tokens=12000, busca=True, modelo=MODELO_BARATO)
    try:
        res = pedir_json(system, msgs, texto, max_tokens=8000, modelo=MODELO_BARATO)
    except Exception as exc:
        log(f"Aviso: checagem de fatos sem resposta válida ({exc}); seguindo com o roteiro original.")
        return roteiro
    erros = res.get("erros") or []
    if erros:
        log(f"Checagem de fatos: {len(erros)} correção(ões): " + "; ".join(f"{e.get('trecho')} → {e.get('correto')}" for e in erros)[:600])
        if res.get("narracao") and len(res["narracao"].split()) > 0.8 * len(roteiro["narracao"].split()):
            roteiro["narracao"] = res["narracao"]
        if res.get("pergunta_tela"):
            roteiro["pergunta_tela"] = res["pergunta_tela"]
        roteiro.setdefault("fontes", []).extend(
            {"afirmacao": e.get("correto", ""), "fonte": "checagem de fatos", "url": e.get("fonte", "")} for e in erros)
    else:
        log("Checagem de fatos: nenhum erro encontrado.")
    return roteiro


def ajustar_tamanho(system, user, roteiro, dur, alvo_s):
    palavras = round(alvo_s * PALAVRAS_POR_SEG)
    msgs = [
        {"role": "user", "content": user},
        {"role": "assistant", "content": "```json\n" + json.dumps(roteiro, ensure_ascii=False) + "\n```"},
        {"role": "user", "content": f"A narração gerada durou {dur:.0f} s, fora do intervalo de {DUR_MIN} a {DUR_MAX} s. Reescreva SÓ a narração com {palavras} palavras (alvo {alvo_s} s), mantendo o gancho, os fatos confirmados e a pergunta final. Devolva o JSON completo no mesmo formato."},
    ]
    return pedir_json(system, msgs, claude(system, msgs, max_tokens=8000, modelo=MODELO_BARATO),
                      max_tokens=8000, modelo=MODELO_BARATO)


# ---------------------------------------------------------------- storyboard

REGRAS_STORYBOARD = """Regras deste pipeline automático (além das seções 5 e 6 do AGENTE.md e de docs/processos.md):
- Cenas cobrem o vídeo inteiro sem buracos: a 1ª começa em 0, cada uma começa onde a anterior termina, a última termina em "duracao". Uma cena para uma ou duas frases, 3 a 5 s (nunca mais de 7 s), cortes no meio do silêncio entre frases (use os tempos de frases.json).
- Cada cena com pelo menos 2 tipos de animação (movimento, fluxo, transformação, máquina, ação do personagem). Câmera e fala não contam.
- Mostre o que cada frase fala acontecendo. Se faltar um objeto no catálogo, componha com "forma", "tubo", "fluxos" e "anim" (nunca invente nomes de asset).
- Guia/narrador: preset "construtor" com overrides {"top": {"color": "#2d9cdb"}}, igual em todas as cenas em que aparece. Quando fala para o público: viraPara camera + ação talk com "fala": true, "camada": 1, "mascara": ["head","face","armL"]. Personagens em mais da metade das cenas.
- CÂMERA (o erro mais comum, que já estragou vídeos): use "tipo": "enquadrar" em pelo menos 4 de cada 5 cenas. O motor calcula a distância certa pelo tamanho do alvo, então não chute coordenadas. "alvo" = o objeto principal da cena (prédio, máquina, ponte...) com "plano": "geral" para mostrá-lo INTEIRO, ou o personagem com "plano": "medio" quando ele fala. Dê movimento com "deriva" (10 a 25) e "aproxima" (0,85 a 0,95). Use "fixa"/"travelling" só quando o enquadrar não der o ângulo, e então com a câmera a pelo menos 1,5 vez a altura do alvo de distância. Nunca a câmera dentro ou colada em estruturas (vigas, lajes, paredes).
- O ACONTECIMENTO PRINCIPAL do vídeo (a queda, a explosão, a construção, a enchente...) tem que aparecer INTEIRO em plano geral, com o objeto todo visível e a ação acontecendo (etapa, anim, aparece/some, fluxos), não só sugerido por close.
- Guia: no máximo 1 em cada 3 cenas pode ser só o guia falando em plano médio; nas outras, ele aparece junto do objeto, a 3 a 6 m dele e mais perto da câmera (z maior), fazendo uma ação (apontar, se assustar, agachar...).
- Fluxos de fumaça, poeira, vapor ou fogo nunca na posição de um personagem (cobrem o rosto) nem entre a câmera e o objeto principal; ponha na origem do processo, com "taxa" de no máximo 15 e partículas pequenas. Uma nuvem que cobre a cena é um erro.
- Nada flutuando: tudo apoiado no chão (y = 0) ou em cima de algo com a altura certa (alturas no RESUMO/CATALOG). Um objeto composto com várias "forma" que inclina ou gira junto precisa de "anim.pos" (keyframes no mundo [[t,[x,y,z]],...] com "suave": false) calculado para cada peça.
- Primeira cena: texto estilo "titulo" com o gancho da tela desde 0,2 s. Última cena: texto estilo "pergunta" com a pergunta da tela.
- Poucos elementos: no máximo um elemento (seta, ícone ou etiqueta) a cada duas cenas; efeitos pretoebranco/tremor só no problema ou desastre.
- Continuidade: o mesmo objeto repetido nas cenas seguintes com o mesmo asset, pos e params. Ids únicos dentro de cada cena.
- "ambiente.fundo" sempre um cenário real escolhido pelo tema (campo, cidade, floresta, deserto, litoral, industrial, interior).
- PEDIDO DO CRIADOR — MAIS PERSONAGENS E INTERAÇÃO: use de 3 a 5 personagens diferentes no vídeo (guia + especialista + ajudante + curiosos do elenco, cada um com o mesmo papel e roupa o vídeo todo). Na maioria das cenas, pelo menos 2 personagens interagem entre si: um explica e o outro reage (viraPara um ao outro, talk, point, nod, shake_head, surprised, think, shrug, cheer) ou trabalham juntos (carry, push, dig, hammer, read_clipboard). Personagem sozinho parado é exceção.
- PEDIDO DO CRIADOR — MAIS CONSTRUÇÕES: cenários cheios e vivos, nunca um campo de terra vazio. Em quase toda cena há construções e objetos ao redor (casas, prédios, lojas, ruas, cercas, árvores, postes, pilhas de tijolos, sacos de cimento, carrinhos de mão) e, sempre que o tema permitir, algo sendo construído na tela (casa_obra, predio_estrutura, guindaste, monte crescendo, rua_camadas com "etapa") com máquinas trabalhando (escavadeira, betoneira, caminhão, rolo). Para épocas antigas, componha construções com "forma" (blocos de pedra, colunas, arcos, muralhas) e personagens carregando e empilhando material."""


def exemplo_de_referencia() -> dict:
    """Trecho (10 primeiras cenas, JSON compacto) do exemplo-asfalto, o padrão
    de qualidade do pack: mostra ritmo, câmera e quantidade de ação gastando
    bem menos tokens que o arquivo inteiro."""
    sb = json.loads(ler(PACK / "projects/exemplo-asfalto/storyboard.json"))
    trecho = {k: v for k, v in sb.items() if k != "cenas"}
    trecho["cenas"] = sb.get("cenas", [])[:10]
    texto = json.dumps(trecho, ensure_ascii=False, separators=(",", ":"))
    return {"type": "text", "cache_control": {"type": "ephemeral", "ttl": "1h"},
            "text": f"<arquivo nome=\"projects/exemplo-asfalto/storyboard.json (trecho: 10 primeiras cenas; é o PADRÃO DE QUALIDADE do pack, imite o ritmo, a câmera e a quantidade de ação)\">\n{texto}\n</arquivo>"}


def gerar_storyboard(roteiro, pasta, slug):
    frases = json.loads(ler(pasta / "frases.json"))
    voz = json.loads(ler(pasta / "voz.json"))
    duracao = round(voz["duracao"] + 0.5, 2)
    system = [
        {"type": "text", "text": "Você é o Criador de Vídeos 3D do pack e segue à risca o AGENTE.md. Você não escreve código: só o plano de animação e o storyboard.json (dados) que o motor do pack desenha."},
        doc("AGENTE.md", PACK / "AGENTE.md"),
        doc("catalog/RESUMO.md", PACK / "catalog/RESUMO.md"),
        doc("docs/processos.md", PACK / "docs/processos.md"),
        doc("docs/storyboard.md", PACK / "docs/storyboard.md"),
        exemplo_de_referencia(),
    ]
    user = f"""Projeto: projects/{slug}
Título: {roteiro['titulo']}
Gancho na tela (1ª cena, estilo titulo): {roteiro['gancho_tela']}
Pergunta na tela (última cena, estilo pergunta): {roteiro['pergunta_tela']}
duracao do storyboard: {duracao} (áudio {voz['duracao']} s + folga)
audio: {voz['audio']}  palavras: palavras.json
Elenco do canal: {json.dumps(json.loads(ler(PACK / 'config/canal.json'))['elenco'], ensure_ascii=False)}

frases.json (tempo de cada frase da narração, em segundos):
{json.dumps(frases, ensure_ascii=False)}

{REGRAS_STORYBOARD}

Responda com DOIS blocos, nesta ordem:
1. ```markdown``` com o plano-animacao.md: uma tabela com uma linha por frase (Frase | A ideia vira... | O que se MOVE | O que FLUI | O que se TRANSFORMA | Quem FAZ | Cenário e plano), nenhuma célula vazia.
2. ```json``` com o storyboard.json COMPLETO (versao, titulo, formato 1080x1920 30 fps, duracao, audio, palavras, legendas, ambiente, cenas), em JSON compacto (sem indentação nem quebras de linha), para a resposta sair mais rápido."""
    msgs = [{"role": "user", "content": user}]
    texto = claude(system, msgs, max_tokens=64000, pensar="low")
    try:
        plano = bloco(texto, "markdown")
    except ValueError:
        plano = "(plano de animação não veio na resposta)"
    sb = pedir_json(system, msgs, texto, max_tokens=64000)
    return system, user, texto, plano, sb, duracao


def normalizar_storyboard(sb, roteiro, duracao, audio):
    sb.update({
        "versao": 1, "titulo": roteiro["titulo"], "formato": {"largura": 1080, "altura": 1920, "fps": FPS},
        "duracao": duracao, "audio": audio, "palavras": "palavras.json",
    })
    sb.setdefault("legendas", {"ativo": True, "palavrasPorBloco": 1})
    sb.setdefault("ambiente", {"horario": "dia", "fundo": "campo", "chao": "grama", "nuvens": True})
    cenas = sb.get("cenas") or []
    if cenas:
        cenas[0]["inicio"] = 0
        cenas[-1]["fim"] = duracao
        # a pergunta da tela é sempre a do roteiro (a mesma que é falada)
        ult = cenas[-1]
        textos = [t for t in ult.get("textos", []) if t.get("estilo") != "pergunta"]
        textos.append({"texto": roteiro["pergunta_tela"], "de": round(ult["inicio"] + 0.2, 2),
                       "ate": round(duracao - 0.1, 2), "estilo": "pergunta"})
        ult["textos"] = textos
        for c in cenas[:-1]:  # e só aparece na última cena
            c["textos"] = [t for t in c.get("textos", []) if t.get("estilo") != "pergunta"]
    return sb


def validar(slug):
    r = run(["node", "tools/validar.mjs", f"projects/{slug}", "--json"], check=False)
    try:
        return json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:
        return {"ok": False, "erros": [(r.stdout + r.stderr)[-2500:]], "avisos": []}


def salvar_sb(pasta, sb):
    (pasta / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


FORMATO_PATCH = """Devolva SÓ o que muda, num único bloco ```json``` compacto, neste formato:
{"cenas": {"<número da cena, começando em 1>": { ...a cena COMPLETA corrigida... }}, "geral": { ...campos de topo alterados (opcional)... }}
Cenas que não mudam ficam de fora. Mantenha inicio/fim de cada cena, salvo se o erro for de tempo."""


def aplicar_patch(sb: dict, resp: dict) -> dict:
    if isinstance(resp.get("cenas"), list):  # veio o storyboard inteiro
        return resp
    sb = json.loads(json.dumps(sb))
    for k, cena in (resp.get("cenas") or {}).items():
        i = int(k) - 1
        if 0 <= i < len(sb["cenas"]) and isinstance(cena, dict):
            sb["cenas"][i] = cena
    for k, v in (resp.get("geral") or {}).items():
        if k != "cenas":
            sb[k] = v
    return sb


def corrigir(system, user, sb_atual, pedido, max_tokens=24000):
    msgs = [
        {"role": "user", "content": user},
        {"role": "assistant", "content": "```json\n" + json.dumps(sb_atual, ensure_ascii=False, separators=(",", ":")) + "\n```"},
        {"role": "user", "content": pedido + "\n" + FORMATO_PATCH},
    ]
    resp = pedir_json(system, msgs, claude(system, msgs, max_tokens=max_tokens, modelo=MODELO_BARATO),
                      max_tokens=max_tokens, modelo=MODELO_BARATO)
    return aplicar_patch(sb_atual, resp)


def validar_e_corrigir(system, user, sb, pasta, slug, roteiro, duracao, audio, tentativas=3):
    for i in range(tentativas + 1):
        sb = normalizar_storyboard(sb, roteiro, duracao, audio)
        salvar_sb(pasta, sb)
        res = validar(slug)
        if res.get("ok"):
            if res.get("avisos"):
                log(f"Validador: sem erros, {len(res['avisos'])} aviso(s).")
            return sb, res
        if i == tentativas:
            raise RuntimeError("O storyboard continua com erros: " + "; ".join(res.get("erros", []))[:2000])
        log(f"Validador: {len(res.get('erros', []))} erro(s); pedindo correção ({i + 1}/{tentativas}).")
        sb = corrigir(system, user, sb, "O validador do pack (tools/validar.mjs) recusou o storyboard com estes ERROS:\n- "
                      + "\n- ".join(res.get("erros", [])) + "\nAvisos de qualidade:\n- " + "\n- ".join(res.get("avisos", [])))
    return sb, res


# ---------------------------------------------------------------- revisão visual

def folhas_de_quadros(pasta) -> list:
    dirq = pasta / "render" / "quadros"
    arqs = sorted(dirq.glob("cena*_*.png"))
    cenas = sorted({a.name.split("_")[0] for a in arqs})
    W, H = 300, 533
    folhas = []
    for k in range(0, len(cenas), 4):
        grupo = cenas[k:k + 4]
        folha = Image.new("RGB", (W * len(grupo), H * 2), "white")
        for c, cena in enumerate(grupo):
            for r, tipo in enumerate(("inicio", "meio")):
                arq = dirq / f"{cena}_{tipo}.png"
                if arq.exists():
                    im = Image.open(arq).convert("RGB").resize((W, H))
                    d = ImageDraw.Draw(im)
                    d.rectangle([0, 0, 150, 26], fill="black")
                    d.text((6, 6), f"{cena} {tipo}", fill="white")
                    folha.paste(im, (c * W, r * H))
        caminho = dirq / f"folha_{k // 4 + 1:02d}.jpg"
        folha.save(caminho, quality=85)
        folhas.append(caminho)
    return folhas


def revisar_quadros(system, user, sb, pasta):
    import base64
    folhas = folhas_de_quadros(pasta)
    conteudo = []
    for f in folhas:
        conteudo.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                     "data": base64.b64encode(f.read_bytes()).decode()}})
    conteudo.append({"type": "text", "text": f"""Estes são os quadros de conferência do storyboard abaixo (para cada cena, o quadro do início em cima e o do meio embaixo). Confira cada cena com a checklist da seção 6 do AGENTE.md: objeto principal inteiro e em foco, personagens visíveis (não cortados nem fora do quadro) e grandes o bastante para ver o que fazem, câmera fora de objetos, nada flutuando nem atravessando o chão, textos legíveis sem brigar, cena mostrando o que a frase diz e com algo em movimento, variedade entre cenas vizinhas. O criador pediu MAIS PERSONAGENS INTERAGINDO e MAIS CONSTRUÇÕES: aponte como problema cena com cenário vazio (campo de terra sem construções ao redor) ou com um personagem sozinho parado quando poderia haver interação.

Storyboard atual:
```json
{json.dumps(sb, ensure_ascii=False, separators=(",", ":"))}
```

Se tudo estiver bom, responda só com ```json
{{"aprovado": true}}
```
Se houver problemas VISÍVEIS, responda com ```json
{{"aprovado": false, "problemas": ["cena 3: ..."], "cenas": {{"3": {{ ...a cena 3 COMPLETA corrigida... }}}}}}
```
Corrija só cenas com problema VISÍVEL; as outras ficam de fora."""})
    msgs = [{"role": "user", "content": user},
            {"role": "assistant", "content": "Storyboard pronto."},
            {"role": "user", "content": conteudo}]
    return pedir_json(system, msgs, claude(system, msgs, max_tokens=24000, modelo=MODELO_BARATO),
                      max_tokens=24000, modelo=MODELO_BARATO)


# ---------------------------------------------------------------- render

def render_quadros(slug):
    run(["node", "tools/render.mjs", f"projects/{slug}", "--quadros"])


def render_final(slug, pasta, duracao, audio):
    render = pasta / "render"
    render.mkdir(exist_ok=True)
    total = round(duracao * FPS)
    n = max(1, min(4, os.cpu_count() or 2))
    cortes = [round(total * i / n) for i in range(n + 1)]
    procs, partes = [], []
    for i in range(n):
        de = cortes[i] / FPS
        ate = duracao if i == n - 1 else cortes[i + 1] / FPS
        parte = render / f"parte{i + 1}.mp4"
        partes.append(parte)
        logf = open(render / f"render{i + 1}.log", "w")
        procs.append((subprocess.Popen(["node", "tools/render.mjs", f"projects/{slug}", "--de", f"{de:.6f}",
                                        "--ate", f"{ate:.6f}", "--saida", str(parte)],
                                       cwd=PACK, stdout=logf, stderr=subprocess.STDOUT), logf, i + 1))
    for p, logf, i in procs:
        p.wait()
        logf.close()
        if p.returncode != 0:
            raise RuntimeError(f"Render da parte {i} falhou:\n" + ler(render / f"render{i}.log")[-2000:])
    lista = render / "partes.txt"
    lista.write_text("".join(f"file '{p.name}'\n" for p in partes))
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "partes.txt",
         "-map", "0:v", "-c:v", "copy", "so_video.mp4"], cwd=render)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", "so_video.mp4", "-i", str(pasta / audio),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-af", "apad",
         "-t", str(duracao), "-movflags", "+faststart", "video.mp4"], cwd=render)
    for p in partes + [render / "so_video.mp4"]:
        p.unlink(missing_ok=True)
    return render / "video.mp4"


# ---------------------------------------------------------------- textos

def escrever_textos(pasta, roteiro, tema):
    fontes = "\n".join(f"- {f.get('afirmacao', '')} — {f.get('fonte', '')}: {f.get('url', '')}" for f in roteiro.get("fontes", []))
    (pasta / "ideia.md").write_text(f"""# {roteiro['titulo']}

- **Tema (lista do canal):** {tema}
- **Assunto:** {roteiro['assunto']}
- **Gerado automaticamente** em {datetime.date.today().isoformat()} pelo pipeline diário (scripts/video3d/criar_video.py).

## Fontes e fatos conferidos

{fontes}

**Evitado (não confirmado):** {roteiro.get('evitado', '')}
""", encoding="utf-8")
    hashtags = " ".join(roteiro.get("hashtags", []))
    (pasta / "postagem.md").write_text(f"""# Postagem — {roteiro['titulo']}

## Título
{roteiro['titulo']}

## Descrição
{roteiro['descricao']}

## Hashtags
{hashtags}

## Comentário fixado
{roteiro['comentario_fixado']}

## Fontes
{fontes}
""", encoding="utf-8")


def descricao_youtube(roteiro) -> str:
    urls = [f.get("url") for f in roteiro.get("fontes", []) if f.get("url")]
    partes = [roteiro["descricao"].strip()]
    if urls:
        partes.append("Fontes:\n" + "\n".join(dict.fromkeys(urls)))
    partes.append(" ".join(roteiro.get("hashtags", [])))
    return "\n\n".join(partes)[:4900]


# ---------------------------------------------------------------- principal

ESTADO = OUT / "estado_3d.json"


def preparar():
    """Roteiro → voz → storyboard validado e revisado. Não renderiza o vídeo
    final: deixa o estado em output/estado_3d.json para o render (no PC com
    placa de vídeo ou na nuvem) e para finalizar()."""
    for var in ("ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY"):
        if not os.environ.get(var):
            sys.exit(f"ERRO: falta {var}.")
    if not (PACK / "AGENTE.md").exists():
        sys.exit(f"ERRO: pack não encontrado em {PACK}.")

    tema, usados = escolher_tema()
    forcado = (os.environ.get("ASSUNTO_3D") or "").strip() or None
    alvo_s = random.randint(72, 100)
    log(f"Tema: {forcado or tema} | alvo {alvo_s} s")

    roteiro, sys_rot, user_rot = escrever_roteiro(tema, usados, alvo_s, forcado)
    slug = slugify(roteiro.get("slug") or roteiro["assunto"])
    if (PACK / "projects" / slug).exists():
        slug = f"{slug}-{datetime.date.today():%Y%m%d}"
    pasta = PACK / "projects" / slug
    pasta.mkdir(parents=True)
    log(f"Assunto: {roteiro['assunto']} → projects/{slug}")

    roteiro = checar_fatos(roteiro)
    palavras_alvo = round(alvo_s * PALAVRAS_POR_SEG)
    n_palavras = len(roteiro["narracao"].split())
    if not (0.9 * palavras_alvo <= n_palavras <= 1.08 * palavras_alvo):
        log(f"Roteiro com {n_palavras} palavras (alvo {palavras_alvo}); ajustando antes de gerar a voz.")
        roteiro = ajustar_tamanho(sys_rot, user_rot, roteiro, n_palavras / PALAVRAS_POR_SEG, alvo_s)
    for tentativa in range(2):
        (pasta / "narracao.txt").write_text(roteiro["narracao"].strip() + "\n", encoding="utf-8")
        run(["node", "tools/voz.mjs", "gerar", f"projects/{slug}"])
        dur = json.loads(ler(pasta / "voz.json"))["duracao"]
        log(f"Voz: {dur:.1f} s")
        if DUR_MIN <= dur <= DUR_MAX:
            break
        if tentativa == 1:
            raise RuntimeError(f"Narração com {dur:.1f} s, fora de {DUR_MIN}–{DUR_MAX} s mesmo após ajuste.")
        alvo_s = round(alvo_s * alvo_s / dur) if dur else alvo_s
        alvo_s = max(70, min(105, alvo_s))
        roteiro = ajustar_tamanho(sys_rot, user_rot, roteiro, dur, alvo_s)
    escrever_textos(pasta, roteiro, tema)
    audio = json.loads(ler(pasta / "voz.json"))["audio"]

    log("Storyboard: gerando plano de animação e cenas...")
    system, user, _, plano, sb, duracao = gerar_storyboard(roteiro, pasta, slug)
    (pasta / "plano-animacao.md").write_text(plano + "\n", encoding="utf-8")
    sb, _ = validar_e_corrigir(system, user, sb, pasta, slug, roteiro, duracao, audio)

    RODADAS = 1  # uma revisão com correção + uma conferência final (custo menor)
    for rodada in range(RODADAS + 1):
        log(f"Quadros de conferência (rodada {rodada + 1})...")
        render_quadros(slug)
        rev = revisar_quadros(system, user, sb, pasta)
        problemas = rev.get("problemas", [])
        if rev.get("aprovado") or not (rev.get("cenas") or rev.get("storyboard")):
            log("Revisão visual: aprovado.")
            break
        log(f"Revisão visual ({len(problemas)} problema(s)): " + "; ".join(problemas)[:800])
        if rodada == RODADAS:
            limite = max(3, round(0.25 * len(sb["cenas"])))
            if len(problemas) > limite:
                raise RuntimeError(f"Qualidade insuficiente depois de {RODADAS} correções ({len(problemas)} cenas com problema); "
                                   "o vídeo não será publicado.")
            log("Problemas restantes são poucos; seguindo para o render.")
            break
        corrigido = rev["storyboard"] if isinstance(rev.get("storyboard"), dict) else aplicar_patch(sb, rev)
        sb, _ = validar_e_corrigir(system, user, corrigido, pasta, slug, roteiro, duracao, audio)

    capa_t = round(min(1.6, sb["cenas"][0]["fim"] - 0.2), 2)
    OUT.mkdir(exist_ok=True)
    estado = {"tema": tema, "forcado": forcado, "slug": slug, "roteiro": roteiro,
              "duracao": duracao, "audio": audio, "capa_t": capa_t}
    ESTADO.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"slug={slug}\ncapa_t={capa_t}\n")
    log(f"Projeto pronto para render: projects/{slug} ({duracao:.1f} s)")
    return estado


def render_nuvem(estado):
    pasta = PACK / "projects" / estado["slug"]
    log("Render final na nuvem (em paralelo, sem placa de vídeo)...")
    render_final(estado["slug"], pasta, estado["duracao"], estado["audio"])
    run(["node", "tools/render.mjs", f"projects/{estado['slug']}", "--capa", f"{estado['capa_t']:.2f}"])


def finalizar(estado):
    tema, forcado, slug, roteiro, duracao = (estado[k] for k in ("tema", "forcado", "slug", "roteiro", "duracao"))
    pasta = PACK / "projects" / slug
    video = pasta / "render" / "video.mp4"
    if not video.exists() or not (pasta / "render" / "capa.png").exists():
        raise RuntimeError(f"Vídeo ou capa não encontrados em projects/{slug}/render.")
    OUT.mkdir(exist_ok=True)
    shutil.copy(video, OUT / "final_3d.mp4")
    shutil.copy(pasta / "render" / "capa.png", OUT / "capa_3d.png")
    (OUT / "script.json").write_text(json.dumps({
        "title": roteiro["titulo"][:100],
        "description": descricao_youtube(roteiro),
        "tags": roteiro.get("tags", [])[:15],
        "tiktok_caption": (roteiro["titulo"] + " " + " ".join(roteiro.get("hashtags", [])))[:2200],
        "topic": tema,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    usados_lista = json.loads(ler(USADOS)) if USADOS.exists() else []
    usados_lista.append({"tema": tema if not forcado else "pedido manual", "assunto": roteiro["assunto"],
                         "slug": slug, "titulo": roteiro["titulo"],
                         "gancho": roteiro["narracao"].strip().splitlines()[0],
                         "duracao": round(duracao, 1), "data": datetime.date.today().isoformat()})
    USADOS.write_text(json.dumps(usados_lista, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    log(f"Pronto: {roteiro['titulo']} ({duracao:.1f} s) → output/final_3d.mp4")


def main():
    etapa = sys.argv[1] if len(sys.argv) > 1 else "tudo"
    if etapa in ("preparar", "tudo"):
        estado = preparar()
    else:
        estado = json.loads(ler(ESTADO))
    if etapa in ("render-nuvem", "tudo"):
        render_nuvem(estado)
    if etapa in ("finalizar", "tudo"):
        finalizar(estado)


def relatorio_custo():
    total, linhas = custo_estimado()
    for l in linhas:
        log("Custo: " + l)
    log(f"Custo estimado do Claude nesta execução: US$ {total:.2f}")
    resumo = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo:
        with open(resumo, "a", encoding="utf-8") as f:
            f.write(f"## Custo estimado da API do Claude: US$ {total:.2f}\n\n" + "".join(f"- {l}\n" for l in linhas)
                    + "\n_Estimativa com preços de referência; o valor exato está no console da Anthropic._\n")


if __name__ == "__main__":
    try:
        main()
    finally:
        if GASTO:
            relatorio_custo()
