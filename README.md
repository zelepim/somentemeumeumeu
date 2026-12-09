# Auto History Channel

Pipeline 100% automático: gera um roteiro de curiosidade histórica,
narra, monta o vídeo com legendas e publica no YouTube — tudo via
GitHub Actions, sem precisar do seu PC ligado.

## Como funciona

```
generate_script.py   → sorteia um tema e gera roteiro (API Anthropic)
generate_audio.py    → narração em voz (edge-tts, grátis) + legendas .srt
assemble_video.py    → monta o vídeo final (fundo + legendas + áudio, via FFmpeg)
generate_thumbnail.py→ gera a thumbnail a partir do título
upload_youtube.py    → sobe tudo para o YouTube
```

O workflow `.github/workflows/publish.yml` roda essa sequência sozinho,
3x por dia (ajustável), direto nos servidores do GitHub.

## Custo

- Geração de roteiro: usa sua chave de API Anthropic (custo pequeno por vídeo, ~poucos centavos)
- Narração (edge-tts) e montagem de vídeo (FFmpeg): **grátis**
- Hospedagem/execução (GitHub Actions): **grátis** até 2.000 minutos/mês em repositório privado (mais que suficiente para alguns vídeos por dia)
- Fundo de vídeo: gradiente gerado automaticamente (grátis) — ou, opcionalmente, clipes do Pexels se você adicionar uma chave gratuita

## Configuração (passo a passo)

### 1. Chave da API Anthropic

Crie em https://console.anthropic.com/settings/keys

No GitHub do repositório: **Settings → Secrets and variables → Actions → New repository secret**
- Nome: `ANTHROPIC_API_KEY`
- Valor: sua chave

### 2. Credenciais do YouTube (OAuth)

Isso é feito **uma única vez**, manualmente, no seu computador:

1. Acesse https://console.cloud.google.com/ → crie um projeto
2. Ative a **YouTube Data API v3** (menu "APIs e serviços")
3. Em "Tela de consentimento OAuth", configure como "Externo" e adicione seu e-mail como usuário de teste
4. Em "Credenciais" → "Criar credenciais" → "ID do cliente OAuth" → tipo "Aplicativo para computador"
5. Baixe o JSON gerado e salve como `client_secret.json` na raiz deste projeto (não vai pro Git — já está no `.gitignore`)
6. Rode localmente, uma vez só:
   ```
   pip install -r requirements.txt
   python scripts/get_youtube_refresh_token.py
   ```
7. Vai abrir o navegador pra você logar com a conta do YouTube onde quer publicar. No final, o script imprime 3 valores.
8. Salve os 3 valores como secrets no GitHub (mesmo caminho do passo 1):
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `YOUTUBE_REFRESH_TOKEN`

### 3. (Opcional) Pexels para fundo de vídeo real em vez de gradiente

Crie uma chave grátis em https://www.pexels.com/api/ e salve como secret `PEXELS_API_KEY`.

### 4. (Opcional) Privacidade do vídeo publicado

Por padrão os vídeos sobem como **privados** (`private`), para você revisar antes de publicar de verdade.
Quando estiver satisfeito com a qualidade, mude a privacidade:
adicione o secret `YOUTUBE_PRIVACY_STATUS` com valor `public` ou `unlisted`.

## Rodando manualmente (teste local)

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
python scripts/generate_script.py
python scripts/generate_audio.py
python scripts/assemble_video.py
python scripts/generate_thumbnail.py
# upload exige as variáveis YOUTUBE_* também:
python scripts/upload_youtube.py
```

Os arquivos intermediários ficam em `output/` (ignorado pelo Git).

## Rodando manualmente no GitHub (sem esperar o horário agendado)

Aba **Actions** do repositório → workflow "Gerar e publicar vídeo automático" → botão **Run workflow**.

## Ajustando a frequência

Edite os `cron` em `.github/workflows/publish.yml`. Lembre-se: o horário do cron é sempre em UTC.
Você está em UTC-4 (Mato Grosso do Sul), então para rodar às 9h, 15h e 21h no seu horário,
use `cron: "0 13 * * *"`, `"0 19 * * *"` e `"0 1 * * *"`.

## Limitações a ter em mente

- **Cota da API do YouTube**: a cota padrão (10.000 unidades/dia) permite ~6 uploads/dia (cada upload custa ~1.600 unidades). Dá folga pra 3x/dia sem problema.
- **Política de conteúdo "em massa"**: o YouTube penaliza canais 100% repetitivos e sem curadoria humana. Vale revisar os primeiros vídeos manualmente (por isso o padrão é subir como privado).
- **Direitos autorais**: o fundo padrão é gerado por código (sem risco). Se ativar o Pexels, os clipes são de banco livre de direitos — ainda assim, confira a licença específica de cada clipe.
