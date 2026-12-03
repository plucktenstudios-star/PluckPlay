# PluckPlay para TV Samsung (Tizen OS)

Esta pasta empacota a interface do PluckPlay em um aplicativo **Tizen (`.wgt`)** usando:
- Banco local em **IndexedDB** (`tizen-library.ts`)
- Player nativo de hardware da Samsung (**`webapis.avplay`**) com controle remoto (`TizenPlayer.tsx`)
- Login e perfis sincronizados na nuvem (Supabase) e capas/sinopses via TMDB

## Como gerar o `.wgt`

```powershell
$env:PYTHONPATH = "D:\git\filmes e series\.release-work\python-tools"
cd "D:\git\filmes e series\PluckPlay\tizen"
py -3 build_wgt.py --tmdb-key-file "D:\git\filmes e series\.release-work\pluckplay-catalog-publishable.key" --out "D:\git\filmes e series\Distribuicao\Reformulacao"
```

> Se o **Tizen Studio** (`tizen.bat`) estiver instalado e configurado com seu certificado Samsung no PATH, o script assina o `.wgt` automaticamente.

## Como instalar na sua TV Samsung (Modo Desenvolvedor)

1. Na TV Samsung, abra **Apps** e digite **`12345`** no controle remoto.
2. Ative o **Modo Desenvolvedor** e informe o **IP do seu computador**, depois reinicie a TV.
3. No PC, conecte via **Tizen Studio Device Manager** (ou `sdb connect <IP_DA_TV>`) e instale o `.wgt` assinado (`tizen install -n PluckPlay-Tizen-....wgt`).
