# Zoom G3 (classic, firmware 2.10)

**English** · [Português](README.pt-BR.md)

## Status

**CabIR** works and has been flashed to a real pedal:

- It takes the place of **Bomber** (ID 9), the only effect sacrificed. The rest of the firmware stays original.
- Knobs: IR (0–4), HPF, LPF and Level.
- 1024-tap mono FIR with 5 IRs: four of 1024 taps and one of 512 zero-padded.
- Its own display art and a 3-line name for each IR.
- Where it lives:
  - audio code (1,760 B) in Bomber's routine area (`0xC002CB40`);
  - UI, filters, IR bank, names and art in a **new AIS section** at `0xC0108000` (10,576 of 10,952 B).
- The IR bank has a magic number and a checksum. If the check fails, the effect passes the dry signal through.

## PedalForge program: the easiest way

The **Firmware** page of the PedalForge program (`PedalForge.bat` / `PedalForge.exe`, in the project root) builds CabIR with **your** IRs, with no compiler and no command line. The same program serves the G3 and the G5: it recognizes the pedal from the official updater. See the [main README](../README.md#usage) and the engine in [`../loader/README.md`](../loader/README.md).

On the G3 the new section has 10,952 B (four IRs of 1024 taps and one of 512, plus CabIR's display art). The program uses the precompiled CabIR in `cabir/cabir_model.json` (up to 10 IRs, samples at the end of the section), which **has been flashed and tested on a real pedal** (2026-11-29), and so has the **IR in place of a CAB** tab. Even so, back up the flash before your first flash.

For people changing the C code: `python cabir/compile_model.py` recompiles the model (needs TI's CGT). It runs a self-test that checks that the section assembled in Python is identical to the compiled one.

## Requirements

- Python 3.12 and `pip install -r ../requirements.txt`.
- [TI C6000 CGT 8.5.0.LTS](https://www.ti.com/tool/C6000-CGT) (`cl6x`). Set `C6000_CGT` to the install folder; if unset, the scripts look in `~/Downloads/ti-cgt-c6000_8.5.0.LTS`.
- The official updater **"Zoom G3v2 G3X System v2.10 Updater.exe"**. The loader and `loader/update.py` check the SHA-256.

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `G3_SECTIONS` (or the older `G3_SECOES`) | folder with the sections extracted by `g3_extract.py` | `g3/work/sections_2.10` |
| `C6000_CGT` | TI compiler install | `~/Downloads/ti-cgt-c6000_8.5.0.LTS` |
| `CABIR_TMP` | folder for build temporaries | system temp |
| `G3_IMAGES` (or the older `G3_IMAGENS`) | starting folder for the `loader/update.py` window | current folder |

In Git Bash, use `MSYS_NO_PATHCONV=1` for commands with `--bank`. Without it, arguments containing "/" and "," get turned into paths.

## Building the image with CabIR

Run from inside `g3/`:

```sh
# 1. extract the sections from the updater (once)
python g3_extract.py "<Zoom G3v2 G3X System v2.10 Updater.exe>" work/sections_2.10

# 2. convert each IR (.wav) into a C header (512 or 1024 taps)
python cabir/make_ir_header.py "<your IR>.wav" --name ir_a --n 1024 --output cabir/ir_a.h
#    ... one per IR, up to 5 (the section size decides: currently 4x1024 + 1x512)

# 3. display art
python cabir/make_art.py

# 4. compile CabIR and build the new section
MSYS_NO_PATHCONV=1 python cabir/build_cabir_section.py cabir/cabir_f14.c --format 2 \
  --extra cabir/ui_stubs.asm \
  --bank "cabir/ir_a.h=IR/NAME/LINE3,cabir/ir_b.h=IR/NAME/LINE3,..." \
  --art cabir/cabir_art.rle --knobs cabir/f14_knobs.json --bomber-code \
  --output cabir/f14_cabir.json --section cabir/f14_section.bin

# 5. apply to the firmware and generate the .bin
python g3_rebuild_image.py "<updater.exe>" output_f14 \
  --changes cabir/f14_cabir.json --new-section C0108000=cabir/f14_section.bin
```

The IR knob maximum is the `+0x0A` field of the "IR" record in `cabir/f14_knobs.json`, and it must equal the number of IRs minus 1.

With the same 5 IRs as the flashed version, these steps reproduced the image byte for byte (SHA-256 `6b42b946…44c6`) while the art still had the two speakers and the footswitch; the current art (only "CabIR" in the panel, 396 B) changes only the art bytes.

## Flashing

0. Have a flash backup ([`docs/hardware/backup-flash.md`](docs/hardware/backup-flash.md)).
1. Pedal with POWER OFF. Hold both PATCH SELECT buttons (▼ and ▲) and plug in USB. The display shows "Ready for version update!".
2. Run `Update Zoom.bat` in the project root (or `python ../loader/update.py output_f14/bin_resource_mod.bin --updater "<updater.exe>"`). The script validates the image and writes it over USB (`--official` opens the Zoom updater instead).

The image must end at `0xF3000`, and `g3_rebuild_image.py --new-section` already zero-pads up to there. An image ending at `0xF2108` hung the bootloader at "Now Writing".

**Recovery:** an interrupted flash does not affect update mode (tested). Just repeat step 1 and flash a known image or the original updater.

## Unlocked processing (372 MHz)

The G3's DSP is a **TMS320C6745BPTP3**: speed grade 3, rated by TI up to **375 MHz** (datasheet SPRS377F), the same part the G5 runs at ~372 MHz. Zoom's firmware 2.10 sets 300 MHz. With **Liberar o processamento da G3** on (PedalForge's Configurações), `g3_clock372.py` adds to the image:

- the boot hook [`clock372/pll372.asm`](clock372/pll372.asm) (288 B, prebuilt in `pll372.bin`), called from `c_int00`: PREDIV /2, PLLM x31 = 372 MHz, SDRAM at 124 MHz from SYSCLK5 with the G5's refresh;
- UART2 (the link with the subsystem, 125,000 baud) and SPI0 dividers for SYSCLK2 = 186 MHz (without them the G3 shows "Subsystem is writing" at every boot);
- the firmware's 300,000,000 constant -> 372,000,000, and the DSP admission limit 210 -> 260 (210 x 372 / 300).

The hook goes in its own AIS section at `0xC0100000` when the flash has 300 B left, else (a NAM image with 5 IRs) after the cabinets at the end of the Bomber code area. Both were flashed and checked on a G3 (07–08/12/2026): budget 8,435 cycles/sample (= the G5), boot, buttons, display, sound, NAM + 5 IRs and CabIR fine; chains of 236.55, 248.85, 259.57 and NAM + HW STACK (255.56) played clean, a third 89.43 amp (268.29) was refused. With it on, CabIR takes 4 IRs of 1024 taps.

## Scripts

| Script | Purpose |
|---|---|
| [`../loader/`](../loader/README.md) | The engine behind the program (G3 and G5): `core.py`, `update.py`, `zoom_usb.py`. |
| `cabir/compile_model.py` | Compiles CabIR once and writes `cabir/cabir_model.json` (only for people changing the C code). |
| `g3_extract.py` | Extracts the firmware sections and the effect catalog from the updater. |
| `g3_map_effects.py` | Effect map (descriptors, parameters, code); the `Mem` class used by the other scripts. |
| `ais_parse.py` | Reads an AIS stream (the DSP boot format). |
| `g3_rebuild_image.py` | Applies changes (CABs, labels, patch JSON, new section) and generates the `.bin`. |
| `g3_check_dump.py` | Checks a flash dump (CH341A) after flashing. |
| `g3_cab_response.py` | Frequency response of the original CABs. |
| `g3_cab_fit.py` | Fits an IR to a CAB's biquads (data-only replacement). |
| `g3_ir_survey.py` | Evaluates a folder of IRs: length, tail, fit. |
| `g3_cabir_sim.py` / `g3_compare_cabs.py` | Simulate original CAB × IR converted to a CAB × CabIR (FIR). |
| `g3_measure.py` | Measures the pedal's response with a sweep recorded through the USB interface. |
| `cabir/` | CabIR code (C for C674x), build, IR header generators, filters and art. |
| [`sim/`](sim/README.md) | Pedal simulator: runs an effect's C code on the PC on a WAV, as the G3 calls it, and draws its screen. |
| [`nam/`](nam/README.md) | NAM A2 Lite capture as an effect (feasibility test, no CabIR in the image). |

## Documentation

- [`docs/hardware/backup-flash.md`](docs/hardware/backup-flash.md): flash backup with a CH341A (board points, wiring, caveats, flash map and recovery). **Read before flashing.**
- [`docs/g3_effects_map_2.10.md`](docs/g3_effects_map_2.10.md): map of the 2.10 firmware effects.
- [`docs/g3_firmware_effects_2.10.md`](docs/g3_firmware_effects_2.10.md): effect catalog.
- [`docs/disassembly.md`](docs/disassembly.md): how to disassemble the firmware (G3 and G5) with TI's tools.
- [`docs/work-diary.md`](docs/work-diary.md): the work diary of the G3 port (in Portuguese): every finding, hypothesis and decision, session by session. Historical record; the current state is in the READMEs.
