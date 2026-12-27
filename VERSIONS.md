# Versions

Pins live in [`experiments/token-accounting/versions.env`](experiments/token-accounting/versions.env). Both scripts read them, and `verify.py` checks them against each run. The tag digests were checked against their registries on 2026-12-27.

| Component | Pin |
|---|---|
| OBI | `a60d283739697ff1384facd24a60d365d4c5e48c` (`main`, 2026-12-24) |
| Go | 1.27.4, the `toolchain` in OBI's `go.mod` |
| Go image | `golang:1.27.4@sha256:6c84d962396dfb090cedb41e7ec9e9f979888641bb159a317a2bcb11c4f99bd5` |
| OBI generator image | `ghcr.io/open-telemetry/obi-generator:0.2.18@sha256:00da54aef610c9d8ed77757afab9c419079f17852bad0e02fe0102e5ce508be4` |
| Collector image | `otel/opentelemetry-collector:0.156.0@sha256:0beba82d63792511591522a8d582904b9a8ae81710357bfcab731607b8b0ffe2` |
| `actions/checkout` | `3d3c42e5aac5ba805825da76410c181273ba90b1` (v7.0.1) |

## Saved runs

| | Reference | Repeat |
|---|---|---|
| Build finished (UTC) | 2026-12-27 05:52:18 | 2026-12-27 05:54:23 |
| OBI binary SHA-256 | `f8b8390d57fd7aa89beb754d6bf3f054967cc7b65bbc53515fe50721ed9b668d` | The same |
| Source download, Go caches and build folder | Own | Own |

The two separate builds produced identical binaries. The commit, Go version and "not modified" flag were read from the binary itself with `go version -m`.

Both runs used WSL2 kernel 6.6.87.2 on x86-64, Docker 29.1.3 and Python 3.12.3. Full records are in each run's `provenance.json`.
