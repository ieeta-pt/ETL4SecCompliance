"""Orchestrate the extraction-tool benchmark (Reviewer #1, concerns #1 and #7).

For every PDF in ./data, every tool and every run k=1..N, a fresh worker
process converts the document and the output is stored at

    data-output/06-tool-benchmark/outputs/<tool>/<doc>/run<k>.md

with timings appended to data-output/06-tool-benchmark/timings.jsonl.
Re-running resumes: (tool, doc, run) triples already present are skipped.

Usage (from src/):
    uv run python -m benchmarks.tool_benchmark.run_benchmark --runs 5
    uv run python -m benchmarks.tool_benchmark.run_benchmark --runs 5 --tools custom docling
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(SRC, "data")
OUT = os.path.join(SRC, "data-output", "06-tool-benchmark")
PROJECT_PY = os.path.join(SRC, ".venv", "bin", "python")

ALL_TOOLS = ["custom", "pymupdf4llm", "docling"]


def file_props_for(base_name: str) -> dict:
    """Same keyword-matching rule as main.py."""
    with open(os.path.join(SRC, "metadata.json"), encoding="utf-8") as fh:
        metadata = json.load(fh)
    for v in metadata.values():
        if all(k.lower() in base_name.lower() for k in v["file_props"]["keywords"]):
            return v["file_props"]
    raise KeyError(f"no metadata for {base_name}")


def prepare_redacted(pdfs):
    """Regenerate data/redacted/*.pdf with the pipeline's own redaction step so
    all tools see exactly the input the custom extractor sees."""
    sys.path.insert(0, SRC)
    from components.extract_compoment import redact_doc
    for pdf in pdfs:
        redact_doc(pdf, file_props_for(os.path.splitext(os.path.basename(pdf))[0]))


def done_set():
    path = os.path.join(OUT, "timings.jsonl")
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        return {(r["tool"], r["doc"], r["run"]) for r in map(json.loads, fh) if r.get("ok")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--tools", nargs="+", default=ALL_TOOLS, choices=ALL_TOOLS)
    ap.add_argument("--timeout", type=int, default=3 * 3600, help="per-run timeout (s)")
    a = ap.parse_args()

    os.chdir(SRC)
    pdfs = sorted(os.path.join(DATA, f) for f in os.listdir(DATA) if f.endswith(".pdf"))
    prepare_redacted(pdfs)
    done = done_set()
    os.makedirs(OUT, exist_ok=True)

    # run-major order: run 1 of everything first, so partial results are usable
    for run in range(1, a.runs + 1):
        for tool in a.tools:
            for pdf in pdfs:
                doc = os.path.splitext(os.path.basename(pdf))[0]
                if (tool, doc, run) in done:
                    continue
                out_md = os.path.join(OUT, "outputs", tool, doc, f"run{run}.md")
                cmd = [PROJECT_PY, os.path.join(HERE, "tool_worker.py"),
                       "--tool", tool, "--out", out_md,
                       "--pdf", os.path.join(DATA, "redacted", os.path.basename(pdf))]
                if tool == "custom":
                    cmd += ["--pdf-original", pdf,
                            "--file-props", json.dumps(file_props_for(doc))]
                print(f"[run {run}/{a.runs}] {tool:<12} {doc} ...", end=" ", flush=True)
                t0 = time.perf_counter()
                rec = {"tool": tool, "doc": doc, "run": run}
                try:
                    p = subprocess.run(cmd, capture_output=True, text=True, timeout=a.timeout)
                    wall = time.perf_counter() - t0
                    if p.returncode != 0:
                        rec.update(ok=False, wall_s=wall, error=p.stderr[-2000:])
                    else:
                        rec.update(ok=True, wall_s=wall, **json.loads(p.stdout.strip().splitlines()[-1]))
                except subprocess.TimeoutExpired:
                    rec.update(ok=False, wall_s=a.timeout, error="timeout")
                print(f"{'ok' if rec['ok'] else 'FAILED'} ({rec['wall_s']:.1f}s)", flush=True)
                with open(os.path.join(OUT, "timings.jsonl"), "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    main()
