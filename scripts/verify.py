#!/usr/bin/env python3
"""Recomputes the published results from preserved evidence. Offline; Python 3.9+ standard library only.

Usage: verify.py            checks results/reference and results/repeat, and that they are separate runs
       verify.py RUN_DIR    checks one run
Exits 1 if any check fails. This verifies the evidence, not whether OBI's behaviour is right.
"""
import collections
import json
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXPERIMENT = ROOT / "experiments" / "token-accounting"
sys.dont_write_bytecode = True
sys.path.insert(0, str(EXPERIMENT))
from provenance import INPUTS, pins, sha256  # noqa: E402
from sanitize import ATTRIBUTES, LABELS  # noqa: E402
from scenarios import SCENARIOS, SUPPRESSION_EXPECTED  # noqa: E402

FILES = {"generations.jsonl", "otlp.json", "prometheus.txt", "provenance.json", "wire.jsonl"}
TOKENS, GENAI, HTTP = "gen_ai.client.token.usage", "gen_ai.client.operation.duration", "http.client.request.duration"
PRIVATE = re.compile(r"/home/|/root/|/mnt/|[A-Za-z]:\\+Users|host[._]?(id|name)|instance|[\w.+-]+@[\w-]+\.[a-z]{2,}|\bsk-[\w-]{8}", re.I)
EXPECTED = json.loads((ROOT / "scripts" / "expected.json").read_text(encoding="utf-8"))
COST = EXPECTED["tokens_per_generation"]


class Problems(list):
    def check(self, ok, message):
        if not ok:
            self.append(message)
        return ok


