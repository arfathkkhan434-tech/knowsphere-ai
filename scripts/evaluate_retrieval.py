"""Offline retrieval evaluation on the synthetic sample documents.

Compares chunking configurations using the configured embedding model, without a
database. Reports top-1 document accuracy, the weakest correct score, and the
strongest score for off-topic questions (to choose RETRIEVAL_MIN_SCORE).

    python scripts/evaluate_retrieval.py --configs 1000:150 600:100 400:60
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import numpy as np  # noqa: E402

from app.document_processing.chunking import chunk_pages  # noqa: E402
from app.document_processing.cleaning import clean_text  # noqa: E402
from app.document_processing.extractors import PageText, extract  # noqa: E402
from app.rag.embeddings import get_embedder  # noqa: E402

SAMPLES = ROOT / "sample_documents"
EVAL = [  # (question, expected file stem)
    ("What is the company's annual leave policy?", "Leave_Policy"),
    ("How many sick days do I get?", "Leave_Policy"),
    ("How many weeks of parental leave do primary caregivers get?", "Leave_Policy"),
    ("Can I work from abroad?", "Work_From_Home_Policy"),
    ("What is the home office stipend?", "Work_From_Home_Policy"),
    ("Which days do I need to be in the office?", "Work_From_Home_Policy"),
    ("How long must passwords be?", "Information_Security_Policy"),
    ("What should I do if I lose my laptop?", "IT_Acceptable_Use_Policy|Information_Security_Policy"),
    ("Can I install software on my laptop?", "IT_Acceptable_Use_Policy"),
    ("Can I use ChatGPT with customer data?", "IT_Acceptable_Use_Policy"),
    ("Does the company match retirement contributions?", "Employee_Benefits"),
    ("Is dental insurance covered?", "Employee_Benefits"),
    ("When is the office closed in Bengaluru for Diwali?", "Public_Holidays_2026"),
    ("What is the learning budget?", "Employee_Handbook"),
    ("How long is the probation period?", "Employee_Handbook"),
    ("What is the gift limit from suppliers?", "Employee_Handbook"),
    ("What are the company values?", "Company_Overview"),
    ("Where is the headquarters?", "Company_Overview"),
]
OFF_TOPIC = ["Recipe for chocolate cake", "Who won the 2022 football world cup?",
             "What is the parking policy for visitors?", "How do I renew my passport?"]


def load_pages() -> dict[str, list[PageText]]:
    out = {}
    for path in sorted(SAMPLES.rglob("*")):
        if path.suffix.lower() in {".pdf", ".docx", ".md", ".txt", ".csv"}:
            pages = extract(path.read_bytes(), path.suffix.lower())
            out[path.stem] = [PageText(p.page_number, clean_text(p.text)) for p in pages if p.text.strip()]
    return out


def evaluate(size: int, overlap: int, docs: dict, embedder) -> dict:
    texts, owners = [], []
    for stem, pages in docs.items():
        title = stem.replace("_", " ")
        for c in chunk_pages(pages, size, overlap):
            texts.append(f"{title}\n{c.text}")
            owners.append(stem)
    m = np.array(embedder.embed_documents(texts))
    hits, correct_scores, misses = 0, [], []
    for q, expected in EVAL:
        s = m @ np.array(embedder.embed_query(q))
        best = int(s.argmax())
        if owners[best] in expected.split("|"):
            hits += 1
            correct_scores.append(float(s[best]))
        else:
            misses.append(f"{q} -> {owners[best]} ({s[best]:.2f})")
    off = [float((m @ np.array(embedder.embed_query(q))).max()) for q in OFF_TOPIC]
    return {"chunks": len(texts), "top1": hits / len(EVAL), "min_correct": min(correct_scores),
            "p10_correct": float(np.percentile(correct_scores, 10)), "max_off_topic": max(off), "misses": misses}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="+", default=["1000:150", "700:100", "500:80"])
    args = ap.parse_args()
    docs, embedder = load_pages(), get_embedder()
    print(f"Embedding model: {embedder.name}\n")
    print(f"{'config':<10}{'chunks':>7}{'top-1':>8}{'min ok':>9}{'p10 ok':>9}{'max off':>9}")
    for cfg in args.configs:
        size, overlap = map(int, cfg.split(":"))
        r = evaluate(size, overlap, docs, embedder)
        print(f"{cfg:<10}{r['chunks']:>7}{r['top1']:>8.0%}{r['min_correct']:>9.3f}{r['p10_correct']:>9.3f}"
              f"{r['max_off_topic']:>9.3f}")
        for m in r["misses"]:
            print(f"    miss: {m}")


if __name__ == "__main__":
    main()
