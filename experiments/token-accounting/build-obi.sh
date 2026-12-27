#!/usr/bin/env bash
# Builds unmodified OBI at the pinned commit, inside pinned containers with empty Go caches.
# Usage: build-obi.sh BUILD_DIR (must not exist). Needs Linux on x86-64, git, Docker and Python 3.9+.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/versions.env"
[ ! -e "${1:?usage: build-obi.sh BUILD_DIR}" ] || { echo "$1 already exists" >&2; exit 1; }
mkdir -p "$1"; DIR="$(cd "$1" && pwd)"; cd "$DIR"
mkdir obi gomod gocache
git init -q obi
for try in 1 2 3 4; do
  timeout 150 git -C obi fetch -q --depth 1 https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation.git "$OBI_COMMIT" && break
  [ "$try" != 4 ] || { echo "could not fetch OBI" >&2; exit 1; }
done
git -C obi checkout -q --detach FETCH_HEAD
[ "$(git -C obi rev-parse HEAD)" = "$OBI_COMMIT" ] || { echo "unexpected commit" >&2; exit 1; }

user="$(id -u):$(id -g)"
docker run --rm -u "$user" -v "$DIR/obi:/src" -v "$DIR/gomod:/go/pkg/mod" -e BPF_TARGETS=amd64 -w /src \
  "$GENERATOR_IMAGE" > generate.log 2>&1 || { tail generate.log >&2; exit 1; }
gorun() { docker run --rm -u "$user" -v "$DIR:/b" -v "$DIR/gomod:/go/pkg/mod" -w /b/obi \
  -e HOME=/tmp -e GOCACHE=/b/gocache -e GOTOOLCHAIN=local -e CGO_ENABLED=0 "$GO_IMAGE" go "$@"; }
gorun build -trimpath -buildvcs=true -o ../obi-bin ./cmd/obi 2> build.log || { tail build.log >&2; exit 1; }
[ -z "$(git -C obi status --porcelain --untracked-files=no)" ] || { echo "tracked OBI files changed" >&2; exit 1; }
gorun version -m ../obi-bin > version.txt
python3 "$HERE/provenance.py" build "$DIR"
