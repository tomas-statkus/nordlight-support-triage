"""Retrieval through the service against Part A (Parts C, G and H): for each language's chat-path
cases, Postgres (bge-m3, the service's retrieval mode) must find at least as many expected articles as
Part A's in-memory evaluation.

    cd service && python -m scripts.retrieval_parity [--lang en|lt|es|all] [--database-url URL]

Compares with eval/results/retrieval_results_bge-m3_<lang>.csv (the same model, so a difference is the
rewrite, not the model; retrieval_results.csv is nomic-embed-text on v3 summaries and stays the
dashboard's baseline). OLLAMA_EMBED_MODEL must be bge-m3. Uses the evaluation database
(scripts/eval_db.py, `nordlight_eval` by default) and loads the KB into it first.

Writes eval/results/retrieval_results_service_<lang>.csv in Part A's format and prints hit@3 and
article recall@3 per language next to Part A's, and every case whose ordered top 3 differs.

Until Part H it exited 1 on any difference: the service had to reproduce Part A exactly. Part H embeds
chunks that start with the article's title (and may search hybrid), so the order is allowed to change;
it now exits 1 only if article recall@3 drops in a language.
"""

import argparse
import csv
import sys
import time
from pathlib import Path

from app.config import get_settings
from app.db import connect
from app.kb import RETRIEVAL_MODE, retrieve
from app.llm.embed import ollama_embedder
from app.pipeline.triage import KB_COLLECTION, TOP_K
from scripts import eval_db

EVAL = Path(__file__).resolve().parents[2] / "eval"
LANGS = ("en", "lt", "es")
COLUMNS = ["id", "expected_titles", "retrieved_titles", "matched_titles", "article_recall", "hit_at_k", "seconds", "top_k"]


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def titles(value: str) -> list[str]:
    return [t.strip() for t in value.split("|") if t.strip()]


def result_row(case_id: str, expected: list[str], retrieved: list[str], seconds: float) -> dict[str, str]:
    """One row in run_retrieval_eval.py's format."""
    matched = [t for t in expected if t in retrieved]
    return {
        "id": case_id,
        "expected_titles": " | ".join(expected),
        "retrieved_titles": " | ".join(retrieved),
        "matched_titles": " | ".join(matched),
        "article_recall": f"{len(matched) / len(expected):.3f}",
        "hit_at_k": str(bool(matched)),
        "seconds": f"{seconds:.2f}",
        "top_k": str(len(retrieved)),
    }


def metrics(rows: list[dict[str, str]]) -> tuple[int, int, int, int]:
    """(hits, cases, matched articles, expected articles): ticket hit@k and article recall@k."""
    hits = matched = expected = 0
    for row in rows:
        want, got = set(titles(row["expected_titles"])), set(titles(row["retrieved_titles"]))
        hits += bool(want & got)
        matched += len(want & got)
        expected += len(want)
    return hits, len(rows), matched, expected


def pct(n: int, total: int) -> str:
    return f"{n}/{total} ({round(100 * n / total)}%)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lang", choices=(*LANGS, "all"), default="all", help="cases to run (default: all)")
    parser.add_argument("--database-url", help=f"evaluation database (default: DATABASE_URL with database {eval_db.EVAL_DB})")
    args = parser.parse_args()

    settings = get_settings()
    model = settings.ollama_embed_model or ""
    if settings.ollama_url is None or not model.startswith("bge-m3"):
        sys.exit(f"Need OLLAMA_URL and OLLAMA_EMBED_MODEL=bge-m3 (it is {model!r}); Part A's results are bge-m3's")
    url = eval_db.use_eval_database(args.database_url)

    embed = ollama_embedder(settings.ollama_url, model)
    embed(["retrieval parity warmup"])  # not timed
    mismatches, summary = 0, []
    with connect(url) as conn:
        for lang in LANGS if args.lang == "all" else (args.lang,):
            cases = {row["id"]: row for row in read_rows(EVAL / "data" / f"retrieval_cases_{lang}.csv")}
            part_a = read_rows(EVAL / "results" / f"retrieval_results_bge-m3_{lang}.csv")
            rows = []
            print(f"\n{lang}:")
            for want in part_a:
                started = time.perf_counter()
                vector = embed([cases[want["id"]]["query"]])[0]
                query = cases[want["id"]]["query"]
                got = [title for title, _ in retrieve(conn, KB_COLLECTION, vector, k=TOP_K, query=query)]
                rows.append(result_row(want["id"], titles(cases[want["id"]]["expected_titles"]), got,
                                       time.perf_counter() - started))
                same = got == titles(want["retrieved_titles"])
                mismatches += not same
                print(f"  {want['id']} {'same' if same else 'DIFFERENT'}: {' | '.join(got)}")
                if not same:
                    print(f"      Part A: {want['retrieved_titles']}")
            out = EVAL / "results" / f"retrieval_results_service_{lang}.csv"
            with out.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=COLUMNS)
                writer.writeheader()
                writer.writerows(rows)
            summary.append((lang, metrics(part_a), metrics(rows)))

    print(f"\n| Language | Part A hit@{TOP_K} | Service hit@{TOP_K} | Part A recall@{TOP_K} | Service recall@{TOP_K} |")
    print("|---|---|---|---|---|")
    for lang, (a_hits, n, a_matched, total), (s_hits, _, s_matched, _) in summary:
        print(f"| {lang} | {pct(a_hits, n)} | {pct(s_hits, n)} | {pct(a_matched, total)} | {pct(s_matched, total)} |")
    cases_run = sum(n for _, (_, n, _, _), _ in summary)
    print(f"\n{cases_run - mismatches}/{cases_run} cases have the same ordered top {TOP_K} as Part A "
          f"(retrieval mode: {RETRIEVAL_MODE})")
    print("Saved " + ", ".join(f"retrieval_results_service_{lang}.csv" for lang, _, _ in summary) + " in eval/results")
    dropped = [lang for lang, (_, _, a_matched, _), (_, _, s_matched, _) in summary if s_matched < a_matched]
    if dropped:
        print(f"Article recall@{TOP_K} dropped below Part A in: {', '.join(dropped)}")
    sys.exit(1 if dropped else 0)


if __name__ == "__main__":
    main()
