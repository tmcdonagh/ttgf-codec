# Flow notes: mixed-signal build on TT gf180mcuD (analog template)

Date: 2026-11-28 (Task 1, mixed-signal go/no-go). Machine: WSL2 Linux, docker.

**Result: GO.** A LibreLane-hardened digital macro placed inside the TT GF
analog 2x2 DEF, wired to `ua[0]` with hand-drawn metal (Magic), passes the
full TT precheck locally (all 12 gf180mcuD checks), and top-level LVS is
clean (Magic extraction + netgen). Negative controls confirm both checks can
fail (see "Negative controls").

Not yet proven: the GitHub Actions run (nothing pushed). The local precheck
mirrors the `precheck` job of `TinyTapeout/tt-gds-action@ttgf26c` except
that KLayout/Magic come from docker instead of Nix.

## Tool inventory

| piece | version / location |
|---|---|
| Template | TinyTapeout/ttgf-analog-template (repo base 4c31725); workflows use `TinyTapeout/tt-gds-action/*@ttgf26c` (df73a1e) |
| tt-support-tools | `~/tools/ttgf/tt-support-tools`, main @ 21568ef (separate clone from the sky130 one in `~/tools/tt`, which stays at 7d2d2ef) |
| tt-gds-action | `~/tools/ttgf/tt-gds-action` @ ttgf26c (df73a1e), read for versions only |
| LibreLane | 3.0.14 (venv `~/tools/venv-ll`, Python 3.11.18); tt-gds-action pins 3.0.14 for gf180mcuD |
| LibreLane image | `ghcr.io/librelane/librelane:3.0.14` sha256:f91b21d75f79871f9ccf37451020b5d2f7b3236881a997ff709c561e8280a30f (Magic 8.3.623, Netgen 1.5.316, Yosys 0.62, OpenROAD dcf36133, KLayout 0.30.7) |
| KLayout for precheck | 0.30.12, TinyTapeout's Ubuntu 24.04 deb (the one tt-gds-action installs), in local image `tt-klayout:0.30.12` built from `scripts/tooling/klayout.Dockerfile` |
| precheck wrappers | `scripts/tooling/bin-precheck/{magic,klayout}` (docker, `$HOME` and `/tmp` mounted 1:1) |
| ciel | 2.6.1 (in venv-ll) |
| Docker | 29.1.3 |
| Project venv | `.venv` (system Python 3.14.4): numpy 2.5.5, scipy 1.18.1, pytest 8.4.2, cocotb 2.1.0 |

### PDK versions (ciel store `~/.ciel/ciel/gf180mcu/versions/`)

- `54435919abffb937387ec956209f9cf5fd2dfbee`: the gf180mcu version LibreLane
  3.0.14 pins (`librelane/pdk_hashes.yaml`). Used for the macro harden, i.e.
  the same PDK TT's own digital harden would use.
- `e8daeda73ca8f5814dbc0b11d1d05802251a3750`: pinned by
  `tt-gds-action/precheck/action.yml` for gf180mcuD. Used for top-level
  assembly (Magic), LVS and precheck.

Fetch: `source ~/tools/venv-ll/bin/activate && ciel fetch --pdk-family gf180mcu <hash>`.

## Setup from scratch

Everything outside the repo is created by `scripts/tooling/setup_tools.sh`
(idempotent, ~10 GB of downloads). Needs docker (user in the `docker` group),
git, and `python3.11` or `uv`. It does, in order:

