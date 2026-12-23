#!/usr/bin/env bash
# Phase 0: install every candidate at its pinned version, one at a time, each in
# D:\cgb-data\tools\<name>\<version>. Re-running skips what is already there.
# Usage: bash scripts/install-tools.sh [name ...]
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/env.sh"

py_tool() {  # py_tool <name> <version> <python> <requirement>
  local d=$CGB_TOOLS/$1/$2
  [ -e "$d/.installed" ] && return 0
  uv venv -q --managed-python --python "$3" "$d" &&
    uv pip install -q --python "$d/Scripts/python.exe" "$4" &&
    uv pip freeze --python "$d/Scripts/python.exe" > "$d/freeze.txt" && touch "$d/.installed"
}
py_extra() {  # py_extra <name> <version> <requirement>: add to an existing tool venv
  local d=$CGB_TOOLS/$1/$2
  uv pip install -q --python "$d/Scripts/python.exe" "$3" && uv pip freeze --python "$d/Scripts/python.exe" > "$d/freeze.txt"
}
npm_tool() {  # npm_tool <name> <version> <package>
  local d=$CGB_TOOLS/$1/$2
  [ -e "$d/.installed" ] && return 0
  (tool_home "$1"; npm install --silent --no-audit --no-fund --prefix "$d" "$3@$2") && touch "$d/.installed"
}
cbm() {
  local v=0.13.0 d=$CGB_TOOLS/codebase-memory-mcp/0.13.0 z=codebase-memory-mcp-windows-amd64.zip
  [ -e "$d/.installed" ] && return 0
  local base=https://github.com/DeusData/codebase-memory-mcp/releases/download/v$v
  mkdir -p "$d" "$CGB/downloads/cbm-$v" && cd "$CGB/downloads/cbm-$v" &&
    curl -fsSLO "$base/$z" && curl -fsSLO "$base/checksums.txt" &&
    grep " $z\$" checksums.txt | sha256sum -c - && unzip -oq "$z" -d "$d" && touch "$d/.installed"
}

install_one() {
  case $1 in
    codegraph)            npm_tool codegraph 1.6.7 @colbymchenry/codegraph ;;
    codebase-memory-mcp)  cbm ;;
    gitnexus)             npm_tool gitnexus 1.6.12 gitnexus ;;
    code-review-graph)    py_tool code-review-graph 2.4.0.1 3.13 code-review-graph==2.4.0.1 ;;
    serena)               py_tool serena 2.1.0 3.13 serena-agent==2.1.0 ;;
    graphify)             py_tool graphify 0.9.131 3.13 "graphifyy[mcp]==0.9.131" ;;
    codegraphcontext)     py_tool codegraphcontext 0.6.15 3.13 codegraphcontext==0.6.15 ;;
    jcodemunch)           py_tool jcodemunch 1.108.558 3.13 jcodemunch-mcp==1.108.558 ;;
    repowise)             py_tool repowise 0.64.1 3.13 repowise==0.64.1 ;;
    # prism v1.0.0. "mcp" is a dependency group in its pyproject, not an extra, so it is added by name.
    prism)                py_tool prism 1.0.0 3.12 "prism @ git+https://github.com/ManvGit17/prism@af0e6388f4581ac00adfdb64fbb96a94401c94c7" &&
                            py_extra prism 1.0.0 "mcp>=1.29.0" ;;
    optave-codegraph)     npm_tool optave-codegraph 3.17.0 @optave/codegraph ;;
    *) echo "unknown tool $1"; return 1 ;;
  esac
}

tools=("$@")
[ ${#tools[@]} -eq 0 ] && tools=(codegraph codebase-memory-mcp gitnexus code-review-graph serena graphify
  codegraphcontext jcodemunch repowise prism optave-codegraph)
for t in "${tools[@]}"; do
  echo "== $t"
  install_one "$t" && echo "ok $t" || echo "FAILED $t"
done
