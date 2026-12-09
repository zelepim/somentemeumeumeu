# Auto History Channel

Pipeline 100% automático: gera um roteiro de curiosidade histórica,
narra, monta o vídeo com legendas e publica no YouTube — tudo via
GitHub Actions, sem precisar do seu PC ligado.

## Como funciona

```
generate_script.py   → sorteia um tema e gera roteiro em CENAS (API Anthropic)
generate_audio.py    → narração em voz (edge-tts, grátis) + legendas .srt + timeline.json
assemble_video.py    → busca 1 foto por cena (Pexels), aplica zoom (Ken Burns), concatena, queima legendas + áudio
generate_thumbnail.py→ gera a thumbnail a partir do título
upload_youtube.py    → sobe tudo para o YouTube
```

O roteiro não é mais um bloco único de texto: a IA já divide em cenas
(1-3 frases cada), e cada cena vem com um termo de busca de imagem em
inglês. Isso é o que permite trocar a imagem de fundo junto com o que
está sendo narrado, em vez de um fundo único e estático.

O workflow `.github/workflows/publish.yml` roda essa sequência sozinho,
3x por dia (ajustável), direto nos servidores do GitHub.

### Versão "estilo Roblox"

Existe um segundo pipeline, em paralelo, que usa o MESMO roteiro e a
MESMA narração/legenda, mas troca a parte visual: em vez de buscar
fotos reais, desenha dois personagens blocados (estilo "Roblox
storytime", aqueles vídeos de dois avatares sentados num banco contando
uma história) e anima um balanço sutil + piscadas — gerado inteiramente
em Python/Pillow, sem precisar de Blender nem do Roblox Studio (seria
pesado demais pra rodar de graça no GitHub Actions).

```
roblox_character.py        → desenha o cenário (banco, céu, árvores) e os dois personagens blocados
assemble_video_roblox.py   → renderiza alguns segundos de animação, repete em loop (ffmpeg) até cobrir o áudio, queima legenda+áudio
```

Workflow separado: `.github/workflows/publish_roblox.yml`, rodando em
horários diferentes do pipeline com fotos reais, publicando como um
vídeo à parte (título com sufixo " (Roblox)"). Usa as mesmas secrets
já configuradas (não precisa configurar nada a mais).

Para rodar localmente: `python scripts/assemble_video_roblox.py` depois
dos dois primeiros passos (gera `output/final_roblox.mp4`).

### Versão "infográfico 3D isométrico"

Terceiro pipeline, também em paralelo, no estilo visto em vídeos de
dados/curiosidades (campo em grade vista de cima em ângulo, objetos
baixo-poli simples — prédio, navio, pilha de moedas, etc. — plaquinha
com o título do vídeo no topo). A cada cena do roteiro, um objeto
genérico é escolhido por palavras-chave do termo de busca daquela cena
(ex.: "ship"/"sea" vira um naviozinho, "gold"/"treasure" vira uma
pilha de moedas) — não ilustra o fato específico, é um cenário
consistente reaproveitado em todo vídeo da série, assim como no
pipeline Roblox.

```
isometric_scene.py        → desenha a grade isométrica, os objetos baixo-poli e a plaquinha do título
assemble_video_isometric.py → gera uma imagem por cena, aplica o mesmo zoom (Ken Burns), concatena, queima legenda+áudio
```

Workflow: `.github/workflows/publish_isometric.yml`, também em
horário próprio, usando as mesmas secrets (título com sufixo " (3D)").

Para rodar localmente: `python scripts/assemble_video_isometric.py`
depois dos dois primeiros passos (gera `output/final_isometric.mp4`).

## Custo

- Geração de roteiro: usa sua chave de API Anthropic (custo pequeno por vídeo, ~poucos centavos)
- Narração (edge-tts) e montagem de vídeo (FFmpeg): **grátis**
- Hospedagem/execução (GitHub Actions): **grátis** até 2.000 minutos/mês em repositório privado (mais que suficiente para alguns vídeos por dia)
- Fotos de fundo (Pexels): **grátis** (chave gratuita, sem cartão de crédito) — sem ela, cai num gradiente gerado por código (também grátis, mas bem menos interessante visualmente)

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

### 3. Fotos reais em vez de gradiente (opcional, mas recomendado)

O pipeline tenta, nessa ordem: **Openverse** (não precisa de chave nenhuma) → **Pixabay** →
**Pexels** → gradiente gerado por código. Então, na maioria dos casos, você não precisa
configurar nada aqui — só configure Pixabay/Pexels se quiser mais variedade de fotos ou se
o Openverse não achar resultado bom pra algum tema específico. (O Pixabay, em particular,
costuma bloquear requisições vindas do GitHub Actions — por isso ele não é mais a primeira opção.)

