# Zoom G3 (clássica, firmware 2.10)

[English](README.md) · **Português**

## Estado

**CabIR** funcionando e gravado num pedal real:

- Ocupa o lugar do **Bomber** (ID 9), que é o único efeito sacrificado. O resto do firmware fica original.
- Knobs: IR (0–4), HPF, LPF e Level.
- FIR mono de 1024 pontos, com 5 IRs: quatro de 1024 pontos e um de 512 completado com zeros.
- Arte própria no display e nome de cada IR em 3 linhas.
- Onde fica:
  - código de áudio (1.760 B) na área da rotina do Bomber (`0xC002CB40`);
  - interface, filtros, banco de IRs, nomes e arte numa **seção AIS nova** em `0xC0108000` (10.576 de 10.952 B).
- O banco de IRs tem número mágico e soma de verificação. Se a conferência falhar, o efeito deixa passar o sinal limpo.

## Programa PedalForge: o jeito mais fácil

A página **Firmware** do programa PedalForge (`PedalForge.bat` / `PedalForge.exe`, na raiz do projeto) monta o CabIR com os **seus** IRs, sem compilador e sem linha de comando. O mesmo programa serve para a G3 e para a G5: ele reconhece a pedaleira pelo updater oficial. Ver o [README principal](../README.md#português) e o motor em [`../loader/README.pt-BR.md`](../loader/README.pt-BR.md).

Na G3 a seção nova tem 10.952 B (quatro IRs de 1024 pontos e um de 512, mais a arte do CabIR no display). O programa usa o CabIR pré-compilado em `cabir/cabir_model.json` (até 10 IRs, amostras no fim da seção), que **foi gravado e testado num pedal real** (29/11/2026), assim como a aba **IR no lugar de um CAB**. Mesmo assim, faça o backup da flash antes da primeira gravação.

Para quem mexe no código C: `python cabir/compile_model.py` recompila o modelo (precisa do CGT da TI). Ele roda um autoteste que confere que a seção montada em Python é idêntica à compilada.

## Pré-requisitos

- Python 3.12 e `pip install -r ../requirements.txt`.
- [TI C6000 CGT 8.5.0.LTS](https://www.ti.com/tool/C6000-CGT) (`cl6x`). Defina `C6000_CGT` com a pasta da instalação; se não definir, os scripts procuram em `~/Downloads/ti-cgt-c6000_8.5.0.LTS`.
- O updater oficial **"Zoom G3v2 G3X System v2.10 Updater.exe"**. O loader e o `loader/update.py` conferem o SHA-256.

## Variáveis de ambiente

| Variável | Para quê | Padrão |
|---|---|---|
| `G3_SECTIONS` (ou o antigo `G3_SECOES`) | pasta com as seções extraídas pelo `g3_extract.py` | `g3/work/sections_2.10` |
| `C6000_CGT` | instalação do compilador da TI | `~/Downloads/ti-cgt-c6000_8.5.0.LTS` |
| `CABIR_TMP` | pasta para os temporários do build | temporário do sistema |
| `G3_IMAGES` (ou o antigo `G3_IMAGENS`) | pasta inicial da janela do `loader/update.py` | pasta atual |

No Git Bash, use `MSYS_NO_PATHCONV=1` nos comandos com `--bank`. Sem isso, os argumentos com "/" e "," viram caminhos.

## Gerar a imagem com o CabIR

Rodar de dentro de `g3/`:

```sh
# 1. extrair as seções do updater (uma vez)
python g3_extract.py "<Zoom G3v2 G3X System v2.10 Updater.exe>" work/sections_2.10

# 2. converter cada IR (.wav) num header C (512 ou 1024 pontos)
python cabir/make_ir_header.py "<seu IR>.wav" --name ir_a --n 1024 --output cabir/ir_a.h
#    ... um por IR, até 5 (o espaço da seção manda: hoje 4x1024 + 1x512)

# 3. arte do display
python cabir/make_art.py

# 4. compilar o CabIR e montar a seção nova
MSYS_NO_PATHCONV=1 python cabir/build_cabir_section.py cabir/cabir_f14.c --format 2 \
  --extra cabir/ui_stubs.asm \
  --bank "cabir/ir_a.h=IR/NOME/LINHA3,cabir/ir_b.h=IR/NOME/LINHA3,..." \
  --art cabir/cabir_art.rle --knobs cabir/f14_knobs.json --bomber-code \
  --output cabir/f14_cabir.json --section cabir/f14_section.bin

# 5. aplicar no firmware e gerar o .bin
python g3_rebuild_image.py "<updater.exe>" output_f14 \
  --changes cabir/f14_cabir.json --new-section C0108000=cabir/f14_section.bin
```

O máximo do knob IR é o campo `+0x0A` do registro "IR" em `cabir/f14_knobs.json`, e tem de ser igual ao número de IRs menos 1.

Com os mesmos 5 IRs da versão gravada, esses passos reproduziam a imagem byte a byte (SHA-256 `6b42b946…44c6`) enquanto a arte ainda tinha os dois alto-falantes e o footswitch; a arte atual (só "CabIR" no painel, 396 B) muda apenas os bytes da arte.

## Gravar

0. Tenha um backup da flash ([`docs/hardware/backup-flash.md`](docs/hardware/backup-flash.pt-BR.md)).
1. Pedal com POWER em OFF. Segure os dois PATCH SELECT (▼ e ▲) e conecte o USB. O display mostra "Ready for version update!".
2. Rode `Update Zoom.bat`, na raiz do projeto (ou `python ../loader/update.py output_f14/bin_resource_mod.bin --updater "<updater.exe>"`). O script valida a imagem e grava pela USB (`--official` abre o updater da Zoom no lugar).

A imagem tem de terminar em `0xF3000`, e o `g3_rebuild_image.py --new-section` já completa com zeros até lá. Um fim em `0xF2108` travou o carregador em "Now Writing".

**Recuperação:** uma gravação interrompida não afeta o modo de atualização (testado). Basta repetir o passo 1 e gravar uma imagem conhecida ou o updater original.

## Processamento liberado (372 MHz)

O DSP da G3 é um **TMS320C6745BPTP3**: grau de velocidade 3, especificado pela TI até **375 MHz** (datasheet SPRS377F), a mesma peça que a G5 roda a ~372 MHz. O firmware 2.10 da Zoom põe 300 MHz. Com **Liberar o processamento da G3** ligado (Configurações do PedalForge), o `g3_clock372.py` acrescenta à imagem:

- o gancho de boot [`clock372/pll372.asm`](clock372/pll372.asm) (288 B, já montado em `pll372.bin`), chamado do `c_int00`: PREDIV /2, PLLM x31 = 372 MHz, SDRAM a 124 MHz pelo SYSCLK5 com o refresh da G5;
- os divisores da UART2 (a ligação com o subsystem, 125.000 baud) e do SPI0 para SYSCLK2 = 186 MHz (sem eles a G3 mostra "Subsystem is writing" a cada boot);
- a constante 300.000.000 do firmware -> 372.000.000, e o limite de admissão de DSP 210 -> 260 (210 x 372 / 300).

O gancho vai numa seção AIS própria em `0xC0100000` quando sobram 300 B na flash; senão (imagem NAM com 5 IRs), depois dos gabinetes no fim da área de código do Bomber. Os dois foram gravados e conferidos numa G3 (07–08/12/2026): orçamento de 8.435 ciclos/amostra (= a G5), boot, botões, tela, som, NAM + 5 IRs e CabIR OK; cadeias de 236,55, 248,85, 259,57 e NAM + HW STACK (255,56) tocaram limpo, e um terceiro amp de 89,43 (268,29) foi recusado. Ligado, o CabIR cabe 4 IRs de 1024 pontos.

## Afinador melhorado

O afinador da Zoom faz a média do período em ~100 ms e acende o verde abaixo de 1,7 cent sem histerese, então perto da afinação (principalmente nas cordas graves) ele fica trocando entre verde e vermelho. Com **Afinador melhorado na G3** ligado (Configurações), o `g3_tuner.py` acrescenta à imagem uma seção nova em `0xC0105000` (3.872 B, já montada em [`tuner/tuner.bin`](tuner/); fonte `tuner.c`, `gauge.c` e as entradas `.asm`, refeita com `tuner/build_tuner.py` e o compilador C6000 8.3 da TI) e dois patches:

- o código de desvio da tarefa do afinador (`0xC0025F80`) desvia para `tuner_pos`: a leitura em cents é suavizada (recomeça numa troca de nota ou num salto de mais de 12 cents), a primeira leitura depois de recomeçar (o ataque da palhetada) é ignorada, e o verde acende abaixo de 1,7 cent e só apaga acima de 3,5 cents;
- a tela do afinador (`0xC00145EC`) chama `gauge_draw`: no modo cromático o visor do meio mostra um relógio de -50 a +50 cents com a nota e a oitava, a frequência em Hz (pela calibração, 435–445 Hz) e os cents. GUITAR, OPEN e DADGAD mantêm a tela da Zoom.

Gravado e conferido numa G3 (22/12/2026), com 372 MHz ligado.

## Ritmo sem bateria

Os 5 sons do ritmo (bumbo, caixa, chimbal fechado e aberto, clique) ocupam a seção 17 (`0xC0110000`, 90.172 B). Com **Tirar a bateria do ritmo da G3** ligado (Configurações), o `g3_rhythm.py` aponta as 5 entradas da tabela de sons (registro `.cinit` em `0xC00D5D50`) para o clique e o `g3_rebuild_image.py --replace-section` corta a seção 17 para só o clique (2.768 B). O metrônomo (padrões GUIDE e Metro) e todos os outros padrões tocam o clique; o código da Zoom não muda.

Os 87.404 B liberados vão para as seções novas: a janela do CabIR cresce para 32 KB (até 10 IRs de 1024 pontos, com 372 MHz e o afinador). A imagem continua terminando em `0xF3000`: o enchimento de zeros vai numa seção na RAM que os sons cortados usavam. Para ter a bateria de volta, desligue, gere e grave de novo. Montado e conferido sem a pedaleira (5 e 10 IRs de 1024 com 372 MHz e o afinador) e gravado numa G3 (22–24/12/2026, 5 e 6 IRs de 1024 com 372 MHz e o afinador): o ritmo toca só o clique.

## Scripts

| Script | Função |
|---|---|
| [`../loader/`](../loader/README.pt-BR.md) | O motor por trás do programa (G3 e G5): `core.py`, `update.py`, `zoom_usb.py`. |
| `cabir/compile_model.py` | Compila o CabIR uma vez e grava `cabir/cabir_model.json` (só para quem altera o C). |
| `g3_extract.py` | Extrai do updater as seções do firmware e o catálogo de efeitos. |
| `g3_map_effects.py` | Mapa dos efeitos (descritores, parâmetros, código); classe `Mem` usada pelos outros scripts. |
| `ais_parse.py` | Lê um stream AIS (formato de boot do DSP). |
| `g3_rebuild_image.py` | Aplica alterações (CABs, rótulos, JSON de patches, seção nova, seção 17 menor) e gera o `.bin`. |
| `g3_clock372.py` / `g3_tuner.py` / `g3_rhythm.py` | Os modos opcionais: 372 MHz, afinador melhorado (`tuner/`), ritmo sem bateria. |
| `g3_check_dump.py` | Confere um dump da flash (CH341A) depois de uma gravação. |
| `g3_cab_response.py` | Resposta em frequência dos CABs originais. |
| `g3_cab_fit.py` | Ajusta um IR aos biquads de um CAB (substituição só de dados). |
| `g3_ir_survey.py` | Avalia uma pasta de IRs: comprimento, cauda, ajuste. |
| `g3_cabir_sim.py` / `g3_compare_cabs.py` | Simulam CAB original × IR convertido em CAB × CabIR (FIR). |
| `g3_measure.py` | Mede a resposta do pedal com um sweep gravado pela interface USB. |
| `cabir/` | Código do CabIR (C para C674x), build, geradores de header de IR, filtros e arte. |
| [`sim/`](sim/README.pt-BR.md) | Simulador de pedais: roda o código C de um efeito no PC sobre um WAV, como a G3 o chama, e desenha a tela dele. |
| [`nam/`](nam/README.pt-BR.md) | Captura NAM A2 Lite como efeito (teste de viabilidade, imagem sem o CabIR). |

## Documentação

- [`docs/hardware/backup-flash.md`](docs/hardware/backup-flash.pt-BR.md): backup da flash com CH341A (pontos na placa, ligação, cuidados, mapa da flash e recuperação). **Leia antes de gravar.**
- [`docs/g3_effects_map_2.10.md`](docs/g3_effects_map_2.10.md): mapa dos efeitos do firmware 2.10.
- [`docs/g3_firmware_effects_2.10.md`](docs/g3_firmware_effects_2.10.md): catálogo dos efeitos.
- [`docs/disassembly.pt-BR.md`](docs/disassembly.pt-BR.md): como fazer o disassembly do firmware (G3 e G5) com as ferramentas da TI.
- [`docs/work-diary.md`](docs/work-diary.md): o diário de trabalho do port para a G3: cada achado, hipótese e decisão, sessão a sessão. É um registro histórico; o estado atual está nos READMEs.
