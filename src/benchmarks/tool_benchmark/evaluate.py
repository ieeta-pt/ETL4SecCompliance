"""Score the outputs of run_benchmark.py. No gold annotations are used.

References are taken from the PDFs themselves:
  * TEXT   : the text layer of the redacted PDF as extracted by poppler's
             `pdftotext` (independent of PyMuPDF, so the custom extractor is not
             graded against its own library). Redacted = the same input all
             tools receive; margins/headers/copyright lines are removed by
             design in every case.
  * TITLES : the PDF outline (bookmarks) authored by the publisher
             (pymupdf `get_toc()` on the original PDF).

Metrics per (tool, doc):
  word_recall / word_precision / word_f1   multiset of word tokens vs reference
  bigram_recall                            adjacent-word pairs (detects split/garbled text)
  shingle8_recall                          fraction of reference 8-word windows present
                                           in the output (a dropped paragraph lowers it)
  longest_lost_span                        longest run of consecutive reference words
                                           not covered by any shared 8-gram
  title_line_recall                        TOC titles appearing as a standalone line
                                           (markdown markers / section number allowed)
  title_contig_recall                      TOC titles appearing contiguously anywhere
  deterministic                            all N runs byte-identical (sha256)
  time mean/std                            per-run conversion time (fresh process each run)

Usage (from src/):
    uv run python -m benchmarks.tool_benchmark.evaluate
"""
import collections
import csv
import hashlib
import html
import json
import os
import re
import statistics
import subprocess
import unicodedata

import shutil

import pymupdf

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(SRC, "data")
OUT = os.path.join(SRC, "data-output", "06-tool-benchmark")
TOOLS = ["custom", "pymupdf4llm", "docling"]
LABEL = {"custom": "Proposed (PyMuPDF rules)", "pymupdf4llm": "PyMuPDF4LLM", "docling": "Docling"}
K = 8  # shingle size

TOKEN = re.compile(r"[a-z0-9]+")


def norm(text: str) -> str:
    text = html.unescape(text)                 # custom extractor writes &#x..; entities
    text = unicodedata.normalize("NFKC", text)  # ligatures, full-width forms
    return text.lower()


def tokens(text: str) -> list[str]:
    return TOKEN.findall(norm(text))


def ngrams(toks, n):
    return list(zip(*(toks[i:] for i in range(n))))


def multiset_overlap(ref, out):
    cr, co = collections.Counter(ref), collections.Counter(out)
    inter = sum((cr & co).values())
    return inter, sum(cr.values()), sum(co.values())


def lost_spans(ref_toks, out_shingles):
    """Mark every reference word covered by at least one K-gram that also occurs
    in the output; return uncovered runs (start, length) sorted by length."""
    covered = [False] * len(ref_toks)
    for i, g in enumerate(ngrams(ref_toks, K)):
        if g in out_shingles:
            for j in range(i, i + K):
                covered[j] = True
    spans, i = [], 0
    while i < len(covered):
        if not covered[i]:
            j = i
            while j < len(covered) and not covered[j]:
                j += 1
            spans.append((i, j - i))
            i = j
        else:
            i += 1
    return sorted(spans, key=lambda s: -s[1])


MD_PREFIX = re.compile(r"^\s*(#{1,6}\s*|[-*+]\s+|>\s*)?")
SECNUM = re.compile(r"^(annex\s+[a-z]|appendix\s+[a-z]|[a-z]?\d+(\.\d+)*|[ivxlc]+)\.?\s+", re.I)


