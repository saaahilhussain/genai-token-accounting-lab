#!/usr/bin/env bash
# One complete run. Usage: run.sh BUILD_DIR OUTPUT_DIR (BUILD_DIR from build-obi.sh; OUTPUT_DIR must not exist).
# Needs root (eBPF), kernel BTF, Docker, curl and Python 3.9+. No OpenAI account or key is involved.
# Set RAW_DIR to a folder outside this repository to keep the raw exports. They name your machine.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
. "$HERE/versions.env"
BUILD="$(cd "${1:?usage: run.sh BUILD_DIR OUTPUT_DIR}" && pwd)"; OUT="$(realpath -m "${2:?usage: run.sh BUILD_DIR OUTPUT_DIR}")"
MOCK=28081 OTLP=24318 PROM=29100
[ "$(id -u)" = 0 ] || { echo "run as root: OBI loads eBPF programs" >&2; exit 1; }
[ ! -e "$OUT" ] || { echo "$OUT already exists" >&2; exit 1; }
if [ -n "${RAW_DIR:-}" ]; then
  RAW_DIR="$(realpath -m "$RAW_DIR")"
  case "$RAW_DIR/" in "$REPO"/*) echo "RAW_DIR must be outside this repository" >&2; exit 1;; esac
  [ ! -e "$RAW_DIR" ] || { echo "$RAW_DIR already exists" >&2; exit 1; }
fi
for p in $MOCK $OTLP $PROM; do [ -z "$(ss -ltnH "sport = :$p")" ] || { echo "port $p is in use" >&2; exit 1; }; done

raw="$(mktemp -d)"; chmod 777 "$raw"; pids=(); name="tokacct-collector-$$"
cleanup() {
  kill "${pids[@]}" 2>/dev/null || true
  docker stop -t 2 "$name" >/dev/null 2>&1 || true
  if [ -n "${RAW_DIR:-}" ]; then cp -r "$raw" "$RAW_DIR"; fi
  rm -rf "$raw"
}
trap cleanup EXIT
started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

docker run -d --rm --name "$name" -u 0:0 -p "127.0.0.1:$OTLP:4318" -v "$HERE/collector.yml:/etc/c.yml:ro" -v "$raw:/out" \
  "$COLLECTOR_IMAGE" --config=/etc/c.yml >/dev/null
export PYTHONDONTWRITEBYTECODE=1
python3 "$HERE/mock_server.py" $MOCK "$raw/generations.jsonl" & pids+=($!)
for s in $(cd "$HERE" && python3 -c 'from scenarios import SCENARIOS; print(*SCENARIOS)'); do
  OTEL_SERVICE_NAME="$s" python3 "$HERE/tokacct_client.py" "$s" $MOCK "$raw/go" "$raw/wire.jsonl" & pids+=($!)
done
for _ in $(seq 40); do curl -s -o /dev/null "http://127.0.0.1:$OTLP" && break; sleep 0.25; done
OTEL_EXPORTER_OTLP_METRICS_ENDPOINT="http://127.0.0.1:$OTLP/v1/metrics" OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf \
OTEL_EBPF_METRICS_INTERVAL=1s OTEL_EBPF_PROMETHEUS_PORT=$PROM OTEL_EBPF_METRICS_FEATURES=application OTEL_EBPF_LOG_LEVEL=INFO \
  "$BUILD/obi-bin" --config="$HERE/obi-config.yml" > "$raw/obi.log" 2>&1 & pids+=($!)
for _ in $(seq 80); do grep -q 'Launching p.Tracer' "$raw/obi.log" && break; sleep 0.5; done
grep -q 'Launching p.Tracer' "$raw/obi.log" || { echo "OBI did not start" >&2; tail -5 "$raw/obi.log" >&2; exit 1; }
sleep 5; touch "$raw/go"; sleep 12
curl -sf "http://127.0.0.1:$PROM/metrics" > "$raw/prometheus.txt"
docker stop -t 5 "$name" >/dev/null  # so its file is complete before it is read

python3 "$HERE/sanitize.py" "$raw" "$OUT"
python3 "$HERE/provenance.py" run "$BUILD" "$OUT" "$started"
python3 "$REPO/scripts/verify.py" "$OUT"
