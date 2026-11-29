# ttgf-codec

GF180 mono audio codec for Tiny Tapeout (gf180mcuD, TT GF **analog** project,
2x2 target, 3x2 fallback): a LibreLane-hardened digital macro (I2S slave,
decimator, DAC modulator, config) next to hand-drawn analog (delta-sigma loop
amplifiers, input buffer, output stage), all in one analog project built from
TinyTapeout/ttgf-analog-template. Drop-in replacement for the B7 pedal's
external codec and preamps (B7 = `/home/tom/dev/tt26d-guitar-pedal`).
Top module `tt_um_tmcdonagh_codec`; digital macro `codec_core` (Task 1 used a
throw-away `spike_core`).

## Archive

Documents live in `/home/tom/dev/ai-dev-archive/projects/ttgf-codec/`,
not in this repo.

- Specs: `specs/<feature-slug>/spec.md` (current: `specs/mono-codec/spec.md`)
  — read the relevant spec before changing design.
- Handoffs: `handoffs/` — **read the newest handoff at session start, before
  doing anything else.**
- Decisions: `decisions/` — check before revisiting a settled question.
- End every work session with `/handoff`.

## Build & test

Full commands, tool versions and gotchas: `docs/flow-notes.md`.

- One-time toolchain setup (venv-ll, TT repos, PDKs, docker images): `scripts/tooling/setup_tools.sh`

- Python venv (models, cocotb): `python3 -m venv .venv && .venv/bin/pip install -r model/requirements.txt`
- Harden the digital macro: `scripts/harden_macro.sh spike_core` (LibreLane 3.0.14, docker)
- Assemble the top layout (Magic): `python3 scripts/assemble_top.py` -> `gds/`, `lef/`
- Precheck (TT, local, no Nix): `scripts/precheck_local.sh`
- Top-level LVS (Magic + netgen): `scripts/lvs_top.sh`
- Clean: `rm -rf macro/*/runs tt_submission lvs mag`

## Conventions

- Layout deliverables live in-repo (the template's gds workflow reads
  `gds/<top>.gds`, `lef/<top>.lef` and `src/project.v`). Regenerate them with
  the scripts above; never hand-edit the GDS.
- `src/project.v` is the structural top (macro instance + wiring) used for
  LVS and the precheck power-pin / syntax checks; keep it in sync with
  `scripts/assemble_top.py`.
- Never run more than two heavy jobs (harden, nextpnr sweep) at once.
- Commits on the working branch only (prefix `task N:`); Thomas pushes.
