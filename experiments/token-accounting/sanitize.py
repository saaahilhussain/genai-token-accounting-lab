"""Reduces raw exports to the evidence the verifier needs. Usage: sanitize.py RAW_DIR OUTPUT_DIR

Works from allowlists: only known metrics and attributes are written, so host names, host IDs and
process details never reach OUTPUT_DIR. Counts, sums and buckets are copied without change.
"""
import json
import pathlib
import re
import sys

METRICS = ("gen_ai.client.token.usage", "gen_ai.client.operation.duration", "http.client.request.duration")
ATTRIBUTES = {"gen_ai.operation.name", "gen_ai.provider.name", "gen_ai.token.type", "gen_ai.request.model",
              "gen_ai.response.model", "server.address", "server.port", "http.request.method", "http.response.status_code"}
LABELS = {a.replace(".", "_") for a in ATTRIBUTES} | {"job", "le"}


def write(path, text):
    path.write_bytes(text.encode())  # bytes, so line endings are the same on every system


def otlp(raw):
    latest = {}  # series are cumulative, so the newest point of each one is its total
    for line in (raw / "otlp-metrics.jsonl").read_text(encoding="utf-8").splitlines():
        for rm in json.loads(line)["resourceMetrics"]:
            service = {a["key"]: a["value"] for a in rm["resource"].get("attributes", [])}.get("service.name", {}).get("stringValue")
            for m in (m for sm in rm["scopeMetrics"] for m in sm.get("metrics", []) if m["name"] in METRICS):
                for p in m["histogram"]["dataPoints"]:
                    every = {a["key"]: next(iter(a["value"].values())) for a in p["attributes"]}
                    key = (service, m["name"], json.dumps(every, sort_keys=True))
                    if key in latest and int(p["timeUnixNano"]) < latest[key][0]:
                        continue
                    latest[key] = (int(p["timeUnixNano"]), {
                        "service": service, "metric": m["name"], "unit": m.get("unit", ""),
                        "temporality": m["histogram"]["aggregationTemporality"],
                        "attributes": {k: every[k] for k in sorted(ATTRIBUTES & every.keys())},
                        "count": int(p["count"]), "sum": p.get("sum", 0),
                        "bounds": p["explicitBounds"], "buckets": [int(b) for b in p["bucketCounts"]]})
    return [point for _, (_, point) in sorted(latest.items())]


def prometheus(raw):
    lines = []
    for line in (raw / "prometheus.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"(gen_ai_client_token_usage_(?:bucket|count|sum))\{(.*)\} (\S+)", line)
        if m:
            kept = [f'{k}="{v}"' for k, v in re.findall(r'(\w+)="((?:[^"\\]|\\.)*)"', m[2]) if k in LABELS]
            lines.append(f"{m[1]}{{{','.join(kept)}}} {m[3]}")
    return lines


if __name__ == "__main__":
    raw, out = map(pathlib.Path, sys.argv[1:3])
    points, lines = otlp(raw), prometheus(raw)
    out.mkdir(parents=True)
    write(out / "otlp.json", "[\n" + ",\n".join(json.dumps(p) for p in points) + "\n]\n")
    write(out / "prometheus.txt", "\n".join(lines) + "\n")
    for name in ("generations.jsonl", "wire.jsonl"):
        write(out / name, (raw / name).read_text(encoding="utf-8"))