def jsonl(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def check_files(run, bad):
    if not bad.check(run.is_dir(), "run folder is missing"):
        return False
    found = {f.name for f in run.iterdir()}
    for name in sorted((FILES | {"SHA256SUMS"}) - found):
        bad.append(f"missing file {name}")
    for name in sorted(found - FILES - {"SHA256SUMS"}):
        bad.append(f"unexpected file {name}: only sanitized evidence belongs here")
    if bad:
        return False
    listed = dict(reversed(x.split("  ", 1)) for x in (run / "SHA256SUMS").read_text(encoding="utf-8").splitlines())
    bad.check(set(listed) == FILES, "SHA256SUMS does not list exactly the evidence files")
    for name in sorted(FILES):
        bad.check(listed.get(name) == sha256(run / name), f"checksum mismatch: {name}")
        match = PRIVATE.search((run / name).read_text(encoding="utf-8"))
        bad.check(not match, f"possible private data in {name}: {match and match[0]!r}")
    return True


def check_provenance(run, bad):
    p, pin = json.loads((run / "provenance.json").read_text(encoding="utf-8")), pins()
    build = p["obi_build"]
    embedded = build["embedded"]
    bad.check(embedded["vcs_revision"] == pin["OBI_COMMIT"], "provenance: OBI commit differs from versions.env")
    bad.check(embedded["vcs_modified"] == "false", "provenance: OBI was modified")
    bad.check(embedded["go_version"] == pin["GO_VERSION"], "provenance: Go version differs from versions.env")
    bad.check(re.fullmatch(r"[0-9a-f]{64}", build["binary_sha256"]), "provenance: no valid OBI binary hash")
    for key, where in (("GO_IMAGE", build["go_image"]), ("GENERATOR_IMAGE", build["generator_image"]), ("COLLECTOR_IMAGE", p["collector_image"])):
        bad.check(where == pin[key], f"provenance: {key} differs from versions.env")
    for name in INPUTS:
        bad.check(p["input_sha256"].get(name) == sha256(EXPERIMENT / name), f"provenance: {name} is not the version used in this run")
    bad.check(build["built_utc"] <= p["started_utc"] < p["finished_utc"], "provenance: times are out of order")
    return p


def buckets_for(bounds, value, count):
    """OTLP buckets include their upper bound, as Prometheus "le" does."""
    out = [0] * (len(bounds) + 1)
    out[next((i for i, b in enumerate(bounds) if value <= b), len(bounds))] = count
    return out


def read_otlp(run, bad):
    tokens, requests = {}, collections.Counter()
    for p in json.loads((run / "otlp.json").read_text(encoding="utf-8")):
        a, where = p["attributes"], f"OTLP {p['service']} {p['metric']}"
        bad.check(set(a) <= ATTRIBUTES, f"{where}: unexpected attributes {sorted(set(a) - ATTRIBUTES)}")
        bad.check(p["temporality"] == 2, f"{where}: series is not cumulative")
        bad.check(is_number(p["sum"]) and is_number(p["count"]), f"{where}: count or sum is not a finite number")
        bad.check(len(p["buckets"]) == len(p["bounds"]) + 1 and sum(p["buckets"]) == p["count"], f"{where}: buckets do not add up to the count")
        if p["metric"] != TOKENS:
            requests[p["service"], p["metric"]] += p["count"]
            continue
        key = (p["service"], a["gen_ai.operation.name"], a["gen_ai.token.type"])
        if bad.check(key not in tokens, f"{where}: duplicate series {key}"):
            tokens[key] = (p["count"], p["sum"], tuple(p["bounds"]), tuple(p["buckets"]))
    return tokens, requests


def read_prometheus(run, bad):
    raw = collections.defaultdict(lambda: {"le": []})
    for n, line in enumerate((run / "prometheus.txt").read_text(encoding="utf-8").splitlines(), 1):
        m = re.fullmatch(r"gen_ai_client_token_usage_(bucket|count|sum)\{(.*)\} (\S+)", line)
        if not bad.check(m, f"Prometheus line {n} is not a token series"):
            continue
        labels, value = dict(re.findall(r'(\w+)="([^"]*)"', m[2])), float(m[3])
        bad.check(set(labels) <= LABELS, f"Prometheus line {n}: unexpected labels {sorted(set(labels) - LABELS)}")
        bad.check(math.isfinite(value), f"Prometheus line {n}: value is not finite")
        series = raw[labels["job"], labels["gen_ai_operation_name"], labels["gen_ai_token_type"]]
        if m[1] == "bucket":
            series["le"].append((float(labels["le"]), value))
        elif bad.check(m[1] not in series, f"Prometheus line {n}: duplicate series"):
            series[m[1]] = value
    tokens = {}
    for key, s in raw.items():
        le = sorted(s["le"])
        if not bad.check("count" in s and "sum" in s and le and le[-1][0] == math.inf, f"Prometheus {key}: incomplete histogram"):
            continue
        counts = [c for _, c in le]
        bad.check(counts[-1] == s["count"], f"Prometheus {key}: +Inf bucket differs from the count")
        tokens[key] = (s["count"], s["sum"], tuple(b for b, _ in le[:-1]), tuple(b - a for a, b in zip([0] + counts, counts)))
    return tokens


def predict(calls):
    """What this OBI commit exports, given what each client received. Every reported usage is one observation."""
    seen = collections.Counter()
    for c in calls:
        create = c["step"].startswith("create")
        if c["input"] is None or c["scenario"] in SUPPRESSION_EXPECTED:
            continue
        if c["scenario"].startswith("no-vendor-headers") and not create:
            continue  # recorded as plain HTTP
        seen["response" if create else "_OTHER"] += 1
    return dict(seen)


def check_run(run, bad):
    if not check_files(run, bad):
        return None
    provenance = check_provenance(run, bad)
    generations, wire = jsonl(run / "generations.jsonl"), jsonl(run / "wire.jsonl")
    otlp, requests = read_otlp(run, bad)
    prom = read_prometheus(run, bad)
    bad.check(set(SCENARIOS) == set(EXPECTED["scenarios"]) and len(SCENARIOS) == 14, "scenario list does not match expected.json")
    known = set(SCENARIOS)
    for label, names in (("OTLP", {k[0] for k in otlp}), ("Prometheus", {k[0] for k in prom}),
                         ("wire", {w["scenario"] for w in wire}), ("generations", {g["scenario"] for g in generations})):
        bad.check(names <= known, f"{label}: unknown scenarios {sorted(names - known, key=str)}")
    ids = [g["id"] for g in generations]
    bad.check(len(ids) == len(set(ids)), "a generation is logged twice")
    bad.check(all({k: g[k] for k in COST} == COST for g in generations), "a generation has unexpected token counts")

    rows = []
    for name, steps in SCENARIOS.items():
        want, say = EXPECTED["scenarios"][name], lambda text: f"{name}: {text}"  # noqa: B023
        calls = [w for w in wire if w["scenario"] == name]
        mine = [g["id"] for g in generations if g["scenario"] == name]
        bad.check([c["step"] for c in calls] == steps, say("client calls differ from the scenario"))
        bad.check(all((c["input"], c["output"]) in ((None, None), (COST["input"], COST["output"])) for c in calls), say("a client received unexpected usage"))
        bad.check(all(c["id"] in mine or c["id"] == "resp_preexisting" for c in calls if c["input"] is not None), say("usage was returned for a response that was never generated"))
        bad.check(len(mine) == want["generations"], say(f"{len(mine)} generations, expected {want['generations']}"))
        recorded = requests[name, GENAI] + requests[name, HTTP]
        bad.check(recorded == (0 if name in SUPPRESSION_EXPECTED else len(steps)), say(f"OBI recorded {recorded} of {len(steps)} requests"))
        bad.check(predict(calls) == want["recorded"], say(f"client traffic predicts {predict(calls)}, expected {want['recorded']}"))
        for source, series in (("OTLP", otlp), ("Prometheus", prom)):
            got = {k[1:]: v for k, v in series.items() if k[0] == name}
            bad.check(set(got) == {(op, t) for op in want["recorded"] for t in COST}, say(f"{source} has series {sorted(got)}"))
            for (op, kind), (count, total, bounds, buckets) in got.items():
                n = want["recorded"].get(op, 0)
                bad.check(count == n, say(f"{source} {op}/{kind} count is {count:g}, expected {n}"))
                bad.check(total == n * COST.get(kind, math.nan), say(f"{source} {op}/{kind} sum is {total:g}, expected {n * COST.get(kind, 0)}"))
                bad.check(list(buckets) == buckets_for(bounds, COST.get(kind, 0), n), say(f"{source} {op}/{kind} buckets do not match the observations"))
        bad.check({k: v for k, v in otlp.items() if k[0] == name} == {k: v for k, v in prom.items() if k[0] == name}, say("OTLP and Prometheus disagree"))
        total = {t: sum(v[1] for k, v in otlp.items() if k[0] == name and k[2] == t) for t in COST}
        points = sum(v[0] for k, v in otlp.items() if k[0] == name and k[2] == "input")
        by_op = " ".join(f"{k[1]}={v[0]}" for k, v in sorted(otlp.items(), reverse=True) if k[0] == name and k[2] == "input")
        rows.append((name, len(calls), f"{len(mine) * COST['input']}/{len(mine) * COST['output']}", f"{total['input']:g}/{total['output']:g}", points, by_op or "-"))
    return {"rows": rows, "ids": set(ids), "provenance": provenance}


def main(argv):
    pair = not argv
    runs = [pathlib.Path(a) for a in argv] or [ROOT / "results" / "reference", ROOT / "results" / "repeat"]
    done, failed = [], False
    for run in runs:
        bad = Problems()
        try:
            result = check_run(run, bad)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError) as e:
            result = None
            bad.append(f"evidence cannot be read: {type(e).__name__}: {e}")
        done.append(result)
        if result and not bad:
            print(f"{run.name}: {'scenario':32}{'calls':>5}  {'generated':>9}  {'exported':>9}  {'count':>5}  by operation")
            for r in result["rows"]:
                print(f"{' ' * len(run.name)}  {r[0]:32}{r[1]:>5}  {r[2]:>9}  {r[3]:>9}  {r[4]:>5}  {r[5]}")
        for b in bad:
            print(f"FAIL {run.name}: {b}")
        print(f"{'FAIL' if bad else 'PASS'} {run.name}\n")
        failed |= bool(bad)
    if pair and all(done):
        bad = Problems()
        bad.check(not done[0]["ids"] & done[1]["ids"], "the two runs share response IDs, so one is a copy")
        bad.check(done[0]["provenance"]["started_utc"] != done[1]["provenance"]["started_utc"], "the two runs have the same start time")
        bad.check(done[0]["provenance"]["obi_build"]["built_utc"] != done[1]["provenance"]["obi_build"]["built_utc"], "the two runs used the same build")
        bad.check(done[0]["rows"] == done[1]["rows"], "the two runs gave different results")
        for b in bad:
            print(f"FAIL comparison: {b}")
        print(f"{'FAIL' if bad else 'PASS'} comparison of the two runs")
        failed |= bool(bad)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