```
# 1. LibreLane venv (Python 3.11; LibreLane 3.0.14 supports 3.10-3.12)
python3.11 -m venv ~/tools/venv-ll        # or: uv venv --seed --python 3.11 ~/tools/venv-ll
# 2. TT repos
git clone https://github.com/TinyTapeout/tt-support-tools.git ~/tools/ttgf/tt-support-tools
git -C ~/tools/ttgf/tt-support-tools checkout main          # tested at 21568ef (TT_TOOLS_REF=21568ef to pin)
git clone https://github.com/TinyTapeout/tt-gds-action.git ~/tools/ttgf/tt-gds-action
git -C ~/tools/ttgf/tt-gds-action checkout ttgf26c          # df73a1e; reference only
# 3. Python packages, three separate installs (tt-support-tools pins klayout==0.29.12,
#    precheck needs klayout>=0.30.8, so the precheck pins go last and win)
~/tools/venv-ll/bin/python -m pip install librelane==3.0.14          # brings ciel 2.6.1
~/tools/venv-ll/bin/python -m pip install -r ~/tools/ttgf/tt-support-tools/requirements.txt
~/tools/venv-ll/bin/python -m pip install -r ~/tools/ttgf/tt-support-tools/precheck/requirements.txt
#    tested result: klayout 0.30.14 (python module), gdstk 0.9.52,
#    yowasp-yosys 0.63.0.0.post1107, PyYAML 6.0.2, chevron 0.14.0
# 4. PDKs (both hashes)
~/tools/venv-ll/bin/ciel fetch --pdk-family gf180mcu 54435919abffb937387ec956209f9cf5fd2dfbee   # harden
~/tools/venv-ll/bin/ciel fetch --pdk-family gf180mcu e8daeda73ca8f5814dbc0b11d1d05802251a3750   # assembly/LVS/precheck
# 5. docker images
docker pull ghcr.io/librelane/librelane:3.0.14
docker build -t tt-klayout:0.30.12 -f scripts/tooling/klayout.Dockerfile scripts/tooling
```

In-repo tooling (`scripts/tooling/`):

- `setup_tools.sh`: the steps above.
- `klayout.Dockerfile`: Ubuntu 24.04 + TinyTapeout's `klayout_0.30.12-1_ubuntu24.04_amd64.deb`.
- `bin-precheck/magic`, `bin-precheck/klayout`: docker wrappers (`$HOME`
  and `/tmp` mounted 1:1, so PDK_ROOT and the repo must be under `$HOME`).
  `precheck_local.sh` puts them first on PATH; `assemble_top.py` uses the magic one.
- `preflight.sh`: sourced by the scripts; missing venv / PDK / tt-support-tools /
  docker image / input file -> `preflight: ... not found` + a fix hint, exit 2.
  Overrides: `VENV`, `TOOLS`, `TTGF`, `HARDEN_PDK`, `PRECHECK_PDK`, `MAGIC`.

The project venv (`.venv`, models + cocotb) is separate: `python3 -m venv
.venv && .venv/bin/pip install -r model/requirements.txt`.

## Commands (from the repo root)

```
python3 -m venv .venv && .venv/bin/pip install -r model/requirements.txt
.venv/bin/python -c "import numpy, scipy, cocotb"        # exits 0

scripts/harden_macro.sh spike_core     # LibreLane, ~45 s -> macro/spike_core/out/
python3 scripts/assemble_top.py        # Magic, ~1 s     -> gds/, lef/ (and mag/, ignored)
scripts/precheck_local.sh              # TT precheck, ~15 s -> tt_submission/precheck_results.md
scripts/lvs_top.sh                     # Magic extract + netgen, ~2 s -> lvs/lvs.rpt
```

### 1. Harden the macro (`scripts/harden_macro.sh`)

Runs, in `macro/spike_core/`:

```
python -m librelane --docker-no-tty --dockerized \
  --pdk-root ~/.ciel/ciel/gf180mcu/versions/54435919abffb937387ec956209f9cf5fd2dfbee \
  --manual-pdk --pdk gf180mcuD --run-tag harden --overwrite config.json
```

and copies `runs/harden/final/{gds,lef,pnl,spice}/spike_core.*` and
`metrics.json` to `macro/spike_core/out/` (committed: the top-level assembly
needs them, and they are small).

`macro/spike_core/config.json` essentials:

- the TT gf180mcuD 3.3 V settings copied from `tt-support-tools/tech.py`
  (`GF180MCUDTech.librelane_config`): 7-track `gf180mcu_fd_sc_mcu7t5v0`,
  `VDD_PIN_VOLTAGE` 3.3, the 3v30 / 3v00 / 3v60 libs and STA corners;
- `VDD_NETS ["VDPWR"]`, `GND_NETS ["VGND"]`: the macro's power pins carry the
  project rail names, so the top level just overlaps them;
- `PDN_MULTILAYER false`: Metal4 vertical straps only (no Metal5; Metal5 is a
  forbidden layer in TT gf180 projects), `PDN_VWIDTH 2`, `PDN_VSPACING 2`,
  `PDN_VOFFSET 5`, `PDN_VPITCH 20` -> VDPWR straps at x = 10.72/30.72/50.72,
  VGND at 14.72/34.72/54.72 (macro coordinates);
