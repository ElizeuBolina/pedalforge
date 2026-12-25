# Simulador de pedais da G3

[English](README.md) · **Português**

Experimente o código C de um efeito no PC antes de colocá-lo numa imagem. O simulador roda **o mesmo arquivo `.c`** que o compilador da TI monta para a pedaleira, do jeito que o firmware da G3 (2.10) o chama: a rotina de áudio `<nome>_p24()` sem argumentos, 8 amostras por chamada a 44,1 kHz, áudio em float no lugar (L e depois R), knobs, ganhos de liga/desliga (com a rampa de 16 ms do firmware), estado do slot (0xCC bytes zerados) e memória de trabalho (441.000 B).

- `sim_mem.h`: a memória da G3 como o efeito a vê. Os macros `FW_*` do efeito apontam para esses arrays em vez dos endereços da pedaleira; o código do efeito não muda.
- `sim_host.c`: chama a rotina p24 sobre um arquivo de áudio, aplica mudanças de knob e liga/desliga no tempo e informa pico, amostras acima da escala cheia e NaN/inf.
- `pedal_sim.py`: compila os dois com o efeito (cache), converte o WAV, roda, grava o WAV de saída e, opcionalmente, desenha a tela do efeito.
- `exemplos/drive.c`: um overdrive simples no mesmo formato, para começar um pedal novo. Também compila com o compilador da TI sem a biblioteca de execução (`-mv6740 -o3`).

## Requisitos

- O Python do PedalForge (numpy, scipy, soundfile, Pillow).
- **Zig** (o compilador C do PC, portátil): <https://ziglang.org/download>. O `pedal_sim.py` procura `ZIG=caminho\zig.exe`, depois `zig` no PATH, depois `%LOCALAPPDATA%\Programs\zig\zig.exe`. O simulador é compilado em 32 bits para que as tabelas do firmware (knobs a cada 44 B, ponteiros a cada 4 B) mantenham o layout.
- Para `--tela`: o atualizador da Zoom G3 2.10 (`--updater`, `G3_UPDATER` ou o das Configurações do PedalForge).

## Uso

```
python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --out drive.wav --knob 0=60 --knob 1=50 --knob 2=100
python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --in guitarra.wav --out drive.wav --event 2.0:off --event 3.0:on --event 4.0:knob:0:100
python g3/sim/pedal_sim.py g3/cabir/cabir_f14.c --in guitarra.wav --out cab.wav --ir V30.wav --ir Twin.wav --knob 0=1 --knob 3=100 --knob 2=10
python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --tela drive.png --title Drive --labels GAIN,TONE,LEVEL
```

- Sem `--in`, a entrada é um sinal de teste de cordas dedilhadas (Karplus-Strong). WAV em escala cheia = ±1,0 nos buffers do efeito (como as capturas NAM esperam); `--gain-db` muda isso.
- `--knob k=valor`: o valor bruto, como a pedaleira guarda (CabIR: 0 IR, 1 HPF, 2 LPF, 3 Level). `--event t:on|off` e `t:knob:k:valor` (t em segundos); `--off` começa em bypass.
- `--ir` (até 10, `--taps`): o banco do CabIR, convertido como o app converte (`core.process`).
- `--tela`: a arte do efeito como a pedaleira mostra (`make_art.custom_art`, a partir da arte do Z-Organ): título no painel branco, até 3 nomes de knob na faixa preta.

Ele imprime uma linha JSON: amostras, chamadas, pico, `clipped` (amostras acima de 1,0, que a pedaleira corta), `not_finite` (chamadas que deram NaN/inf) e `pc_realtime_x`.

## O que ele não mostra

- **O custo no DSP.** O tempo do PC só serve para comparar versões do mesmo efeito. O orçamento do DSP da G3 é medido na pedaleira (`nam/nam_g3.c`, `NAM_PROBE`).
- As outras partes de um efeito na pedaleira: a entrada, os descritores, as páginas de knobs, a arte dentro da imagem e o espaço na flash. Isso continua sendo papel do builder do efeito (como `cabir/build_cabir.py`).
- O próprio código da Zoom: rodar os efeitos dela precisaria de um emulador do C674x.

## Conferido

`tests/test_pedal_sim.py`: o `cabir_f14.c` do CabIR no simulador é igual a uma convolução no numpy com o mesmo IR (até o arredondamento do float); em bypass, a saída é exatamente a entrada; a rampa de liga/desliga; as fontes da tela.
