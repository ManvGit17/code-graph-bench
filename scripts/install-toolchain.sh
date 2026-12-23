#!/usr/bin/env bash
# Phase 0 toolchain: Maven, pyright, TypeScript 5 + language server, JDT LS, JDK 21 (for Neo4j), Neo4j.
# One install at a time. Re-running skips what is already there. Run from the repo root.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/env.sh"
DL=$CGB/downloads
mkdir -p "$DL" "$CGB_TOOLS"

get() {  # get <url> <file>
  [ -s "$DL/$2" ] || { curl -fSL --retry 3 -o "$DL/$2.part" "$1" && mv "$DL/$2.part" "$DL/$2"; }
}
check() {  # check <sha256sum|sha512sum> <expected> <file>
  local got; got=$("$1" "$DL/$3" | cut -d' ' -f1)
  [ "$got" = "$2" ] || { echo "CHECKSUM MISMATCH for $3: $got != $2"; exit 1; }
  echo "checksum ok: $3 $2"
}
unzip_to() {  # unzip_to <zip> <dir>
  [ -d "$2" ] && return 0
  mkdir -p "$2" && unzip -q "$DL/$1" -d "$2"
}

MVN=3.9.16
get https://repo1.maven.org/maven2/org/apache/maven/apache-maven/$MVN/apache-maven-$MVN-bin.zip maven-$MVN.zip
check sha512sum "$(curl -fsSL https://repo1.maven.org/maven2/org/apache/maven/apache-maven/$MVN/apache-maven-$MVN-bin.zip.sha512 | cut -d' ' -f1)" maven-$MVN.zip
unzip_to maven-$MVN.zip "$CGB_TOOLS/maven/$MVN"

PYRIGHT=1.1.414
[ -d "$CGB_TOOLS/pyright/$PYRIGHT/node_modules" ] ||
  npm install --silent --ignore-scripts --prefix "$CGB_TOOLS/pyright/$PYRIGHT" pyright@$PYRIGHT

TS=5.9.3 TSLS=6.1.0
[ -d "$CGB_TOOLS/typescript/$TS/node_modules" ] ||
  npm install --silent --ignore-scripts --prefix "$CGB_TOOLS/typescript/$TS" typescript@$TS typescript-language-server@$TSLS

# bun, only to install hono's lockfile (the TypeScript corpus)
BUN=1.2.20
get https://registry.npmjs.org/@oven/bun-windows-x64/-/bun-windows-x64-$BUN.tgz bun-$BUN.tgz
check sha256sum af4dfbec8b801faf9d1f263f86256ff3fce91bcee768c1865619c62c50ed89e1 bun-$BUN.tgz
if [ ! -d "$CGB_TOOLS/bun/$BUN" ]; then
  mkdir -p "$CGB_TOOLS/bun/$BUN" && tar -xzf "$(cygpath -u "$DL/bun-$BUN.tgz")" -C "$(cygpath -u "$CGB_TOOLS/bun/$BUN")"
fi

JDTLS=1.64.0 JDTLS_BUILD=202612071418
F=jdt-language-server-$JDTLS-$JDTLS_BUILD.tar.gz
get https://download.eclipse.org/jdtls/milestones/$JDTLS/$F $F
check sha256sum "$(curl -fsSL https://download.eclipse.org/jdtls/milestones/$JDTLS/$F.sha256 | cut -d' ' -f1)" $F
if [ ! -d "$CGB_TOOLS/jdtls/$JDTLS" ]; then
  mkdir -p "$CGB_TOOLS/jdtls/$JDTLS" && tar -xzf "$(cygpath -u "$DL/$F")" -C "$(cygpath -u "$CGB_TOOLS/jdtls/$JDTLS")"
fi

# Neo4j 5.26 LTS is what prism's compose file uses (neo4j:5-community). It does not support the
# installed JDK 25, so it gets its own portable JDK 21.
JDK=21.0.13.1+2
get "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.zip" jre21.zip
check sha256sum e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1 jre21.zip
unzip_to jre21.zip "$CGB_TOOLS/jdk/$JDK"

NEO=5.26.30
get https://dist.neo4j.org/neo4j-community-$NEO-windows.zip neo4j-$NEO.zip
check sha256sum "$(curl -fsSL https://dist.neo4j.org/neo4j-community-$NEO-windows.zip.sha256 | cut -d' ' -f1)" neo4j-$NEO.zip
if [ ! -d "$CGB_TOOLS/neo4j/$NEO" ]; then
  unzip_to neo4j-$NEO.zip "$CGB_TOOLS/neo4j/$NEO"
  CONF=$CGB_TOOLS/neo4j/$NEO/neo4j-community-$NEO/conf/neo4j.conf
  # Heap 768 MB + page cache 256 MB: about 1 GB configured, under the 1.5 GB total cap.
  cat >> "$CONF" <<EOF

# Code Graph Bench
server.memory.heap.initial_size=512m
server.memory.heap.max_size=768m
server.memory.pagecache.size=256m
server.default_listen_address=127.0.0.1
server.jvm.additional=-XX:MaxDirectMemorySize=256m
dbms.usage_report.enabled=false
EOF
fi
echo "toolchain ready"
