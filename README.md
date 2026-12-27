# genai-token-accounting-lab

When an application creates an OpenAI response and later reads it back, does [OpenTelemetry eBPF Instrumentation](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation) (OBI) record the same tokens again?

**In this test, yes.** Each `GET /v1/responses/{id}` that OBI recorded as an OpenAI call, and that returned a `usage` object, added another observation to `gen_ai.client.token.usage`.

This is a small, reproducible case study of one OBI commit. The OBI instrumentation was real. The OpenAI traffic was not: every call went to a local mock server.

**Upstream status:** reported as [OBI #4697](https://github.com/open-telemetry/opentelemetry-ebpf-instrumentation/issues/4697), which had no maintainer response on 2026-12-27. Whether this is a bug, and what OBI should do instead, is for its maintainers to decide.

## Results

The mock server assigns every generation the same fixed usage: 36 input and 691 output tokens. No model runs, so these are test values, not measured consumption. Two runs, each with its own build of OBI, gave identical results. OTLP and Prometheus agreed in both.

| Scenario | Generated (in / out) | Exported (in / out) | Observations per token type |
|---|---|---|---|
| Create | 36 / 691 | 36 / 691 | 1 `response` |
| **Control:** two separate creates | 72 / 1,382 | 72 / 1,382 | 2 `response` |
| Create, then 1 read | 36 / 691 | **72 / 1,382** | 1 `response`, 1 `_OTHER` |
| Create, then 3 reads | 36 / 691 | **144 / 2,764** | 1 `response`, 3 `_OTHER` |
| Background, polled until complete | 36 / 691 | 36 / 691 | 1 `_OTHER` |
| Background, then 2 more reads | 36 / 691 | **108 / 2,073** | 3 `_OTHER` |
| Read only, creation not observed | 0 / 0 | **36 / 691** | 1 `_OTHER` |

One create plus one read exports the same total as two creates. In this metric, only `gen_ai.operation.name` tells them apart: OBI labels creation `response` and reads `_OTHER`.

In two scenarios, reads were not counted again:

- **No OpenAI response headers:** OBI recorded the read as plain HTTP.
- **App already exporting its own metrics:** OBI recorded none of its calls.

All 14 scenarios are described in [docs/methodology.md](docs/methodology.md). One of them, a failed response that carries usage, is hypothetical.

### Why ignoring reads is not enough

A background response is created with `usage: null`. Its tokens first appear on a later read. In this experiment, OBI therefore labelled every background token observation `_OTHER`. Excluding `_OTHER` removes all of them: the background total becomes **0 / 0**, although the mock generated 36 / 691.

## Check the results

This needs only Python 3.9 or later. It works offline, without root, Docker or eBPF:

```
python3 scripts/verify.py
python3 scripts/test_verify.py
```

The first command recomputes every number in the table from the saved evidence. The second damages copies of that evidence and confirms that each change is detected.

To run the experiment itself, see [REPRODUCE.md](REPRODUCE.md).

## How it works

```mermaid
flowchart LR
  C[14 Python clients] -->|HTTP/1.1 requests| M[Mock OpenAI server]
  O[OBI] -. observes through eBPF .-> C
  O -->|pushes OTLP| K[OpenTelemetry Collector]
  R[run.sh] -->|scrapes /metrics| O
  K --> E[Sanitized evidence]
  R --> E
  M -->|generation log| E
  C -->|received usage| E
  E --> V[verify.py]
```

OBI pushes OTLP metrics to the Collector. For Prometheus, OBI serves a `/metrics` endpoint and `run.sh` scrapes it once at the end of the run. No Prometheus server is involved.

## What this does not show

- That real OpenAI traffic behaves the same way.
- Any effect on billing. These are telemetry totals, not invoices.
- Behaviour with HTTP/2, streaming, other languages or other OBI versions.
- Independent reproduction. Both runs were made on the same computer.

More in [docs/limitations.md](docs/limitations.md).

## Related work

The official [semantic-conventions-conformance](https://github.com/open-telemetry/semantic-conventions-conformance) project checks whether instrumentations emit what the conventions describe. It is the right place for conformance testing. On 2026-12-27 it ran OBI for HTTP, but not for GenAI.

This repository asks a narrower question: do exported totals match known token use across several related calls?

## AI assistance

An AI assistant (Claude) wrote the scripts, verifier and documentation drafts, traced the OBI code, ran the experiments on the owner's computer and analysed the results.

The repository owner completed an engineering review before publication.

## Licence

Apache-2.0; see [LICENSE](LICENSE). The mock's token numbers come from OBI's own test server, as described in [docs/methodology.md](docs/methodology.md#origin-of-the-test-data).

This project is not affiliated with or endorsed by OpenTelemetry, OpenAI or Prometheus.
