#!/usr/bin/env python3
"""Proves that verify.py rejects damaged evidence. Works on temporary copies; never changes results/.

"resealed" cases also rewrite SHA256SUMS, so the checksum cannot be what catches them.
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "experiments" / "token-accounting"))
from provenance import sha256  # noqa: E402


class VerifierRejects(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name) / "copy"
        for part in ("scripts", "experiments", "results"):
            shutil.copytree(ROOT / part, self.root / part, ignore=shutil.ignore_patterns("__pycache__"))
        self.run_dir = self.root / "results" / "reference"

    def verify(self):
        r = subprocess.run([sys.executable, str(self.root / "scripts" / "verify.py")], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def rejected(self, *messages):
        code, text = self.verify()
        self.assertEqual(code, 1, text)
        self.assertNotIn("Traceback", text)
        for m in messages:
            self.assertIn(m, text)

    def edit(self, name, change, reseal=True):
        path = self.run_dir / name
        before = path.read_bytes()
        path.write_bytes(change(before.decode()).encode())
        self.assertNotEqual(before, path.read_bytes(), "the test did not change anything")
        if reseal:
            self.reseal()

    def reseal(self):
        files = sorted(f for f in self.run_dir.iterdir() if f.name != "SHA256SUMS")
        (self.run_dir / "SHA256SUMS").write_bytes("".join(f"{sha256(f)}  {f.name}\n" for f in files).encode())

    def edit_json(self, name, change):
        def apply(text):
            doc = json.loads(text)
            change(doc)
            return json.dumps(doc)
        self.edit(name, apply)

    @staticmethod
    def tokens(doc, service, operation, kind="input"):
        return next(p for p in doc if p["service"] == service and p["metric"] == "gen_ai.client.token.usage"
                    and p["attributes"]["gen_ai.operation.name"] == operation and p["attributes"]["gen_ai.token.type"] == kind)

    @staticmethod
    def prom_value(text, suffix, job, operation, value):
        pattern = rf'(?m)^(gen_ai_client_token_usage_{suffix}\{{(?=[^\n]*operation_name="{operation}")(?=[^\n]*type="input")(?=[^\n]*job="{job}")[^\n]*\}}) \S+$'
        return re.sub(pattern, rf"\1 {value}", text, count=1)

    # Control: without this, every other test could pass for the wrong reason.
    def test_unchanged_copy_passes(self):
        code, text = self.verify()
        self.assertEqual(code, 0, text)

    # Missing evidence
    def test_each_missing_file(self):
        for name in ("generations.jsonl", "otlp.json", "prometheus.txt", "provenance.json", "wire.jsonl", "SHA256SUMS"):
            with self.subTest(name):
                held = (self.run_dir / name).read_bytes()
                (self.run_dir / name).unlink()
                self.rejected(f"missing file {name}")
                (self.run_dir / name).write_bytes(held)

    def test_missing_run(self):
        shutil.rmtree(self.root / "results" / "repeat")
        self.rejected("repeat: run folder is missing")

    def test_scenario_missing_from_both_exports(self):
        self.edit_json("otlp.json", lambda d: d.__setitem__(slice(None), [p for p in d if p["service"] != "create-get-x3"]))
        self.edit("prometheus.txt", lambda t: "".join(x for x in t.splitlines(True) if 'job="create-get-x3"' not in x))
        self.rejected("create-get-x3: OTLP has series []", "create-get-x3: OBI recorded 0 of 4 requests")

    def test_missing_client_call(self):
        self.edit("wire.jsonl", lambda t: "".join(t.splitlines(True)[1:]))
        self.rejected("client calls differ from the scenario")

    def test_missing_generation(self):
        self.edit("generations.jsonl", lambda t: "".join(t.splitlines(True)[1:]))
        self.rejected("0 generations, expected 1")

    # Corrupted evidence
    def test_changed_byte_without_reseal(self):
        self.edit("prometheus.txt", lambda t: t.replace("36", "37", 1), reseal=False)
        self.rejected("checksum mismatch: prometheus.txt")

    def test_truncated_json(self):
        self.edit("otlp.json", lambda t: t[:len(t) // 2])
        self.rejected("evidence cannot be read")

    def test_truncated_prometheus(self):
        self.edit("prometheus.txt", lambda t: t[:len(t) // 2])
        self.rejected("FAIL reference")

    def test_not_a_number(self):
        self.edit("prometheus.txt", lambda t: self.prom_value(t, "sum", "create-only", "response", "NaN"))
        self.rejected("value is not finite")

    # Inconsistent evidence
    def test_prometheus_sum(self):
        self.edit("prometheus.txt", lambda t: self.prom_value(t, "sum", "create-get-x1", "_OTHER", 0))
        self.rejected("create-get-x1: Prometheus _OTHER/input sum is 0, expected 36", "create-get-x1: OTLP and Prometheus disagree")

    def test_prometheus_count(self):
        self.edit("prometheus.txt", lambda t: self.prom_value(t, "count", "create-get-x3", "_OTHER", 1))
        self.rejected("create-get-x3: Prometheus _OTHER/input count is 1, expected 3", "+Inf bucket differs from the count")

    def test_otlp_sum(self):
        self.edit_json("otlp.json", lambda d: self.tokens(d, "create-only", "response").update(sum=72))
        self.rejected("create-only: OTLP response/input sum is 72, expected 36", "OTLP and Prometheus disagree")

    def test_otlp_count(self):
        self.edit_json("otlp.json", lambda d: self.tokens(d, "create-only", "response").update(count=2))
        self.rejected("create-only: OTLP response/input count is 2, expected 1", "buckets do not add up to the count")

    def test_both_exporters_changed_the_same_way(self):
        self.edit_json("otlp.json", lambda d: self.tokens(d, "create-get-x1", "_OTHER").update(sum=0))
        self.edit("prometheus.txt", lambda t: self.prom_value(t, "sum", "create-get-x1", "_OTHER", 0))
        code, text = self.verify()
        self.assertEqual(code, 1)
        self.assertNotIn("disagree", text)  # agreement alone would have missed it
        self.assertIn("create-get-x1: OTLP _OTHER/input sum is 0, expected 36", text)

    def test_observation_in_wrong_bucket(self):
        def move(d):
            b = self.tokens(d, "create-only", "response")["buckets"]
            i = b.index(1)
            b[i], b[i + 1] = 0, 1
        self.edit_json("otlp.json", move)
        self.rejected("create-only: OTLP response/input buckets do not match the observations")

    def test_retrieval_relabelled_as_creation(self):
        self.edit_json("otlp.json", lambda d: self.tokens(d, "get-only", "_OTHER")["attributes"].update({"gen_ai.operation.name": "response"}))
        self.rejected("get-only: OTLP has series", "OTLP and Prometheus disagree")

    def test_duplicate_series(self):
        self.edit_json("otlp.json", lambda d: d.append(dict(self.tokens(d, "create-only", "response"))))
        self.rejected("duplicate series")

    def test_delta_temporality(self):
        self.edit_json("otlp.json", lambda d: d[0].update(temporality=1))
        self.rejected("series is not cumulative")

    def test_client_usage_changed(self):
        self.edit("wire.jsonl", lambda t: t.replace('"input": 36', '"input": 35', 1))
        self.rejected("a client received unexpected usage")

    def test_client_usage_removed(self):
        self.edit("wire.jsonl", lambda t: t.replace('"input": 36, "output": 691', '"input": null, "output": null', 1))
        self.rejected("client traffic predicts")

    # Provenance
    def test_wrong_obi_commit(self):
        self.edit_json("provenance.json", lambda d: d["obi_build"]["embedded"].update(vcs_revision="0" * 40))
        self.rejected("OBI commit differs")

    def test_wrong_image_digest(self):
        self.edit_json("provenance.json", lambda d: d.update(collector_image="otel/opentelemetry-collector:0.156.0"))
        self.rejected("COLLECTOR_IMAGE differs")

    def test_configuration_changed_after_the_run(self):
        path = self.root / "experiments" / "token-accounting" / "obi-config.yml"
        path.write_bytes(path.read_bytes().replace(b"65536", b"1024"))
        self.rejected("obi-config.yml is not the version used in this run")

    def test_repeat_is_a_copy(self):
        shutil.rmtree(self.root / "results" / "repeat")
        shutil.copytree(self.run_dir, self.root / "results" / "repeat")
        self.rejected("share response IDs", "same start time", "same build")

    # Privacy
    def test_raw_export_added(self):
        (self.run_dir / "otlp-metrics.jsonl").write_text("{}")
        self.rejected("unexpected file otlp-metrics.jsonl")

    def test_machine_label_restored(self):
        self.edit("prometheus.txt", lambda t: t.replace('job="', 'instance="machine:1",job="', 1))
        self.rejected("possible private data in prometheus.txt", "unexpected labels ['instance']")


if __name__ == "__main__":
    unittest.main()
