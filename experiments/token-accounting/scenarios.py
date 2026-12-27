"""Each scenario is a list of steps run by its own client process.

create        POST /v1/responses        get     GET  /v1/responses/{id}
create_bg     same, background=true     cancel  POST /v1/responses/{id}/cancel
"""
SCENARIOS = {
    "create-only": ["create"],
    "control-two-creates": ["create", "create"],
    "create-get-x1": ["create", "get"],
    "create-get-x3": ["create", "get", "get", "get"],
    # The mock answers the first two reads of a background response with queued, then in_progress.
    "background-get-completed": ["create_bg", "get", "get", "get"],
    "background-completed-reread-x2": ["create_bg", "get", "get", "get", "get", "get"],
    "get-only": ["get_preexisting"],
    "queued": ["create_bg:queued", "get", "get"],
    "failed-background": ["create_bg:failed", "get", "get", "get"],
    "failed-http-500": ["create:http_error"],
    # Hypothetical: the API allows usage on a failed response, but whether it is sent is unverified.
    "failed-with-usage-reread": ["create_bg:failed_with_usage", "get", "get", "get", "get"],
    "cancelled": ["create_bg:queued", "cancel", "get"],
    # Same calls, but the server omits OpenAI's response headers.
    "no-vendor-headers-create-get": ["create", "get"],
    # The app first sends its own OTLP metrics (to the mock), as an instrumented app would.
    "app-exports-own-metrics": ["otlp", "create", "get"],
}
# OBI is designed to stop recording these services, so missing calls are the finding, not a capture gap.
SUPPRESSION_EXPECTED = {"app-exports-own-metrics"}