def title_scores(titles, out_text):
    line_set = set()
    for line in out_text.splitlines():
        line = MD_PREFIX.sub("", norm(line)).replace("*", "").replace("_", " ")
        t = " ".join(TOKEN.findall(line))
        if t:
            line_set.add(t)
            line_set.add(" ".join(TOKEN.findall(SECNUM.sub("", line))))
    flat = " " + " ".join(tokens(out_text)) + " "
    hit_line = hit_contig = 0
    missing = []
    for title in titles:
        t = " ".join(TOKEN.findall(norm(title)))
        t_nonum = " ".join(TOKEN.findall(SECNUM.sub("", norm(title))))
        line_ok = t in line_set or (t_nonum and t_nonum in line_set)
        contig_ok = f" {t} " in flat or (t_nonum and f" {t_nonum} " in flat)
        hit_line += line_ok
        hit_contig += contig_ok
        if not line_ok:
            missing.append(title)
    n = len(titles)
    return hit_line / n, hit_contig / n, missing


def reference_text(pdf_path: str) -> tuple[str, str]:
    """poppler pdftotext if installed, else pypdf (also independent of PyMuPDF)."""
    if shutil.which("pdftotext"):
        out = subprocess.run(["pdftotext", "-enc", "UTF-8", pdf_path, "-"], capture_output=True, check=True)
        return out.stdout.decode("utf-8"), "pdftotext"
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(pdf_path).pages), "pypdf"


