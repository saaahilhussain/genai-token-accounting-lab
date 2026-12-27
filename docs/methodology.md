# Methodology

## Question

`gen_ai.client.token.usage` is a histogram of tokens used. If a stored response is read again, is its usage recorded again?

## Setup

1. A mock server implements the parts of the OpenAI Responses API that the scenarios need. It logs each generation it performs.
2. Each scenario is a separate Python process with its own `OTEL_SERVICE_NAME`, so results cannot mix.
3. Unmodified OBI attaches through eBPF before any client sends a request.
4. OBI exports to an OpenTelemetry Collector over OTLP and to its own Prometheus endpoint at the same time.
5. Both exports are reduced to the token data and compared with the mock's log.

| Part | Real or mock |
|---|---|
| OBI, eBPF, OTLP and Prometheus exports | Real |
| HTTP requests over loopback | Real |
| OpenAI server, responses and token counts | **Mock** |

**Expected usage** is what the mock logged, counting each generation once.

## Scenarios

| Name | Calls | Generated | Exported | Purpose |
|---|---|---|---|---|
| `create-only` | 1 create | 36 / 691 | 36 / 691 | Baseline |
| `control-two-creates` | 2 creates | 72 / 1,382 | 72 / 1,382 | Real repeated use |
| `create-get-x1` | Create, 1 read | 36 / 691 | 72 / 1,382 | Repeated count |
| `create-get-x3` | Create, 3 reads | 36 / 691 | 144 / 2,764 | Growth per read |
| `background-get-completed` | Create, 3 polls | 36 / 691 | 36 / 691 | Usage seen only on a read |
| `background-completed-reread-x2` | The same, 2 more reads | 36 / 691 | 108 / 2,073 | Background and rereads |
| `get-only` | 1 read | 0 / 0 | 36 / 691 | Creation not observed |
| `queued` | Create, 2 polls | 0 / 0 | 0 / 0 | No usage yet |
| `failed-background` | Create, 3 polls | 0 / 0 | 0 / 0 | Failure without usage |
| `failed-http-500` | 1 create | 0 / 0 | 0 / 0 | HTTP error |
| `failed-with-usage-reread` | Create, 4 polls | 36 / 691 | 72 / 1,382 | **Hypothetical:** failure with usage |
| `cancelled` | Create, cancel, 1 read | 0 / 0 | 0 / 0 | Cancellation |
| `no-vendor-headers-create-get` | Create, 1 read | 36 / 691 | 36 / 691 | No `openai-*` response headers |
| `app-exports-own-metrics` | OTLP post, create, read | 36 / 691 | 0 / 0 | App already exports its own metrics |

In `no-vendor-headers-create-get`, OBI recorded the read as plain HTTP. In `app-exports-own-metrics`, it recorded none of the calls.

## Where this happens in OBI

At the pinned commit, both exporters record tokens for any span classified as GenAI that reports a count. They do not check the HTTP method, the operation or the response ID:

- OTLP: [`pkg/export/otel/metrics.go`, lines 1299-1311](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/blob/a60d283739697ff1384facd24a60d365d4c5e48c/pkg/export/otel/metrics.go#L1299-L1311)
- Prometheus: [`pkg/export/prom/prom.go`, lines 1418-1425](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/blob/a60d283739697ff1384facd24a60d365d4c5e48c/pkg/export/prom/prom.go#L1418-L1425)

## Semantic conventions

The GenAI conventions v0.1.0 say this about the `fetch_response` operation: "[Instrumentations SHOULD NOT report token usage (as attributes or metrics) for this operation.](https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/model/gen-ai/registry.yaml#L759-L763)"

This is context, not proof of a violation. OBI labels these reads `_OTHER`, not `fetch_response`, and its schema marks this metric as its own.

## Evidence

Each folder in `results/` holds one run:

| File | Content |
|---|---|
| `generations.jsonl` | Every generation the mock performed |
| `wire.jsonl` | Every response each client received |
| `otlp.json` | Final token histograms, and request histograms used to confirm no call was missed |
| `prometheus.txt` | Token series scraped from OBI |
| `provenance.json` | OBI commit, binary, configuration, tools and image digests |
| `SHA256SUMS` | Checksums of the files above |

`sanitize.py` keeps only listed metrics and attributes. It copies counts, sums and buckets without change.

The checksums detect accidental damage. They are not signatures: someone who edits the evidence could also rewrite them. The verifier therefore recomputes the results as well.

## Origin of the test data

- The token numbers (36 input, 691 output, 448 reasoning) are those of OBI's own mock OpenAI server, [`main.go`, lines 80-90](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/blob/a60d283739697ff1384facd24a60d365d4c5e48c/internal/test/integration/components/ai/openai/mock-server/main.go#L80-L90), Apache-2.0.
- The mock server, clients and scenarios were written for this experiment. All message text is placeholder text.
- No OBI source code or binary is included in this repository.
