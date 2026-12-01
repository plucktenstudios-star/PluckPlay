# PluckPlay para Windows

O aplicativo anterior usa Python e Tkinter para a interface, SQLite para a
biblioteca, Pillow para as imagens e LibVLC para reprodução. O frontend 2.0
usa React, TypeScript, Tailwind CSS, Motion e Electron. A ponte local mantém
o banco do perfil do Windows e reaproveita as rotinas Python de importação,
fichas, favoritos, sincronização e reprodução. O vídeo abre na janela nativa
do PluckPlay pelo LibVLC.

A sincronização oficial e os ajustes de VLC e TMDB ficam na tela de
Configurações do Electron. A janela nativa abre ao iniciar a reprodução.

## Abrir

Na pasta desktop, execute `npm ci` e `npm run build` quando as dependências
ainda precisarem ser instaladas. Abra `ABRIR-NOVO-PLUCKPLAY.bat` para usar o
catálogo do perfil. Use `npm start` para abrir a demonstração. O modo real
requer Python com Pillow e o VLC de 64 bits instalado. Por padrão, o catálogo
fica em `%LOCALAPPDATA%\PluckPlay\catalog.db`.

Na distribuição portátil, extraia o ZIP inteiro e abra `PluckPlay.exe`.
O ZIP inclui o Electron, o runtime Python, o VLC e o catálogo demonstrativo.
Na primeira abertura, importe uma playlist autorizada ou escolha
**Explorar demonstração**. O download está nas versões do projeto.

## Gerar o ZIP portátil

Use o Windows x64, Node.js e Python x64. Na pasta `desktop`, instale as
dependências com `npm ci` e `python -m pip install -r ../requirements.txt PyInstaller==6.22.3`.
Baixe o [ZIP oficial do VLC 3.0.24 para Windows x64](https://download.videolan.org/pub/videolan/vlc/3.0.24/win64/vlc-3.0.24-win64.zip)
e execute `python build_portable.py --vlc CAMINHO_DO_ZIP --work build-portatil --out entrega-portatil`.
O script valida o SHA-256 do VLC e gera o ZIP do PluckPlay e seu checksum.

Para capturar a demonstração nas duas resoluções, use
`npm start -- "--capture=CAMINHO_DA_PASTA"`. A captura também inclui a ficha
de uma série em 1280×800.

## Direção visual

A biblioteca usa preto e violeta com foco no conteúdo, capas verticais e
planos horizontais de retomada. A análise das telas públicas do Lumen TV
orientou a hierarquia da informação e a organização dos episódios. O
PluckPlay usa navegação, marca e imagens próprias.

A abertura percorre destaque, retomada e descoberta. A ficha reúne o
contexto para decidir o que assistir. A troca de destaque dissolve a arte,
o cabeçalho ganha contraste ao rolar e o foco evidencia o item navegável
com as setas. Ctrl+K abre a busca e Esc volta.

As imagens demonstrativas foram criadas com ImageGen. O destaque
“Horizonte de Cinzas” mostra um marco circular em uma paisagem vulcânica.
As capas e os fotogramas usam cenários originais de serra, farol, litoral,
cidade e naufrágio. Obras e sinopses da demonstração são fictícias.

## Catálogo

As telas solicitam páginas de títulos e virtualizam as linhas visíveis.
A ficha carrega episódios da temporada em lotes. O adaptador agrupa as
séries em um índice local temporário e usa o mesmo histórico e os mesmos
favoritos da versão anterior. A arte de cada título depende das fontes e
dos metadados que o catálogo já tem.
