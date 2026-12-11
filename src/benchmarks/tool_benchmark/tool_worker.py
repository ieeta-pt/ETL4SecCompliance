"""Run ONE extraction tool on ONE PDF in a fresh process and write its text output.

Invoked by run_benchmark.py so that every (tool, file, run) triple starts cold:
no cached models, no warm interpreter state. That makes run-to-run differences
attributable to the tool itself, which is what the determinism check needs.

Prints one JSON line on stdout:
    {"tool": ..., "init_s": ..., "convert_s": ..., "chars": ..., "meta": {...}}

init_s    = imports + model/JVM loading (one-off cost)
convert_s = the conversion call itself
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", ".."))


def run_custom(pdf_original: str, file_props: dict):
    """The paper's extractor. It receives the ORIGINAL pdf and redacts it itself,
    so its timing includes the redaction step (the other tools get the already
    redacted PDF for free)."""
    t0 = time.perf_counter()
    sys.path.insert(0, SRC)
    cwd = os.getcwd()
    os.chdir(SRC)
    from components.extract_compoment import convert_to_markdown
    t1 = time.perf_counter()
    text = convert_to_markdown(pdf_original, file_props)
    t2 = time.perf_counter()
    os.chdir(cwd)
    return text, t1 - t0, t2 - t1, {"input": "original pdf (redaction included in timing)"}


def run_pymupdf4llm(pdf: str):
    t0 = time.perf_counter()
    import pymupdf4llm  # auto-activates pymupdf.layout (ML layout) when installed
    import pymupdf
    layout = getattr(pymupdf, "_get_layout", None) is not None
    t1 = time.perf_counter()
    text = pymupdf4llm.to_markdown(pdf)
    t2 = time.perf_counter()
    return text, t1 - t0, t2 - t1, {"version": pymupdf4llm.__version__, "layout_mode": layout}


def run_docling(pdf: str):
    t0 = time.perf_counter()
    from docling.document_converter import DocumentConverter
    import importlib.metadata as md
    conv = DocumentConverter()  # library defaults
    t1 = time.perf_counter()
    text = conv.convert(pdf).document.export_to_markdown()
    t2 = time.perf_counter()
    return text, t1 - t0, t2 - t1, {"version": md.version("docling")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tool", required=True,
                    choices=["custom", "pymupdf4llm", "docling"])
    ap.add_argument("--pdf", required=True, help="redacted PDF (input for third-party tools)")
    ap.add_argument("--pdf-original", help="original PDF (input for the custom extractor)")
    ap.add_argument("--file-props", help="JSON file_props from metadata.json (custom only)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    if a.tool == "custom":
        text, init_s, conv_s, meta = run_custom(a.pdf_original, json.loads(a.file_props))
    else:
        text, init_s, conv_s, meta = globals()[f"run_{a.tool}"](a.pdf)

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(json.dumps({"tool": a.tool, "init_s": init_s, "convert_s": conv_s,
                      "chars": len(text), "meta": meta}))


if __name__ == "__main__":
    main()
