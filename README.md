![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg)

# GF180 mono audio codec (Tiny Tapeout, gf180mcuD analog)

A mono I2S audio codec for a Tiny Tapeout GF180 analog project: a
delta-sigma ADC and DAC with a hardened digital core (`codec_core`: I2S
slave, CIC + half-band decimator, 2nd-order DAC modulator, config) next to
on-chip analog (loop integrators, input buffer, output stage). It is meant
as a drop-in replacement for the external codec of the tt26d guitar pedal
(B7). Top module `tt_um_tmcdonagh_codec`; target 2x2 tiles, 3x2 fallback.

## Status

- **Plan 1 (digital + models, done):** golden models (`model/`), RTL
  (`src/`), cocotb tests (`test/`), GF180 area (`docs/area.md`), ADC
  area-vs-quality study (`docs/study.md`), FPGA build (`docs/fpga.md`) and
  the FPGA + breadboard fallback bench (`docs/bench-fallback.md`).
- **Plans 2/3 (analog loop, analog top, tapeout):** not started. The
  hand-off list is in `docs/flow-notes.md` ("Hand-off to Plans 2/3").
- The committed GDS and `info.yaml` are still the Task 1 mixed-signal spike
  (`src/project.v`, `src/spike_core.v`), not the codec.

## Pointers

- `AGENTS.md`: layout of the repo, build & test commands, conventions.
- `docs/flow-notes.md`: toolchain, harden/assemble/precheck/LVS flow, gotchas.
- `docs/info.md`: Tiny Tapeout datasheet page.
- Spec and design history live outside the repo, in the AI dev archive:
  `projects/ttgf-codec/specs/mono-codec/spec.md` (plus handoffs and
  decisions alongside it).
