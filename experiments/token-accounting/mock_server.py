"""Mock OpenAI Responses API. Standard library only; listens on loopback; never contacts OpenAI.

It logs every generation it performs. That log, not OBI, is the source of the expected usage.
The usage numbers are those of OBI's own mock OpenAI server (Apache-2.0):
internal/test/integration/components/ai/openai/mock-server/main.go at the pinned commit.
"""
import json
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]
USAGE = {
    "input_tokens": 36, "input_tokens_details": {"cached_tokens": 0},
    "output_tokens": 691, "output_tokens_details": {"reasoning_tokens": 448}, "total_tokens": 727,
}
LOCK = threading.Lock()
STORE = {}


def log(**entry):
    with LOCK, open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def body(rid, model, status, usage, background=False):
    done = status == "completed"
    return {
        "id": rid, "object": "response", "created_at": 1700000000, "status": status, "background": background,
        "error": {"code": "server_error", "message": "mock failure"} if status == "failed" else None,
        "model": model, "output": [{
            "type": "message", "id": "msg_mock", "status": "completed", "role": "assistant",
            "content": [{"type": "output_text", "text": "MOCK OUTPUT", "annotations": []}]}] if done else [],
        "usage": usage,
    }


# A response generated before observation started.
STORE["resp_preexisting"] = {"model": "gpt-5-mini", "steps": [], "final": "completed", "usage": USAGE, "bg": False}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def reply(self, code, doc):
        data = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if self.headers.get("X-Mock-No-Vendor-Headers") is None:
            self.send_header("openai-version", "2020-10-01")
            self.send_header("openai-processing-ms", "5")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/v1/metrics":
            return self.reply(200, {})
        if self.path.endswith("/cancel"):
            rid = self.path.split("/")[-2]
            r = STORE[rid]
            r.update(steps=[], final="cancelled", usage=None)
            return self.reply(200, body(rid, r["model"], "cancelled", None, True))
        scenario = req["metadata"]["scenario"]
        outcome = req["metadata"].get("outcome", "completed")
        if outcome == "http_error":
            return self.reply(500, {"error": {"message": "mock failure", "type": "server_error", "code": None}})
        rid = "resp_" + uuid.uuid4().hex
        usage = USAGE if outcome in ("completed", "failed_with_usage") else None
        final = "failed" if outcome.startswith("failed") else outcome
        bg = bool(req.get("background"))
        STORE[rid] = {"model": req["model"], "steps": ["queued", "in_progress"] if bg else [],
                      "final": final, "usage": usage, "bg": bg}
        if outcome == "queued":
            STORE[rid]["steps"] = ["queued"] * 100
        elif usage:
            log(scenario=scenario, id=rid, input=usage["input_tokens"], output=usage["output_tokens"])
        if bg:
            return self.reply(200, body(rid, req["model"], "queued", None, True))
        return self.reply(200, body(rid, req["model"], final, usage))

    def do_GET(self):
        rid = self.path.rsplit("/", 1)[-1]
        r = STORE[rid]
        if r["steps"]:
            return self.reply(200, body(rid, r["model"], r["steps"].pop(0), None, r["bg"]))
        return self.reply(200, body(rid, r["model"], r["final"], r["usage"], r["bg"]))


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
