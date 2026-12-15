# Making a release / Gerar uma release

[English](#english) · [Português](#português)

---

## English

A release is a `.zip` with PedalForge as a Windows program (`PedalForge.exe`, no Python needed; the folder keeps the name `Loader Zoom` and also has a `Loader Zoom.exe`, the same program, because 1.x loaders update only to a `.zip` with `Loader Zoom\Loader Zoom.exe`). It is built with PyInstaller from `pedalforge.spec`. The `.exe` is a small launcher (`pedalforge_exe.py`): the project's own `.py` files go inside the package as plain files and run from there, so they behave as they do from the source code. Only files tracked by git go in (no docs, nothing from Zoom, no IRs).

### 1. Test the build on your PC

1. Bump `VERSION` in `loader/version.py` (e.g. `1.0.0` → `1.1.0`) and commit it.
2. Double-click **`Build exe.bat`** (it installs `requirements-build.txt` in `.venv` and runs PyInstaller). It writes:
   - `dist\Loader Zoom\PedalForge.exe`: open it, edit a patch, build an image, and ideally send it to a pedal;
   - `dist\PedalForge-<version>-win64.zip` and `.zip.sha256` (made by `release/package.py`, also used by the workflow). The `.zip` has `release\LEIA-ME.txt` (Portuguese and English: extract everything before opening, SmartScreen, the official updaters) next to the `Loader Zoom` folder;
   - `dist\PedalForge-<version>-setup.exe`, the installer (`release/installer.iss`, Inno Setup 6), when Inno Setup is on the PC (`winget install JRSoftware.InnoSetup`). Per user, no administrator, in `%LOCALAPPDATA%\Programs\PedalForge\Loader Zoom`, so the app's own update still works; never change the script's `AppId`. After the app updates itself, `loader/updates.py` (`sync_installed_version`) fixes the version shown in Windows' installed apps.

`dist\` and `build\` are in `.gitignore`.

### 2. Publish

Push a tag with the same version:

```
git tag v1.1.0
git push origin v1.1.0
```

The **release** workflow (`.github/workflows/release.yml`) runs on GitHub's Windows machine (free for public repositories): it checks that the tag matches `loader/version.py`, builds the `.exe`, zips it with its SHA-256, builds the installer (`setup.exe`, with its SHA-256; Inno Setup comes from Chocolatey when the machine lacks it) and creates a **draft** release. Open **Releases** on GitHub, review the notes and click **Publish release**.

Only published releases count as new versions: loaders that are already installed show the "new version" bar from then on (`loader/updates.py` asks `api.github.com/repos/<repo>/releases/latest`). From 1.1 on, their **Update** button downloads the release's `PedalForge-<version>-win64.zip` and `.zip.sha256` (keep these names: `release/package.py` makes them) and runs the NEW version's `loader/apply_update.py` to swap the folders. Its command line (`--pid --target --staging --from`) is a contract between versions: keep it compatible.

If the workflow fails (Actions tab), fix it, then delete the tag (`git tag -d v1.1.0` and `git push origin :refs/tags/v1.1.0`) and push it again.

Without GitHub Actions, you can create the release by hand on the website and attach the two files from `dist\`.

### macOS

The same workflow has a second job, **macos**, that runs after the Windows one on GitHub's Apple silicon machine and adds `PedalForge-<version>-macos-arm64.zip` (and its `.sha256`) to the same draft. To build it on a Mac: `python -m PyInstaller --noconfirm --clean pedalforge.spec` makes `dist/PedalForge.app`, and `python release/package.py` zips it with `ditto` (keeps the bundle's symlinks and its ad-hoc signature). The app is not signed with an Apple Developer ID nor notarized: the first time, macOS blocks it, and the user allows it in System Settings › Privacy & Security › Open Anyway. The app never updates itself on macOS: it only opens the release page.

---

## Português

Uma release é um `.zip` com o PedalForge como programa do Windows (`PedalForge.exe`, sem precisar de Python; a pasta continua com o nome `Loader Zoom` e tem também um `Loader Zoom.exe`, o mesmo programa, porque os loaders 1.x só se atualizam para um `.zip` com `Loader Zoom\Loader Zoom.exe`). Ela é montada pelo PyInstaller a partir do `pedalforge.spec`. O `.exe` é um iniciador pequeno (`pedalforge_exe.py`): os `.py` do próprio projeto vão dentro do pacote como arquivos normais e rodam de lá, então funcionam como pelo código-fonte. Só entram arquivos versionados no git (sem docs, nada da Zoom e nenhum IR).

### 1. Testar o build no seu PC

1. Aumente o `VERSION` em `loader/version.py` (por exemplo `1.0.0` → `1.1.0`) e faça o commit.
2. Dê dois cliques no **`Build exe.bat`** (ele instala o `requirements-build.txt` no `.venv` e roda o PyInstaller). Ele gera:
   - `dist\Loader Zoom\PedalForge.exe`: abra, edite um patch, gere uma imagem e, se der, envie para um pedal;
   - `dist\PedalForge-<versão>-win64.zip` e `.zip.sha256` (feitos pelo `release/package.py`, usado também pelo workflow). O `.zip` leva o `release\LEIA-ME.txt` (português e inglês: extrair tudo antes de abrir, SmartScreen, os updaters oficiais) ao lado da pasta `Loader Zoom`;
   - `dist\PedalForge-<versão>-setup.exe`, o instalador (`release/installer.iss`, Inno Setup 6), quando o Inno Setup está no PC (`winget install JRSoftware.InnoSetup`). Por usuário, sem administrador, em `%LOCALAPPDATA%\Programs\PedalForge\Loader Zoom`, para o atualizar do próprio app continuar funcionando; nunca mude o `AppId` do script. Depois que o app se atualiza sozinho, o `loader/updates.py` (`sync_installed_version`) corrige a versão mostrada em Aplicativos instalados do Windows.

`dist\` e `build\` estão no `.gitignore`.

### 2. Publicar

Envie uma tag com a mesma versão:

```
git tag v1.1.0
git push origin v1.1.0
```

O workflow **release** (`.github/workflows/release.yml`) roda na máquina Windows do GitHub (grátis para repositórios públicos): ele confere se a tag bate com o `loader/version.py`, gera o `.exe`, zipa com o SHA-256, gera o instalador (`setup.exe`, com o SHA-256; o Inno Setup vem do Chocolatey se a máquina não tiver) e cria a release como **rascunho**. Abra **Releases** no GitHub, revise as notas e clique em **Publish release**.

Só releases publicadas contam como versão nova: a partir daí, os loaders já instalados mostram a faixa de "nova versão" (o `loader/updates.py` consulta `api.github.com/repos/<repo>/releases/latest`). A partir da 1.1, o botão **Atualizar** deles baixa o `PedalForge-<versão>-win64.zip` e o `.zip.sha256` da release (mantenha esses nomes: quem gera é o `release/package.py`) e roda o `loader/apply_update.py` da versão NOVA para trocar as pastas. A linha de comando dele (`--pid --target --staging --from`) é um contrato entre versões: mantenha compatível.

Se o workflow falhar (aba Actions), corrija, apague a tag (`git tag -d v1.1.0` e `git push origin :refs/tags/v1.1.0`) e envie de novo.

Sem o GitHub Actions, dá para criar a release à mão pelo site e anexar os dois arquivos de `dist\`.

### macOS

O mesmo workflow tem um segundo job, **macos**, que roda depois do Windows na máquina Apple silicon do GitHub e acrescenta o `PedalForge-<versão>-macos-arm64.zip` (e o `.sha256`) ao mesmo rascunho. Para gerar num Mac: `python -m PyInstaller --noconfirm --clean pedalforge.spec` cria o `dist/PedalForge.app`, e `python release/package.py` zipa com o `ditto` (mantém os links simbólicos do pacote e a assinatura ad hoc). O app não é assinado com Developer ID da Apple nem notarizado: na primeira vez o macOS bloqueia, e o usuário libera em Ajustes do Sistema › Privacidade e Segurança › Abrir Mesmo Assim. No macOS o app nunca se atualiza sozinho: só abre a página da release.