def main():
    with open(os.path.join(OUT, "timings.jsonl"), encoding="utf-8") as fh:
        timings = [r for r in map(json.loads, fh) if r.get("ok")]

    docs = sorted(os.path.splitext(f)[0] for f in os.listdir(DATA) if f.endswith(".pdf"))
    rows, details = [], {}
    for doc in docs:
        orig = os.path.join(DATA, doc + ".pdf")
        red = os.path.join(DATA, "redacted", doc + ".pdf")
        pdf = pymupdf.open(orig)
        n_pages = pdf.page_count
        titles = [t for _, t, _ in pdf.get_toc() if TOKEN.findall(norm(t))]
        ref_text, ref_engine = reference_text(red)
        print(f"[ref] {doc}: {ref_engine}")
        ref = tokens(ref_text)
        ref_bi = ngrams(ref, 2)

        for tool in TOOLS:
            d = os.path.join(OUT, "outputs", tool, doc)
            runs = sorted(f for f in os.listdir(d) if f.endswith(".md")) if os.path.isdir(d) else []
            if not runs:
                continue
            hashes = []
            for r in runs:
                with open(os.path.join(d, r), "rb") as fh:
                    hashes.append(hashlib.sha256(fh.read()).hexdigest())
            with open(os.path.join(d, runs[0]), encoding="utf-8") as fh:
                text = fh.read()
            out = tokens(text)

            inter, nr, no = multiset_overlap(ref, out)
            bi_inter, nbr, _ = multiset_overlap(ref_bi, ngrams(out, 2))
            out_sh = set(ngrams(out, K))
            ref_sh = ngrams(ref, K)
            sh_rec = sum(g in out_sh for g in ref_sh) / len(ref_sh)
            spans = lost_spans(ref, out_sh)
            t_line, t_contig, t_missing = title_scores(titles, text)

            ts = [t for t in timings if t["tool"] == tool and t["doc"] == doc]
            conv = [t["convert_s"] for t in ts]
            total = [t["init_s"] + t["convert_s"] for t in ts]
            rec, prec = inter / nr, inter / no
            row = {
                "tool": tool, "doc": doc, "ref_engine": ref_engine, "pages": n_pages, "runs": len(runs),
                "deterministic": len(set(hashes)) == 1, "distinct_outputs": len(set(hashes)),
                "convert_s_mean": statistics.mean(conv), "convert_s_std": statistics.stdev(conv) if len(conv) > 1 else 0.0,
                "total_s_mean": statistics.mean(total),
                "s_per_page": statistics.mean(conv) / n_pages,
                "word_recall": rec, "word_precision": prec, "word_f1": 2 * rec * prec / (rec + prec),
                "bigram_recall": bi_inter / nbr, "shingle8_recall": sh_rec,
                "longest_lost_span": spans[0][1] if spans else 0,
                "lost_spans_ge50": sum(1 for s in spans if s[1] >= 50),
                "toc_titles": len(titles), "title_line_recall": t_line, "title_contig_recall": t_contig,
            }
            rows.append(row)
            details[f"{tool}/{doc}"] = {
                "hashes": dict(zip(runs, hashes)),
                "top_lost_spans": [{"words": n, "text": " ".join(ref[s:s + min(n, 60)])} for s, n in spans[:10]],
                "titles_not_on_own_line": t_missing,
            }

    with open(os.path.join(OUT, "results.json"), "w", encoding="utf-8") as fh:
        json.dump({"rows": rows, "details": details}, fh, indent=2, ensure_ascii=False)
    with open(os.path.join(OUT, "results.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    # ---- aggregate per tool (token/title metrics micro-averaged by size) ----
    print(f"\n{'tool':<26}{'det.':>6}{'time(s)':>10}{'s/page':>8}{'wordR':>7}{'wordP':>7}"
          f"{'bigR':>7}{'8gR':>7}{'title-line':>11}{'title-any':>10}")
    agg = {}
    for tool in TOOLS:
        rs = [r for r in rows if r["tool"] == tool]
        if not rs:
            continue
        nt = sum(r["toc_titles"] for r in rs)
        agg[tool] = a = {
            "deterministic_all": all(r["deterministic"] for r in rs),
            "runs": min(r["runs"] for r in rs),
            "time_s": sum(r["convert_s_mean"] for r in rs),
            "s_per_page": sum(r["convert_s_mean"] for r in rs) / sum(r["pages"] for r in rs),
            "word_recall": statistics.mean(r["word_recall"] for r in rs),
            "word_precision": statistics.mean(r["word_precision"] for r in rs),
            "bigram_recall": statistics.mean(r["bigram_recall"] for r in rs),
            "shingle8_recall": statistics.mean(r["shingle8_recall"] for r in rs),
            "title_line_recall": sum(r["title_line_recall"] * r["toc_titles"] for r in rs) / nt,
            "title_contig_recall": sum(r["title_contig_recall"] * r["toc_titles"] for r in rs) / nt,
        }
        print(f"{LABEL[tool]:<26}{'yes' if a['deterministic_all'] else 'NO':>6}{a['time_s']:>10.1f}"
              f"{a['s_per_page']:>8.3f}{a['word_recall']:>7.3f}{a['word_precision']:>7.3f}"
              f"{a['bigram_recall']:>7.3f}{a['shingle8_recall']:>7.3f}"
              f"{a['title_line_recall']:>11.3f}{a['title_contig_recall']:>10.3f}")
    with open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(agg, fh, indent=2)

    # ---- LaTeX table, per document ----
    short = lambda d: (d.replace("i.s.eniso-iec", "ISO/IEC ").split("-")[0]
                       .replace("NIST.SP.800", "NIST SP 800-53").replace("NIST.CSWP.29", "NIST CSF 2.0"))
    lines = [r"\begin{tabular}{llrrrrrrc}", r"\hline",
             r"Document & Tool & Time (s) & Word R & Word P & 8-gram R & Title R & Det. \\", r"\hline"]
    for doc in docs:
        for r in (x for x in rows if x["doc"] == doc):
            lines.append(f"{short(doc)} & {LABEL[r['tool']]} & {r['convert_s_mean']:.1f}$\\pm${r['convert_s_std']:.1f} & "
                         f"{r['word_recall']:.3f} & {r['word_precision']:.3f} & {r['shingle8_recall']:.3f} & "
                         f"{r['title_line_recall']:.3f} & {'\\checkmark' if r['deterministic'] else '$\\times$'} \\\\")
        lines.append(r"\hline")
    lines.append(r"\end{tabular}")
    with open(os.path.join(OUT, "results_table.tex"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nWrote results.json, results.csv, summary.json, results_table.tex to {OUT}")


if __name__ == "__main__":
    main()
