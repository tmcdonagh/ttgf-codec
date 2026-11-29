# Digital area on GF180 cells (Task 4 early estimate; Task 8 as-built at the end)

Tool: `scripts/area_gf.sh <top> <files...>` (yosys `synth -flatten`, `dfflibmap`, `abc`, `stat -liberty`; generic, no timing-driven sizing, no buffers/CTS/fill).

Liberty (tt, 25 C, 3.3 V, 7-track 5 V-family cell library, the same SCL as the Task 1 macro harden):
`~/.ciel/ciel/gf180mcu/versions/54435919abffb937387ec956209f9cf5fd2dfbee/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30.lib`

## GF-vs-SKY scale (B7 sanity check)

B7 `tt_um_tmcdonagh_guitar_pedal` (src/*.v): **127,003 um^2** on GF180 vs 40,227 um^2 on sky130 generic = **3.16x**.
(Apply ~3.2x to any sky130-derived number.)

## Block estimate (throwaway `scripts/area_estimate.v`)

| Block | um^2 |
|---|---|
| CIC3 R=32 (3 integrators + 3 combs + comb delays, 17-bit) | 24,692 |
| DAC delta-sigma (23-bit interpolator, V1=26, V2=28 bits, 3/4 shift-subtract) | 20,958 |
| Serial multiplier (B7 `mult.v` 17x12, as-is) | 7,701 |
| HB1 (11x16 delay line, 32-bit acc, tap mux/ROM) + HB2 (19x16) + step FSM, by difference | ~83,100 |
| **Total (est_top)** | **136,454** |

Assumptions: HB stages use a symmetric pre-add feeding one shared multiplier; coefficient "ROM" is a stand-in XOR of the counter (real ROM is probably a bit larger); no output registers/IO sync, no I2S/SPI/config logic, no dither (none in model); B7's multiplier is 17x12, whereas Q15 coefficients and 16-bit samples would want ~17x16 (a few % more); no hold/clock-tree/buffer overhead from place-and-route. See the uncertainty section below: treat as +-20%, central about 140-145k.

## Budget arithmetic

DEF DIEAREA (tt-support-tools @ 7d2d2ef `tech/gf180mcuD/def/analog/`, 2000 DBU/um; the non-`_pgvaa` variants):
- 2x2: `tt_analog_2x2.def` DIEAREA (0 0) (1422400 650720) = 711.20 x 325.36 um = 231,396.03 um^2 = 0.231 mm^2
- 3x2: `tt_analog_3x2.def` DIEAREA (0 0) (2151520 650720) = 1075.76 x 325.36 um = 350,009.27 um^2 = 0.350 mm^2
(Earlier revisions of this file said 231,402 / 350,017 um^2, an arithmetic slip; the percentages below are unchanged at this precision.)

| | 2x2 | 3x2 |
|---|---|---|
| Digital cell area 136,454 um^2 | 59.0% | 39.0% |
| Macro footprint at 60% utilization (227,423 um^2) | 98.3% | 65.0% |
| Left for analog + routing, at 60% util | ~4,000 um^2 | ~122,600 um^2 |

## Uncertainty and conclusion

The estimate has biases in both directions.
- Over-built (about 8-15k um^2): modulo-indexed 11:1 / 19:1 tap muxes (`dl[k % NT]`), a separate 32-bit accumulator per HB although the multiplier is shared, and about 591 enable mux2s on the dffrnq delay-line flops.
- Under-built (about +15-35k um^2): no I2S/config/synchronizers/output registers, an XOR stand-in for the coefficient ROM, the 17x12 multiplier instead of 17x16, and no CTS/buffering.

Net: treat 136k as +-20%, central about 140-145k. The design has 860 dffrnq_1 flops (about 74.6 um^2 each, about 64.2k um^2, 47% of the total), so storage dominates.

At 60% utilization the digital macro is about 0.23-0.24 mm^2 (98-103% of the 2x2 die before analog). 2x2 is marginal and 3x2 is comfortable (65-70%).

Cheap area levers for the real RTL:
- Non-reset flops for data delay lines (plain dff instead of dffrnq).
- Circulating or fixed-pointer HB storage instead of muxed taps.
- One shared accumulator across HB1 and HB2.

## As built (Task 8: `codec_core`, real RTL)

`scripts/area_gf.sh codec_core src/codec_core.v src/i2s_slave.v src/decim.v src/dac_dsm.v src/mult.v` (same generic flow, flattened):

| Block | um^2 |
|---|---|
| `decim` (CIC3 + HB1/HB2 + rings, includes its `codec_mult` 6,847) | 71,335 |
| `dac_dsm` | 26,742 |
| `i2s_slave` | 6,032 |
| `codec_core` glue (clk/4 divider, cfg sync, modulator bit, 11-bit clip counter) | ~1,293 |
| **`codec_core` total** | **105,403** |

That is **22.8 % below the 136,454 um^2 estimate** (the Task 7 levers worked: non-reset ring flops, one shared multiplier, polyphase storage; 519 dffq + 294 dffrnq + 8 dffsnq).
Budget arithmetic with the 2x2 die of 231,396 um^2: cells alone are 45.6 % of the 2x2 (30.1 % of the 3x2); at 60 % utilization the macro is 175.7k um^2 = 75.9 % of the 2x2, leaving about 55.7k um^2 for analog and routing. The 2x2 needs at most ~121.2k um^2 of cells (500 fF, m = 4 analog), so there is ~15.8k um^2 (13 %) of margin. At +20 % (126.5k) it still fits at 60 % utilization only if the analog is below ~20k um^2; plan on the 2x2 with 3x2 as the fallback. Place-and-route buffers/CTS are still not included.
