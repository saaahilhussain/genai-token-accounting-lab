"""Records what produced a build or a run. Called by build-obi.sh and run.sh.

provenance.py build BUILD_DIR            writes BUILD_DIR/build.json
provenance.py run BUILD_DIR OUT STARTED  writes OUT/provenance.json and OUT/SHA256SUMS
"""
import datetime
import hashlib
import json
import pathlib
import platform
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
INPUTS = ("build-obi.sh", "collector.yml", "mock_server.py", "obi-config.yml", "provenance.py", "run.sh", "sanitize.py",
          "scenarios.py", "tokacct_client.py", "versions.env")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def pins():
    return dict(x.split("=", 1) for x in (HERE / "versions.env").read_text(encoding="utf-8").splitlines() if x and x[0] != "#")


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout.strip()


def image(ref):
    """The pinned reference, checked against what Docker actually holds."""
    digest = ref.split("@")[1]
    held = json.loads(docker("image", "inspect", ref, "--format", "{{json .RepoDigests}}"))
    if not any(h.endswith("@" + digest) for h in held):
        sys.exit(f"{ref} resolved to {held}")
    return ref


def write_json(path, value):
    path.write_bytes((json.dumps(value, indent=1) + "\n").encode())


def build(directory):
    # "go version -m" reads this from the binary itself, so it does not rely on what the script intended.
    lines = [x.split("\t") for x in (directory / "version.txt").read_text(encoding="utf-8").splitlines()]
    settings = dict(x[2].split("=", 1) for x in lines if len(x) > 2 and x[1] == "build" and "=" in x[2])
    p = pins()
    write_json(directory / "build.json", {
        "built_utc": now(), "binary_sha256": sha256(directory / "obi-bin"), "binary_bytes": (directory / "obi-bin").stat().st_size,
        "embedded": {"go_version": lines[0][0].split(": ")[1], "vcs_revision": settings["vcs.revision"],
                     "vcs_modified": settings["vcs.modified"], "trimpath": settings.get("-trimpath", "false")},
        "go_image": image(p["GO_IMAGE"]), "generator_image": image(p["GENERATOR_IMAGE"])})
    print((directory / "build.json").read_text(encoding="utf-8"))


def run(directory, out, started):
    b = json.loads((directory / "build.json").read_text(encoding="utf-8"))
    if sha256(directory / "obi-bin") != b["binary_sha256"]:
        sys.exit("the OBI binary changed after it was built")
    write_json(out / "provenance.json", {
        "started_utc": started, "finished_utc": now(), "obi_build": b, "collector_image": image(pins()["COLLECTOR_IMAGE"]),
        "input_sha256": {n: sha256(HERE / n) for n in INPUTS},
        "host": {"kernel": platform.release(), "arch": platform.machine(), "python": platform.python_version(),
                 "docker": docker("version", "--format", "{{.Server.Version}}")}})
    files = sorted(f for f in out.iterdir() if f.name != "SHA256SUMS")
    (out / "SHA256SUMS").write_bytes("".join(f"{sha256(f)}  {f.name}\n" for f in files).encode())


if __name__ == "__main__":
    if sys.argv[1] == "build":
        build(pathlib.Path(sys.argv[2]))
    else:
        run(pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3]), sys.argv[4])
