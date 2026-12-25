# G3 pedal simulator

**English** · [Português](README.pt-BR.md)

Try an effect's C code on the PC before it goes into an image. The simulator runs **the same `.c` file** the TI compiler builds for the pedal, the way the G3's firmware (2.10) calls it: the audio routine `<name>_p24()` with no arguments, 8 samples per call at 44.1 kHz, float audio in place (L then R), knobs, on/off gains (with the firmware's 16 ms ramp), slot state (0xCC bytes zeroed) and work memory (441,000 B).

- `sim_mem.h`: the G3's memory as the effect sees it. The effect's `FW_*` macros point at these arrays instead of the pedal's addresses; the effect's code is not changed.
- `sim_host.c`: calls the p24 routine over an audio file, applies timed knob changes and on/off, and reports the peak, samples above full scale and NaN/inf.
- `pedal_sim.py`: builds both with the effect (cached), converts the WAV, runs it, writes the output WAV and, optionally, draws the effect's screen.
- `exemplos/drive.c`: a simple overdrive in the same contract, to start a new pedal from. It also builds with the TI compiler without the run-time library (`-mv6740 -o3`).

## Requirements

- PedalForge's Python (numpy, scipy, soundfile, Pillow).
- **Zig** (the PC's C compiler, portable): <https://ziglang.org/download>. `pedal_sim.py` looks for `ZIG=path\zig.exe`, then `zig` on the PATH, then `%LOCALAPPDATA%\Programs\zig\zig.exe`. The simulator is built 32-bit so the firmware's tables (knobs every 44 B, pointers every 4 B) keep their layout.
- For `--tela`: the Zoom G3 2.10 updater (`--updater`, `G3_UPDATER` or the one in PedalForge's settings).

## Usage

```
python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --out drive.wav --knob 0=60 --knob 1=50 --knob 2=100
python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --in guitar.wav --out drive.wav --event 2.0:off --event 3.0:on --event 4.0:knob:0:100
python g3/sim/pedal_sim.py g3/cabir/cabir_f14.c --in guitar.wav --out cab.wav --ir V30.wav --ir Twin.wav --knob 0=1 --knob 3=100 --knob 2=10
python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --tela drive.png --title Drive --labels GAIN,TONE,LEVEL
```

- Without `--in` the input is a plucked-string test signal (Karplus-Strong). Full-scale WAV = ±1.0 in the effect's buffers (as NAM captures expect); `--gain-db` changes it.
- `--knob k=value`: the raw value, as the pedal stores it (CabIR: 0 IR, 1 HPF, 2 LPF, 3 Level). `--event t:on|off` and `t:knob:k:value` (t in seconds); `--off` starts bypassed.
- `--ir` (up to 10, `--taps`): CabIR's bank, converted as the app converts it (`core.process`).
- `--tela`: the effect's art as the pedal shows it (`make_art.custom_art`, from the Z-Organ art): the title on the white panel, up to 3 knob names on the black strip.

It prints a JSON line: samples, calls, peak, `clipped` (samples above 1.0, which the pedal clips), `not_finite` (calls that gave NaN/inf) and `pc_realtime_x`.

## What it does not show

- **The DSP's cost.** The PC's time is only for comparing versions of the same effect. The G3's DSP budget is measured on the pedal (`nam/nam_g3.c`, `NAM_PROBE`).
- The other parts of an effect on the pedal: the entry, descriptors, knob pages, the art in the image and the flash room. Those stay the effect builder's job (like `cabir/build_cabir.py`).
- Zoom's own code: running Zoom's effects would need a C674x emulator.

## Checked

`tests/test_pedal_sim.py`: CabIR's `cabir_f14.c` in the simulator equals a numpy convolution with the same IR (to float rounding); bypassed, the output is exactly the input; the on/off ramp; the screen fonts.
