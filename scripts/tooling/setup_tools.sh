#!/usr/bin/env bash
# One-time toolchain setup on a clean Linux machine. Needs docker, git, and
# either python3.11 or uv (uv fetches Python 3.11 itself).
# Idempotent: re-running skips what already exists. Downloads ~10 GB.
# Layout created:
#   ~/tools/venv-ll                Python 3.11 venv: LibreLane 3.0.14, ciel, TT tool deps
#   ~/tools/ttgf/tt-support-tools  TT tools (precheck lives in precheck/)
#   ~/tools/ttgf/tt-gds-action     read-only reference for CI versions (@ttgf26c)
#   ~/.ciel                        gf180mcu PDKs (both hashes below)
#   docker images ghcr.io/librelane/librelane:3.0.14, tt-klayout:0.30.12
# Env: TOOLS (~/tools), TT_TOOLS_REF (main; pin a commit for exact repro, tested 21568ef)
set -euo pipefail
TOOLS="${TOOLS:-$HOME/tools}"
TT_TOOLS_REF="${TT_TOOLS_REF:-main}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARDEN_PDK=54435919abffb937387ec956209f9cf5fd2dfbee   # pinned by LibreLane 3.0.14 (pdk_hashes.yaml)
PRECHECK_PDK=e8daeda73ca8f5814dbc0b11d1d05802251a3750 # pinned by tt-gds-action precheck/action.yml (gf180mcuD)
for t in docker git; do command -v "$t" >/dev/null || { echo "setup_tools: '$t' not found on PATH" >&2; exit 2; }; done

mkdir -p "$TOOLS/ttgf"
# 1. venv
if [ ! -f "$TOOLS/venv-ll/bin/activate" ]; then
  if command -v python3.11 >/dev/null; then python3.11 -m venv "$TOOLS/venv-ll"
  elif command -v uv >/dev/null; then uv venv --seed --python 3.11 "$TOOLS/venv-ll"
  else echo "setup_tools: need python3.11 or uv to create $TOOLS/venv-ll" >&2; exit 2; fi
fi
# 2. TT repos
[ -d "$TOOLS/ttgf/tt-support-tools/.git" ] || git clone https://github.com/TinyTapeout/tt-support-tools.git "$TOOLS/ttgf/tt-support-tools"
git -C "$TOOLS/ttgf/tt-support-tools" checkout -q "$TT_TOOLS_REF"
[ -d "$TOOLS/ttgf/tt-gds-action/.git" ] || git clone https://github.com/TinyTapeout/tt-gds-action.git "$TOOLS/ttgf/tt-gds-action"
git -C "$TOOLS/ttgf/tt-gds-action" checkout -q ttgf26c
# 3. Python packages: LibreLane + ciel, tt_tool deps, then precheck deps.
# Two separate installs on purpose: tt-support-tools pins klayout==0.29.12,
# precheck needs klayout>=0.30.8 (python module; the binary comes from docker),
# so the precheck pins are installed last and win (tested venv: klayout 0.30.14,
# gdstk 0.9.52, yowasp-yosys 0.63.0.0.post1107, PyYAML 6.0.2, ciel 2.6.1).
PIP=("$TOOLS/venv-ll/bin/python" -m pip install -q)
"${PIP[@]}" librelane==3.0.14
"${PIP[@]}" -r "$TOOLS/ttgf/tt-support-tools/requirements.txt"
"${PIP[@]}" -r "$TOOLS/ttgf/tt-support-tools/precheck/requirements.txt"
# 4. PDKs
"$TOOLS/venv-ll/bin/ciel" fetch --pdk-family gf180mcu "$HARDEN_PDK"
"$TOOLS/venv-ll/bin/ciel" fetch --pdk-family gf180mcu "$PRECHECK_PDK"
# 5. docker images
docker pull ghcr.io/librelane/librelane:3.0.14
docker image inspect tt-klayout:0.30.12 >/dev/null 2>&1 || \
  docker build -t tt-klayout:0.30.12 -f "$HERE/klayout.Dockerfile" "$HERE"
docker run --rm tt-klayout:0.30.12 klayout -b -v
echo "setup_tools: done"
