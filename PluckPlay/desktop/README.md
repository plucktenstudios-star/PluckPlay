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

### Atualizações do Windows e Android

Publique os dois arquivos na mesma versão do GitHub. Para a Preview 5,
use `PluckPlay-2.0.0-preview.5-Windows-x64.zip` e
`PluckPlay-Android-Preview-5.apk`. Preserve o identificador e a chave de
assinatura do Android e use o número da prévia no `versionCode`.
A variante Windows com catálogo integrado usa `-Publico-Windows-x64.zip`.
O Windows mantém o banco no perfil do usuário ao abrir a versão nova
extraída em outra pasta. No Android, instale o APK por cima da versão atual.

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

Quando o TMDB está configurado, o PluckPlay procura capas ao navegar e
completa a ficha em português ao abrir um título. A biblioteca guarda os
resultados no SQLite para reaproveitá-los em outras visitas.

## Versão pública

Passe `--public-config CAMINHO_DO_JSON` ao gerar o ZIP público. Com o
Supabase, informe os endereços HTTPS e a chave publicável do projeto.

```json
{
  "catalogUrl": "https://PROJETO.supabase.co/functions/v1/pluckplay-catalog/catalogo.json.gz",
  "metadataUrl": "https://PROJETO.supabase.co/functions/v1/pluckplay-catalog/metadata",
  "playbackOrigin": "https://video.example.com",
  "publishableKey": "sb_publishable_CHAVE_DO_PROJETO"
}
```

O catálogo usa o formato compactado de `official_catalog.encode`. Cada
entrada de vídeo aponta para `playbackOrigin/v/ID_OPACO`. O serviço de
metadados responde a `GET /metadata/ID_OPACO?detail=0` para a capa e a
`detail=1` para a ficha no formato de `media_details.encode`. A chave do
TMDB e os URLs privados da M3U são dados do servidor.

O app público sincroniza na abertura, usa um perfil local próprio e
oculta Configurações e os comandos administrativos. Passe `--public-seed`
com o `catalogo.json.gz` gerado para incluir o catálogo inicial no ZIP.
Isso permite abrir a biblioteca na primeira execução sem esperar a rede.
As capas são buscadas conforme aparecem na tela.

Na hospedagem, o servidor de vídeo precisa atender a `/v/ID_OPACO` na
origem configurada. Use `prepare_public_catalog.py` com a M3U autorizada,
`--playback-origin`, `--out`, `--identity-key` e, quando disponível,
`--metadata-db` para reaproveitar o cache local. Guarde a mesma chave de
identidade para as próximas exportações, de modo que favoritos e histórico
continuem associados aos mesmos itens.

Aplique a migração em `supabase/migrations` e implemente a função de
`supabase/functions/pluckplay-catalog` no projeto. Cadastre
`TMDB_READ_ACCESS_TOKEN` em **Edge Functions → Secrets** para a busca sob
demanda. A função lê apenas o pacote do catálogo e o índice no bucket
privado, e guarda o resultado do TMDB no Postgres por título.

Use `publish_public_catalog.py PASTA_DELIVERY --project REFERÊNCIA` na
máquina administrativa. Ele troca `current.json` após subir e verificar os
arquivos da revisão. A pasta `delivery` leva o catálogo e o índice de
títulos. O arquivo `playback.sqlite` leva o mapa privado de reprodução para
o servidor de vídeo. A M3U original, o mapa e a chave de identidade devem
ficar fora dos downloads do app e do GitHub.

### Reprodução oficial

No servidor de vídeo, execute `python playback_server.py CAMINHO_DO_MAPA
--upstream HOST_DO_PROVEDOR`. O processo escuta em `127.0.0.1:8766`.
Configure o proxy HTTPS do seu domínio para encaminhar `/v/` a esse
processo, sem armazenar a resposta em cache e sem acumular o vídeo inteiro
antes de enviá-lo. Use esse domínio no `--playback-origin` da exportação.
O serviço suporta reprodução MP4 e requisições de intervalo para avanço
e retomada do vídeo. Cada `--upstream` autoriza um hostname do provedor.
Inclua também os destinos de redirecionamento confirmados pelo provedor.
