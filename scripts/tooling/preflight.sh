# Sourced by scripts/*.sh: fail early, with a fix hint, when a required tool is missing.
# Setup for all of it: scripts/tooling/setup_tools.sh (see docs/flow-notes.md).
_pf_fail() { echo "preflight: $1" >&2; echo "preflight: fix: $2" >&2; exit 2; }
need_venv() {  # need_venv <dir>
  [ -f "$1/bin/activate" ] || _pf_fail "venv '$1' not found (no bin/activate)" \
    "run scripts/tooling/setup_tools.sh, or point VENV at an existing LibreLane 3.0.14 venv"
}
need_dir() {   # need_dir <dir> <what>
  [ -d "$1" ] || _pf_fail "$2 not found at '$1'" "run scripts/tooling/setup_tools.sh"
}
need_file() {  # need_file <file> <what> <hint>
  [ -f "$1" ] || _pf_fail "$2 not found at '$1'" "$3"
}
need_docker() {  # need_docker [image...]
  command -v docker >/dev/null || _pf_fail "docker not on PATH" "install docker"
  docker info >/dev/null 2>&1 || _pf_fail "docker daemon not reachable" "start docker / check group membership"
  local img
  for img in "$@"; do
    docker image inspect "$img" >/dev/null 2>&1 || _pf_fail "docker image '$img' missing" "run scripts/tooling/setup_tools.sh"
  done
}