- `RT_MAX_LAYER Metal3` (Metal4 above the macro stays free for top-level use);
- `IO_PIN_ORDER_CFG` (`pin_order.cfg`): clk, rst_n on the north edge, q on the
  south edge (Metal2 pins);
- `DIODE_ON_PORTS "in"` (antenna safety for the long top-level input wires);
- `DIE_AREA [0 0 67.2 62.72]`, `CLOCK_PERIOD 40`.

Result (spike_core): 32 stdcells, 259 um^2 stdcell area, util 15 %, setup WS
+27.2 ns, hold WS +0.50 ns, 0 route DRC, 0 Magic DRC, 0 LVS errors, 0
antenna violations. (LibreLane skips its KLayout DRC step on gf180mcuD:
`KLAYOUT_DRC_RUNSET is unset`; the precheck runs the full KLayout deck.)

### 2. Assemble the top (`scripts/assemble_top.py`)

Generates `mag/assemble_top.tcl` and runs Magic (docker wrapper, precheck
PDK). The Tcl does what TT's `magic_init_project.tcl` does, plus the macro:

```
gds readonly true ; gds rescale false
gds read macro/spike_core/out/spike_core.gds     # LibreLane cells kept byte-for-byte
def read def/tt_analog_2x2.def                   # copy of tt-support-tools tech/gf180mcuD/def/analog (ad17dca)
cellname rename tt_um_template tt_um_tmcdonagh_codec
box 294.56um 101.92um ... ; getcell spike_core child 0 0
paint metal2/via2/via3/metal4 ...                # routes, see below
label VDPWR|VGND ... ; port make ; port use power|ground ; port class bidirectional
gds write gds/tt_um_tmcdonagh_codec.gds
lef write lef/tt_um_tmcdonagh_codec.lef -hide -pinonly
```

All coordinates come from the macro LEF and the template DEF, with asserts.

- Macro at (294.56, 101.92) um, so its q pin (x 327.04-327.60) is above the
  `ua[0]` pad (Metal4, x 325.82-328.82, y 0-1).
- q -> ua[0]: Metal2 down 6 um out of the macro, 2x2 um via2+via3 stack,
  3 um wide Metal4 down onto the pad.
- clk, rst_n -> TT pins (Metal4, top edge): Metal2 up out of the macro, via2,
  a Metal3 horizontal jog (7 um / 13 um above the macro, so the two jogs never
  cross), via3, Metal4 up to the 0.6 um pin. (The brief asked only for q; the
  inputs are wired so the macro has no floating gates.)
- Power: the macro's right-most VDPWR (x 345.28-347.28) and VGND
  (x 349.28-351.28) Metal4 straps extended to full-height stripes
  y 5-320.36, labelled as ports. Same layer and net as the macro straps, so
  they merge. The other straps connect through the macro's Metal1 rails.
- `ua[1]`..`ua[4]`: 3 um Metal4 stubs on the pads (see gotcha 4).

### 3. Precheck (`scripts/precheck_local.sh`)

Builds `tt_submission/` like the custom_gds action (gds, lef, `src/project.v`
as `<top>.v`, `pdk.json`), then:

```
cd ~/tools/ttgf/tt-support-tools/precheck
PDK_ROOT=~/.ciel/ciel/gf180mcu/versions/e8daeda73ca8f5814dbc0b11d1d05802251a3750 PDK=gf180mcuD \
  PATH=<repo>/scripts/tooling/bin-precheck:$PATH \
  python precheck.py --gds <repo>/tt_submission/tt_um_tmcdonagh_codec.gds --tech gf180mcuD
```

(`venv-ll` provides gdstk / klayout python / yowasp-yosys / pyyaml.)
Result, 2026-11-28:

| Check | Result |
|---|---|
| KLayout pin label overlapping drawing | pass |
| KLayout zero area | pass |
| KLayout Checks | pass |
| Pin check | pass |
| Boundary check | pass |
| Power pin check | pass |
| Layer check | pass |
| Cell name check | pass |
| KLayout GF180MCU DRC (full deck minus density/antenna, 163 decks) | pass |
| Antenna check | pass |
| Analog pin check | pass |
| Verilog syntax check | pass |

