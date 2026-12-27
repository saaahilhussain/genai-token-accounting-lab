# Limitations

## Not tested

- Real OpenAI traffic
- HTTP/2, TLS and streaming responses
- Clients in languages other than Python, and the official OpenAI SDKs
- OpenAI-compatible gateways and other providers
- Other OBI versions, processor architectures and kernels

## About the mock

- Token counts are fixed. Only the number of calls changes between scenarios.
- `failed-with-usage-reread` is hypothetical. Whether OpenAI sends usage on failed responses was not checked.
- `app-exports-own-metrics` imitates an instrumented app with a single POST to `/v1/metrics`.

## About the runs

- Both runs were made on one computer, under WSL2. Each had its own source download, build and empty Go caches, but they shared a kernel, Docker and downloaded images. This is repetition, not independent reproduction.
- Clients close their connection after the last call. In earlier trials with the connection left open and idle, OBI had often not reported the last call within 12 seconds. Whether it reports it later was not tested, and those trials are not included here.
- Two identical runs show that the result is repeatable in this setup. They say nothing about how often applications read stored responses.

## About the conclusion

- The verifier checks that the evidence supports the published numbers. It cannot decide whether OBI's behaviour is right.
- No claim is made about billing or about any production system.
- OBI's maintainers had not responded to #4697 when this was written.
