# Reproduction

## Verify the saved evidence

Python 3.9 or later, on any system:

```
python3 scripts/verify.py
python3 scripts/test_verify.py
```

Both exit with 0 on success and 1 on failure.

## Run the experiment

### Requirements

- Linux or WSL2 on x86-64, with root, eBPF and kernel BTF (`/sys/kernel/btf/vmlinux`)
- Docker, git, curl, `ss` and Python 3.9 or later
- About 4 GB of disk space per build
- Free local ports: 28081 (mock), 24318 (Collector) and 29100 (Prometheus)

Go is not needed, because OBI is compiled in a pinned container. No OpenAI account or key is involved.

**OBI loads eBPF programs into the running kernel for under a minute.** Use a disposable machine if that matters to you.

### Steps

As root, from the repository folder:

```
bash experiments/token-accounting/build-obi.sh ~/obi-build
bash experiments/token-accounting/run.sh ~/obi-build ~/obi-run
```

The build takes several minutes. The run takes about a minute and finishes by verifying its own output.

On WSL, keep the build folder on the Linux file system. A Windows drive is much slower.

### Compare with the published runs

`verify.py` prints the same table for any run folder:

```
python3 scripts/verify.py ~/obi-run
```

The binary hash in `provenance.json` can be compared with the published ones. Response IDs and times will differ.

## Raw exports

Raw exports contain your host name and host ID, so `run.sh` deletes them after sanitizing. To keep them, set `RAW_DIR` to a folder outside this repository. The script refuses a folder inside it.

## Changing the experiment

`verify.py` checks that the scripts and configuration are the ones used in the saved runs. If you change them, make new runs.
