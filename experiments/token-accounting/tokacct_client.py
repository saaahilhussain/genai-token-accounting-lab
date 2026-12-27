"""Runs one scenario over a single keep-alive connection, after the start file appears."""
import http.client
import json
import os
import sys
import time

from scenarios import SCENARIOS

name, port, start_file, log_file = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
while not os.path.exists(start_file):
    time.sleep(0.1)
conn = http.client.HTTPConnection("127.0.0.1", port)
headers = {"Content-Type": "application/json"}
if name.startswith("no-vendor-headers"):
    headers["X-Mock-No-Vendor-Headers"] = "1"
rid = None
for step in SCENARIOS[name]:
    action, _, outcome = step.partition(":")
    payload = None
    if action.startswith("create"):
        method, path = "POST", "/v1/responses"
        payload = json.dumps({"model": "gpt-5-mini", "input": "MOCK INPUT", "background": action == "create_bg",
                              "metadata": {"scenario": name, "outcome": outcome or "completed"}})
    elif action == "otlp":
        method, path, payload = "POST", "/v1/metrics", "{}"
    elif action == "cancel":
        method, path = "POST", f"/v1/responses/{rid}/cancel"
    else:
        method, path = "GET", f"/v1/responses/{'resp_preexisting' if action == 'get_preexisting' else rid}"
    conn.request(method, path, payload, headers)
    resp = conn.getresponse()
    doc = json.loads(resp.read())
    rid = doc.get("id", rid)
    usage = doc.get("usage") or {}
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps({"scenario": name, "step": step, "method": method, "id": doc.get("id"), "http": resp.status,
                            "status": doc.get("status"), "input": usage.get("input_tokens"),
                            "output": usage.get("output_tokens")}) + "\n")
    time.sleep(2 if action == "otlp" else 0.4)
conn.close()  # OBI may not report the last call while the connection stays open and idle
time.sleep(60)  # stay alive so OBI does not expire this service's metrics before they are read