`INFO: Precheck passed for .../tt_um_tmcdonagh_codec.gds!`

### 4. Top-level LVS (`scripts/lvs_top.sh`)

TT precheck does **no LVS** on gf180mcuD, so this is our own check. Magic
(LibreLane image) reads `gds/<top>.gds` (not read-only), extracts
hierarchically at transistor level (`extract all; ext2spice lvs`), and netgen
compares with `stdcell spice + macro/spike_core/out/spike_core.pnl.v +
src/project.v`, using the PDK's `gf180mcuD_setup.tcl`. Result: `Final
result: Circuits match uniquely.`; the extracted top has
`Xspike_core_0 VDPWR clk ua[0] rst_n VGND spike_core`.

### Negative controls (run once, scratch copies)

- A 0.1 um wide Metal2 rectangle added to the top cell: precheck
  `KLayout GF180MCU DRC ... failed with 1 DRC violations`, exit 1.
- The 9 Via3 cuts of the q -> ua[0] stack deleted: `lvs_top.sh` reports
  `Top level cell failed pin matching`, `LVS FAIL`, exit 1.

## First push / CI checklist

When Thomas pushes plan-1 (or main), the template's workflows run
`gds` (custom_gds: copies `gds/`, `lef/`, `src/project.v`, renders a PNG),
`precheck` and `viewer`, plus `docs`. The CI checks out tt-support-tools
**`main` at run time** (not 21568ef) and uses Nix KLayout, so check:

1. `gds` job green and the `tt_submission` artifact contains
   `tt_um_tmcdonagh_codec.{gds,oas,lef,v}`; the PNG render step only warns on failure.
2. `precheck` job: the same 12 rows as the local table above, all passing. Compare
   the "Run precheck" log against `tt_submission/precheck_results.md` locally.
3. If CI fails and local passes: `git -C ~/tools/ttgf/tt-support-tools log 21568ef..origin/main -- precheck tech/gf180mcuD`
   for new checks / DEF changes, and the PDK hash in `tt-gds-action/precheck/action.yml`
   at `ttgf26c` (still e8daeda?). Update the local clone, re-run
   `scripts/precheck_local.sh`, then fix and record the delta here.
4. `docs` job: `tt_tool.py --check-docs` passes locally; the PDF step is untested here.
5. Never submit a GDS without a clean local harden + precheck of that exact tree.

## Gotchas

1. LibreLane CLI: `--docker-no-tty` must come **before** `--dockerized`
   (everything after `--dockerized` goes into the container); otherwise
   "the input device is not a TTY".
2. Small macros: the default core margins are large on gf180. With a
   40.32 x 39.2 die the core was only 26.9 x 7.8 um and detailed placement
   failed (`DPL-0036`). 67.2 x 62.72 works. Size codec_core from the area
   study, not from the cell area alone.
3. The gf180 precheck DRC deck needs KLayout >= 0.30.8; the LibreLane 3.0.14
   image has 0.30.7. Hence the separate `tt-klayout:0.30.12` image for the
   precheck `klayout` wrapper (CI uses Nix for this).
4. `analog_pins: 5` means precheck requires `ua[0]`..`ua[4]` each to touch
   metal (Metal4 in a 0.1-0.5 um ring around the pad, or Via3 on it) **and**
   to have a non-empty `pinout` description. Unused-yet pins therefore get
   dangling Metal4 stubs in the spike. Fewer pins than declared = precheck
   fail; metal on a pin above `analog_pins` = fail too.
5. Power ports: Metal4, width >= 0.8 um, each port rectangle within 10 um of
   the bottom and top edges (we use y 5-320.36). Metal5 is forbidden.
6. The GF analog DEF names the power special net `VPWR`; TT accepts `VPWR`
   as an alias of `VDPWR`. We use `VDPWR` everywhere.
7. `gds readonly true` makes Magic copy the macro's cells straight from its
   GDS (log: "Copying output for cell ... from spike_core.gds"). The saved
   `mag/*.mag` then refers to a cell that exists only in memory, so the .mag is
   not usable on its own; the scripts rebuild everything from the GDS (mag/
   is git-ignored).
8. The `Power pin check` and `Verilog syntax check` read `src/project.v`
   (the workflow's `verilog_path`): it must mention `VGND` and `VDPWR`, and
   it only has to parse (yosys `read_verilog`, no elaboration).
9. The precheck reports directory is shared inside the tt-support-tools
   clone; `precheck_local.sh` deletes the old results first and copies
   `results.md` to `tt_submission/precheck_results.md`.
10. The template's `.gitignore` does not ignore `gds/` or `lef/`, and the gds
    workflow reads `gds/<top>.gds` / `lef/<top>.lef`: layout lives in-repo.
11. Re-running `assemble_top.py` rewrites `gds/<top>.gds` with new GDS
    timestamps (different md5, identical geometry per KLayout `LayoutDiff`).
    Don't commit a rebuild that changes nothing; `git checkout gds/` instead.
12. `tt_tool.py --check-docs` fails on the template's placeholder
    `docs/info.md`; it now has real (short) sections and passes.

## Open items for later tasks

- TT digital outputs (`uo_out`, `uio_out`, `uio_oe`) are undriven in the
  spike (`TODO(Plan 3)` in `src/project.v`). The real design must drive them
  (from codec_core, or tie cells).
- The GitHub `gds`/`precheck` workflows have not run yet (needs a push by
  Thomas); see the checklist above.
- Analog layout will be drawn into this same top cell; `assemble_top.py` is
  the place where macro placement, routes and analog sub-cells get stitched.

## Hand-off to Plans 2/3

Things Plan 1 leaves for the analog (Plan 2) and top-level (Plan 3) work.

Analog-facing timing contract of `codec_core` (also in the
`src/codec_core.v` header; clk = MCLK, rising edges):

- `adc_bit_int` / `adc_bit_ext` are sampled on the clk edge where `mod_clk`
  falls (clk/4 divider 3 -> 0); `adc_fb` / `adc_raw` change on that same
  edge.
- `dac_bit` changes on the edge where `mod_clk` rises (divider 1 -> 2).
  Reclocking it with `mod_clk` rising races; reclock on `mod_clk` falling
  or with clk.
- `mod_clk` is held low in reset. Polarity: 1 = +full-scale feedback.
- The comparator inputs are deliberately unsynchronized: a 2-FF
  synchronizer adds 0.5 T of excess loop delay, breaks the bench loop
  (d = 0.36, docs/bench-fallback.md) and the SC phase plan.
- `uo[5]` = `mod_clk` is needed for FPGA decimation of `uo[3]` (FR-8); the
  real top must keep a `mod_clk` tap.
- The decimator rings (24 x 16 non-reset flops) rotate every clk even at
  idle: a continuous MCLK-rate substrate/supply aggressor next to the loop.
- The DAC modulator runs from reset (idle 50 % stream until the first I2S
  word), so `dac_bit` never sits at -FS.

Open rulings and decisions:

- R5: the spike top leaves `uo_out` / `uio_out` / `uio_oe` undriven; the
  real top must drive all of them (codec_core or tie cells).
- R21: `src/project.v` (the Task 1 spike top) and the digital stub
  `src/tt_um_tmcdonagh_codec.v` share the module name; Plan 3 renames or
  replaces the spike top.
- R22(b): trial-harden `codec_core` (CTS, buffers, real utilization) before
  committing to 2x2; the as-built 104.1k um^2 of cells leaves ~16 % digital
  margin at m = 4 and ~8 % at m = 8 before CTS/buffers (+5-15 %), and the
  m = 4 settling margin is thin (docs/area.md, docs/study.md).
- R23: NRZ vs QRZ feedback code for the bench loop (edge-asymmetry ISI,
  docs/bench-fallback.md) is a decision for Thomas.
- Sub-clk STA on the I2S pads: BCLK/LRCLK/DIN are oversampled by clk; the
  real top needs input/output delay constraints for the pads (SDOUT is
  launched on the detected BCLK rising edge (~3 clk after the pad edge,
  R15) for B7's next rising-edge sample; BCLK/LRCLK/DIN pass 2-FF
  synchronizers).
- `info.yaml` is still the spike's: `clock_hz: 0`, empty pinout,
  `source_files` = the spike (`project.v`, `spike_core.v`). Plan 3 fills
  these in.
