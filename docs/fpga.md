# FPGA build (TT FPGA breakout, iCE40 UP5K)

Build: `fpga/build.sh` (yosys `synth_ice40 -DSYNTH`, `nextpnr-ice40 --freq 12.5 --package sg48 --up5k`
with `~/tools/tt/fpga/tt_fpga_fabricfoxv2.pcf`, `icepack`). Seed defaults to 10 (`SEED=n` to override).
Output `build/tt_um_tmcdonagh_codec.bin` (untracked; `build/` is gitignored).
`src/project.v` (Task-1 structural analog spike top) defines the same top module name as the stub and is excluded from the build.

## Result (2026-11-29, seed 10; rebuilt after the final-review dac_dsm run-from-reset change)

| Item | Value |
|---|---|
| nextpnr Max frequency (clk) | 33.05 MHz post-route (PASS at 12.50 MHz); 36.95 MHz at placement |
| LUTs (ICESTORM_LC) | 1384 / 5280 (26%) |
| BRAM (ICESTORM_RAM) | 0 / 30 |
| DSP (ICESTORM_DSP) | 0 / 8 (multiplier is fabric) |
| sha256 of bin | `d7d45b3fef9aaea91b7dfb00eae329c28f2ea41a77b405c3e049e073b9328056` |

At 12.5 MHz clk: fs ~ 24.4 kHz, mod_clk 3.125 MHz. All timing derives from clk, nothing rescaled.
The bin is not committed; rebuild and compare the sha256 (yosys/nextpnr are deterministic for a fixed seed).

## Pins (stub top; spec "Proposed pin map")

Package pins come from the TT FPGA top + pcf (ui_in[0..7] = 13,19,18,21,23,25,26,27;
uio[0..7] = 2,4,3,6,9,10,11,12; uo_out[0..7] = 38,42,43,44,45,46,47,48).

| Signal | Dir | Meaning |
|---|---|---|
| ui[0] | in | BCLK |
| ui[1] | in | LRCLK |
| ui[2] | in | DAC data (I2S sd in) |
| ui[3] | in | external loop bit (adc_bit_int = adc_bit_ext) |
| ui[4] | in | cfg ADC loop: 0 on-chip, 1 external |
| ui[5..7] | in | unused in the digital stub (analog switch cfg in the real top) |
| uo[0] | out | ADC data |
| uo[1] | out | ADC feedback bit |
| uo[2] | out | DAC 1-bit stream |
| uo[3] | out | raw modulator bits |
| uo[4] | out | clip LED |
| uo[5] | out | mod_clk (clk/4, debug tap) |
| uo[6..7], uio[*] | out | driven 0 (uio_oe = 0, all inputs) |

## Clock

The codec's clk must come from B7's MCLK (bench, Task 10) at 12.5 MHz, so the I2S BCLK/LRCLK and the
modulator share one clock domain as the ASIC will. Open question from the spec: whether the RP2350 on the
demoboard can leave clk high-Z (so an external source can drive it) is unresolved; the sister project instead
used the RP2350 clock (`clock_frequency = 12500000` in `/config.ini`). Check on the bench.

## Board version check (Step 2)

Checked store.tinytapeout.com 2026-11-28 by fetching the page: it lists a single "FPGA Development Kit"
(EUR 90) with no version string, so the fabricfoxv2 pcf match is NOT confirmed from the store. The sister
project's kit (arrived 2026-11-22, RP2350B demoboard, GPIOMapTTDBv3) built and ran with `tt_fpga_fabricfoxv2.pcf`;
if Thomas buys another or a newer revision, check the board silkscreen/product page for the FabricFox version
before relying on this pcf.
