# Media Release Manager

> ⚠️ **Projeto em estágio inicial.** Pode conter erros. A ferramenta
> **complementa** a ferramenta de geração de nomes do site — confira sempre
> os nomes, relatórios e arquivos gerados antes de compartilhar.

Aplicativo desktop (Windows 11) em Python + CustomTkinter para preparar
temporadas de séries e filmes para tracker privado: renomeação no padrão de
release, remux MP4 → MKV sem perda, conferência de áudio/vídeo (incluindo
DUAL), MediaInfo, screenshots e criação de torrent privado.

Repositório: https://github.com/scarlabs00/media-release-manager

## Requisitos

- Windows 10/11 (x64).
- Nenhuma instalação adicional para o usuário final: o instalador já inclui o
  executável, o FFmpeg/FFprobe, o MediaInfo CLI e o desinstalador.

## Instalação para usuários (recomendada)

Baixe o arquivo **`MediaReleaseManager-Setup-<versão>.exe`** na página de
[Releases](https://github.com/scarlabs00/media-release-manager/releases) e
execute-o. Não é preciso Python, FFmpeg, `.bat` nem administrador:

- Instalação por usuário em `%LOCALAPPDATA%\Programs\Media Release Manager`
  (ou para todos os usuários, se escolhido no assistente).
- FFmpeg e FFprobe embutidos em `<instalação>\ffmpeg\bin` — o app encontra
  automaticamente.
- MediaInfo CLI embutido em `<instalação>\mediainfo\bin` — o relatório de MediaInfo
  sai idêntico ao do programa MediaInfo (se ausente, o FFprobe gera os mesmos campos).
- Atalhos no Menu Iniciar e, opcionalmente, na Área de Trabalho.
- Desinstalador em **Configurações → Aplicativos → Aplicativos instalados**.
- Atualizações mantêm o mesmo `AppId` e preservam os dados do usuário em
  `%APPDATA%\MediaReleaseManager`.

### Gerar o instalador (desenvolvedor / CI)

O instalador é gerado com o **Inno Setup 6** pelo script Python
`tools/build_installer.py` (sem `.bat`):

```powershell
pip install -r requirements.txt
python tools\build_installer.py
```

O script roda os testes, gera o executável com PyInstaller (`MediaReleaseManager.spec`),
baixa/extrai o FFmpeg para `build\ffmpeg\bin` e o MediaInfo CLI para
`build\mediainfo\bin`, compila
`installer\MediaReleaseManager.iss` e grava o resultado em:

```
dist\installer\MediaReleaseManager-Setup-1.0.0.exe
```

Opções: `--skip-tests`, `--skip-pyinstaller`, `--skip-ffmpeg`,
`--ffmpeg-zip <arquivo.zip>`, `--iscc <ISCC.exe>`, `--prepare-only`, `--version X.Y.Z`.

No GitHub Actions, o workflow **Build Installer**
(`.github/workflows/build-installer.yml`) roda em `workflow_dispatch` e em tags
`v*` (publicando o `.exe` em Releases).

### Release automática (um comando)

`tools/release.py` faz bump de versão em `utils/helpers.py`, roda os testes,
cria o commit, cria a tag anotada e faz push — a tag dispara o workflow que
compila e publica o Release no GitHub:

```bash
python tools/release.py patch      # 1.0.0 -> 1.0.1
python tools/release.py minor      # 1.0.0 -> 1.1.0
python tools/release.py major      # 1.0.0 -> 2.0.0
python tools/release.py --set 1.2.3
python tools/release.py --keep     # só tag da versão atual
python tools/release.py patch --dry-run
```

## Instalação via código-fonte (desenvolvimento)

Baixe/copie a pasta do projeto e execute **`instalar.bat`** (duplo clique). Ele verifica
e instala tudo o que falta, sem precisar de administrador (uso opcional para
desenvolvimento; o usuário final não precisa dele):

1. **Python**: procura 3.13/3.12/3.10+ (inclusive `.venv` e caminhos padrão). Se não
   houver, instala o Python 3.13 via `winget` ou baixa o instalador oficial do python.org
   (com pip, launcher e Tcl/Tk) e revalida a versão mínima 3.10.
2. **tkinter**: confere se o Python escolhido tem interface gráfica (senão orienta a
   instalar o Python oficial com Tcl/Tk).
3. **FFmpeg/FFprobe**: usa o do PATH ou baixa `ffmpeg-release-essentials.zip` e extrai
   para `%APPDATA%\MediaReleaseManager\ffmpeg\bin` — o app encontra esse caminho
   automaticamente (`core/media_probe.tool_path`).
4. **MediaInfo CLI**: usa o do PATH ou baixa o pacote oficial `MediaInfo_CLI_*_Windows_x64.zip`
   e extrai para `%APPDATA%\MediaReleaseManager\mediainfo\bin` (opcional; o relatório
   usa o FFprobe no mesmo formato se ausente).
5. **`.venv` + dependências**: reaproveita o `.venv` funcional ou recria, atualiza o pip
   e instala `requirements.txt`.
6. **Diagnóstico e testes**: roda `diagnostico.py` e os testes automáticos.
7. **Executável**: gera `dist\MediaReleaseManager\MediaReleaseManager.exe` com
   PyInstaller.
8. **Atalhos**: cria atalhos na Área de Trabalho e no Menu Iniciar
   (`Media Release Manager`).

Opções úteis:

```bat
instalar.bat --check                 verifica o ambiente sem alterar nada
instalar.bat --skip-build            instala deps/FFmpeg sem gerar o .exe
instalar.bat --no-shortcuts          não cria atalhos
instalar.bat --skip-tests            pula os testes automáticos
instalar.bat --no-ffmpeg             não baixa FFmpeg (falha se não existir)
instalar.bat --ffmpeg-zip C:\x.zip   usa um zip local do FFmpeg (offline)
instalar.bat --no-mediainfo          não baixa o MediaInfo CLI (relatório via FFprobe)
instalar.bat --mediainfo-zip C:\m.zip usa um zip local do MediaInfo CLI (offline)
```

O script só pausa a janela ao final (ou em caso de erro); em automação use
`cmd /c instalar.bat --check`.

## Instalação manual (Windows 11)

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Testes (funcionam sem GUI, inclusive em WSL/Linux)

```bash
python3 -m unittest discover -s tests -t . -v
```

São 161 testes cobrindo scanner, nomenclatura (presets, inferência e prévia),
renomeação de episódios e da pasta da temporada, remux, FFprobe/DUAL,
screenshots, torrent (bencode, info_hash, mktorrent, redação de passkey em
URL de tracker), histórico/configurações, MediaInfo, empacotamento (spec, ícone,
fechamento de conexões SQLite) e instalador (detecção de Python/FFmpeg,
extração do zip, download, venv, atalhos, bootstrap `instalar.bat`), build do
instalador profissional (script `.iss`, ISCC, FFmpeg embutido e workflow de CI).

## Estrutura

```
Media-Release-Manager/
  main.py                    ponto de entrada
  MediaReleaseManager.spec    receita PyInstaller (one-dir, sem console)
  instalar.bat               instalador completo (Python, FFmpeg, .venv, exe, atalhos)
  executar.bat               cria .venv, instala deps, diagnostica e abre o app
  testar.bat                 diagnostico + testes automaticos
  empacotar.bat              testes + build do executavel (dist/) — legado
  diagnostico.py             checagem de ambiente (Python, deps, FFmpeg, pastas)
  installer/                 MediaReleaseManager.iss (Inno Setup) + aviso do instalador
  tools/build_installer.py   build profissional: PyInstaller + FFmpeg + Setup .exe
  tools/release.py           release automática: bump, testes, commit, tag e push
  tools/instalar.py          lógica do instalador/verificador (também roda no Linux)
  tools/gerar_icone.py       gera resources/icons/app.ico (stdlib apenas)
  interface/  app.py, dashboard.py, episodes.py, remux.py, audio.py, mediainfo.py,
              screenshots.py, torrent.py, history.py, settings.py, widgets.py
  core/       scanner.py, naming.py, renamer.py, remuxer.py, media_probe.py,
              mediainfo.py, screenshot_generator.py, torrent_creator.py,
              bencode.py, report_generator.py
  database/   database.py
  config/     defaults.json, settings.py
  utils/      helpers.py, logger.py, validators.py
  resources/  icons/app.ico
  tests/      test_core, test_naming, test_mediainfo, test_remux,
              test_media_probe, test_screenshots, test_torrent,
              test_report_settings, test_packaging, test_instalador,
              test_build_installer, test_release
```

## Onde ficam os dados

- Configurações do usuário: `%APPDATA%\MediaReleaseManager\settings.json` (somente overrides).
- Banco de histórico: `%APPDATA%\MediaReleaseManager\history.db`.
- Logs (com redação de passkey/tracker): `%APPDATA%\MediaReleaseManager\logs\app.log`.

## Páginas

### Dashboard

Define o **tipo de conteúdo** (`Seriado` = pasta da temporada, uma temporada
por torrent; `Filme` = arquivo do filme, sem pasta), seleciona a pasta/arquivo
e analisa. Mostra os episódios (`Episódio | Arquivo | Tamanho | Origem |
Situação`), duplicados, arquivos sem número e não reconhecidos. Permite
**Preparar prévia de renomeação**.

### Episódios (renomeação)

- A **prévia é obrigatória**: nada é renomeado sem confirmação e nunca há
  sobrescrita de arquivos existentes.
- Placeholders: `{series}`, `{season:02d}`, `{episode:02d}`, `{tags}`, `{title}`.
- **Colar exemplo**: cole um nome real (ex.:
  `Serie.S03E17.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup`) e clique em
  **Usar este padrão** para o app deduzir template e tags.
- Padrão de arquivo: `{series}.S{season:02d}E{episode:02d}{tags}`
  (ex.: `Serie.S01E01.720p.WEB-DL.H.264.DUAL-Grupo.mkv`).
- Padrão de pasta da temporada (`folder_template`): `{series}.S{season:02d}{tags}`
  (ex.: `Serie.S01.720p.WEB-DL.H.264.DUAL-Grupo/`), renomeada depois dos
  arquivos e sem sobrescrever outra pasta. Em filmes, nenhuma pasta é criada
  ou renomeada.

### MP4 → MKV (sem perda)

Página **MP4 → MKV**: enumera os `.mp4` da pasta e executa o equivalente a
`ffmpeg -i video.mp4 -map 0 -c copy video.mkv`, com:

- legendas `mov_text` convertidas para `srt` (Matroska não aceita `mov_text`);
- escrita em `.partial.mkv` e troca atômica ao final (erro/cancelamento não deixa lixo);
- validação por `ffprobe` (mesma quantidade de faixas e duração compatível);
- **nunca sobrescreve** destino existente (checkbox explícito para sobrescrever);
- MP4 original preservado sempre;
- progresso por arquivo (lido de `-progress pipe:1`), cancelamento e registro no histórico.

Destino: mesma pasta (padrão) ou subpasta `MKV`.

### Áudio e Vídeo

Página **Áudio e Vídeo** (FFprobe por episódio ou filme):

- Tabela: `Episódio | Faixas | Áudio | Idiomas declarados | Vídeo` (a coluna
  Áudio mostra os codecs/canais de cada faixa, ex.: `eac3 6ch | aac 2ch`).
- Ao selecionar uma linha, mostra os detalhes completos das faixas:
  idioma declarado (`por/pob/pt`, `eng`…), título, codec, canais, sample rate,
  bitrate, default (áudio); codec, resolução, FPS, perfil, bitrate, `pix_fmt`
  e HDR (PQ/HLG/DOVI) (vídeo).
- O idioma é sempre o **declarado nas tags**: faixa sem tag aparece como
  "não confirmado", nunca como se o idioma tivesse sido detectado pelo conteúdo.

**Regra DUAL**: quando as tags de release, o nome da pasta ou dos arquivos contêm
`DUAL` (`DUAL`, `DUAL.AUDIO`, `DUAL-Grupo`…, sem confundir com
`DUALOGIA`/`Dualizado`), o app exige `dual_audio_tracks` (padrão **2**)
idiomas de áudio declarados em **todos** os episódios:

| Situação | Resultado |
|---|---|
| ≥ 2 idiomas distintos declarados | OK |
| Faixas suficientes, todas com o mesmo idioma | Atenção |
| Faixas suficientes, mas alguma sem tag de idioma | Não confirmado |
| Menos faixas de áudio que o exigido (ou arquivo ilegível) | Falha |

No Dashboard, se `DUAL` for detectado, a verificação roda automaticamente após o
processamento e mostra quais episódios não atendem, registrando no histórico (`dual_check`).

### MediaInfo

Página **MediaInfo**: gera o relatório no mesmo formato do programa MediaInfo
(blocos Geral / Vídeo / Áudio / Texto / Imagem), com os dados reais de cada faixa —
do filme (arquivo) ou de todos os episódios da temporada. Permite copiar o texto ou
salvar `.txt`, com progresso e cancelamento. Nada é gravado na pasta da mídia.

- **MediaInfo CLI** (`mediainfo --Output=JSON --Language=raw`): quando instalado
  (caminho em `mediainfo_path`, no PATH ou em `%APPDATA%\MediaReleaseManager\mediainfo\bin`),
  usa os dados do próprio MediaInfo e monta o texto no padrão pt-BR — relatório
  idêntico ao copiado do programa (inclui `Versão do Formato`, `CABAC / Ref Frames`,
  `Bits/(Pixels*Quadros)`, `Tamanho do Fluxo`, `Normalização de diálogo`, etc.).
- **FFprobe** (fallback automático sem o MediaInfo CLI): lê os pacotes uma vez para
  obter tamanho/taxa de bits reais de cada faixa e o fim efetivo da legenda (duração
  real do último evento), a versão do Matroska (cabeçalho EBML) e o SPS/PPS do H.264
  (CABAC/ref frames). Use `mediainfo_path = "ffprobe"` para forçar o FFprobe.

### Screenshots

Página **Screenshots**, para séries (pasta da temporada) ou filmes (arquivo):

- **Quantidade de imagens** configurável (padrão 6) e **intervalo de tempo**
  em slider de duas pontas (padrão 10%–90% da duração).
- **Capturas planejadas**: em séries, episódios sorteados por imagem (editáveis
  no menu de cada linha, com **Sortear episódios**); em filmes, minutos
  sorteados (editáveis em `MM:SS` ou minutos, com **Sortear tempos**).
- Evita telas pretas: mede o brilho do frame (`signalstats.YAVG`) e tenta outra
  posição próxima (até 5 tentativas); se ainda assim for escuro, salva com aviso.
- As imagens saem na **resolução original do vídeo** (ex.: 1920×1080 num 1080p).
  `screenshot_width` (padrão `0` = original) limita a largura só se você quiser
  reduzir; nunca faz upscale.
- Saída **sempre fora da pasta da mídia** — `ensure_outside_media()` recusa destino
  igual ou dentro da pasta da série/filme; nada é criado lá.
- `screenshots_dir` relativo é resolvido a partir da pasta um nível acima da mídia
  (padrão `screenshots`); pode ser definido como caminho absoluto.
- Estrutura de saída: `<pasta_screenshots>/<Serie>/S01/Serie.S01-01.jpg` ou
  `<pasta_screenshots>/<Filme>/Nome.Do.Filme-01.jpg`.
- Galeria com miniaturas (Pillow), clique abre a imagem, botão **Gerar novamente**
  substitui as imagens, com progresso, cancelamento e registro no histórico.

### Torrent

Página **Torrent**:

- **Alvo**: pasta da temporada (seriado) ou arquivo do filme — filme é
  compartilhado como arquivo único, sem pasta.
- **Nome do torrent**: no modo Seriado é sempre o nome da pasta da temporada
  (campo bloqueado); no modo Filme, editável (padrão = nome do arquivo).
- **Tracker (announce URL)**: campo para colar a URL completa do tracker, ex.:
  `https://tracker.example/announce.php` (se incluir `?passkey=...`, a chave é
  mascarada em logs, histórico e resultado).
- **Privado** (`-p`), **piece length** (`-l`: 4 MiB = 2^22 por padrão), saída em
  `Torrents/<nome>.torrent` (relativa à pasta acima, ou caminho absoluto).
- Screenshots, `Torrents/`, relatórios e `.torrent` antigos ficam **fora** do torrent
  por padrão (apenas episódios/filme entram).
- **Conferir metadados**: lê o `.torrent` de volta e valida `info_hash`, `private`,
  piece length, contagem de peças, lista de arquivos e announce (mascarado).
- Gera exatamente o mesmo `info` que o mktorrent (validado nos testes) e usa
  libtorrent quando instalado, com fallback interno em Python puro (bencode + SHA1).
- Compatível com libtorrent **2.0 e 2.1+** (usa `create_file_entry`/`create_torrent`
  com `v1_only` no 2.1, sempre torrent v1 idêntico ao mktorrent). Qualquer erro do
  libtorrent cai automaticamente no backend interno.

Equivalente manual (exibido na própria página):

```bash
mktorrent \
  -p \
  -l 22 \
  -a "https://tracker.example/announce.php" \
  -o "Torrents/Serie.S01.720p.WEB-DL.H.264.DUAL-Grupo.torrent" \
  "Serie.S01.720p.WEB-DL.H.264.DUAL-Grupo"
```

### Histórico

Página **Histórico**: lista as operações registradas (ID, data, ação, status,
série, temporada, episódios, pasta) e exporta relatórios em **TXT**, **CSV** ou
**JSON** (`core/report_generator.py`), com tracker/passkey redigidos.

### Configurações

Campos editáveis (`config/defaults.json` / `interface/settings.py`):

- `work_dir`, `screenshots_dir`, `torrent_output_dir`
- `naming_template`, `folder_template`, `release_tags`
- `screenshot_count`, `screenshot_quality`, `screenshot_width`
- `torrent_private`, `tracker_url`, `piece_length`
- `ffmpeg_path`, `ffprobe_path`, `mediainfo_path` (CLI opcional; `auto` detecta) — com **Testar FFmpeg/FFprobe**
- `min_episode_bytes`, `dual_audio_tracks`

A seção de nomenclatura traz presets (P2P, com espaços/traço, `NxNN`, com
título), campo **Exemplo de nome final** e **Prévia do padrão** ao vivo.

## Empacotamento (executável para Windows)

```bat
empacotar.bat
```

O script cria/usa o `.venv`, instala as dependências, gera o ícone, roda todos os testes
e chama o PyInstaller com `MediaReleaseManager.spec` (modo **one-dir**, sem console).
Resultado:

```
dist\MediaReleaseManager\MediaReleaseManager.exe
```

Detalhes do spec:

- `config/defaults.json` e `resources/` são embutidos em `_MEIPASS` e resolvidos por
  `utils.helpers.project_root()`;
- inclui os dados/temas do `customtkinter`, `PIL.ImageTk` e `libtorrent` quando
  instalado no ambiente de build (opcional);
- dados do usuário (histórico, configurações, logs) continuam em
  `%APPDATA%\MediaReleaseManager`;
- FFmpeg/FFprobe não são embutidos no executável: ficam em `<instalação>\ffmpeg\bin`
  (instalador) ou em `%APPDATA%\MediaReleaseManager\ffmpeg\bin`, além do PATH e das
  Configurações. O MediaInfo CLI segue o mesmo esquema em `mediainfo\bin`.

## Segurança

- Nunca sobrescreve arquivos: conflitos são detectados na prévia e bloqueados.
- Toda renomeação exige confirmação e é registrada no histórico.
- Passkey/tracker são redigidos em logs e relatórios (`utils/logger.py:redact`).
- Conexões SQLite são curtas e sempre fechadas (`Database._session`).

## Licença

Distribuído sob a licença MIT — veja [LICENSE](LICENSE).