**Pixabay** (normalmente libera conta na hora):
1. Acesse https://pixabay.com/api/docs/ e crie uma conta grátis
2. Copie a "API Key" que aparece no painel da sua conta
3. Salve como secret `PIXABAY_API_KEY` no GitHub

**Pexels** (alternativa — às vezes pausa a emissão de chaves novas temporariamente):
1. Acesse https://www.pexels.com/api/ e crie uma conta grátis (sem cartão de crédito)
2. Copie a "API Key" que aparece no painel
3. Salve como secret `PEXELS_API_KEY` no GitHub

### 4. (Opcional, pago) Narração com ElevenLabs em vez de edge-tts

Por padrão a narração usa o edge-tts (gratuito, mas com vozes mais "robotizadas").
Configurando os dois secrets abaixo, o pipeline passa a usar a API da ElevenLabs
(vozes bem mais naturais/expressivas, custo de centavos por vídeo) — se a chave não
estiver configurada, ou a chamada falhar por qualquer motivo, ele cai automaticamente
de volta pro edge-tts gratuito, então nada quebra.

1. Crie uma conta em https://elevenlabs.io (tem um plano de teste de US$1 no primeiro mês)
2. Gere uma API key em Settings → API Keys, e salve como secret `ELEVENLABS_API_KEY`
3. Escolha uma voz em português na Voice Library (ex.: "Yasmin Alves", "Paulo", "Scheila"
   ou "Roberta") e clique em "Add to my voices"
4. Pegue o **Voice ID** dessa voz (aparece na página da voz, ou via `GET
   https://api.elevenlabs.io/v1/voices` com o header `xi-api-key`) e salve como secret
   `ELEVENLABS_VOICE_ID`

### 5. (Opcional) Publicação automática no TikTok

Além do YouTube, o pipeline também publica no TikTok via **Content Posting API**
(Direct Post), reaproveitando o mesmo vídeo final. Resumo do setup (feito uma vez):

1. Crie um app em https://developers.tiktok.com, adicione os produtos **Login Kit**
   e **Content Posting API** (com Direct Post habilitado)
2. Configure uma Privacy Policy URL e Terms of Service URL (pode usar GitHub Pages
   do próprio repositório — veja a pasta `docs/`) e verifique as URLs
3. Cadastre um **Redirect URI** no Login Kit (ex.: uma página estática que mostre o
   parâmetro `code` da query string — veja `docs/oauth-callback.html`)
4. Enquanto o app não passa pela auditoria da TikTok, use a aba **Sandbox** (com um
   Target user cadastrado) pra testar — posts via app não auditado saem como privados
5. Faça o login OAuth uma única vez abrindo a URL de autorização
   (`https://www.tiktok.com/v2/auth/authorize/?client_key=...&scope=user.info.basic,video.publish,video.upload&response_type=code&redirect_uri=...`)
   e pegue o `code` retornado
6. Troque esse `code` pelos tokens — o workflow utilitário
   `.github/workflows/tiktok_oauth_exchange.yml` (`workflow_dispatch`) faz essa troca
   usando os secrets `TIKTOK_CLIENT_KEY`/`TIKTOK_CLIENT_SECRET`, já que a chamada
   precisa de acesso à internet que o ambiente de desenvolvimento pode não ter
7. Salve os secrets `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` e
   `TIKTOK_REFRESH_TOKEN` (o valor retornado pela troca acima)

**Importante — refresh token rotativo:** a cada renovação de `access_token`, a TikTok
invalida o `refresh_token` anterior e emite um novo (válido por 180 dias a partir do
uso). Por isso, depois de cada publicação, `upload_tiktok.py` tenta reescrever
sozinho o secret `TIKTOK_REFRESH_TOKEN` do repositório usando a API do GitHub — para
isso funcionar, crie um **Personal Access Token** (classic, escopo `repo`) e salve
como secret `GH_PAT_FOR_SECRETS`. Sem esse PAT, a publicação ainda funciona
normalmente, mas o `refresh_token` salvo fica desatualizado e o próximo run vai
falhar ao tentar renovar — nesse caso, repita o fluxo de login OAuth (passos 5–7)
pra gerar um token novo.

Como as outras integrações do projeto, qualquer falha no TikTok (token expirado,
app ainda não auditado, etc.) é tratada como não-fatal: o pipeline continua e
publica no YouTube normalmente mesmo que o TikTok falhe.

### 6. (Opcional) Privacidade do vídeo publicado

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
