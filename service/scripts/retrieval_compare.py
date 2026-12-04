"""Vector-only vs hybrid retrieval (Part H), per language, on the evaluation database.

    cd service && python -m scripts.retrieval_compare [--lang en|lt|es|all] [--database-url URL]

Each language's cases are Part A's 18 chat-path cases (retrieval_cases_<lang>.csv) plus Part H's 11
(retrieval_cases_hard_<lang>.csv: E21, the damaged-table ticket, and X01-X10, which hinge on an exact
term). Every query is embedded once and searched three ways:

  vector      pgvector cosine distance only
  hybrid      vector top 10 + full-text top 10 (the query's words ORed), reciprocal rank fusion
  hybrid_and  the same with websearch_to_tsquery's AND, as the build guide specified it

Then E21-summary: the classifier's stored summary of the damaged-table ticket, searched the same three
ways. That's what the ticket path embeds, and where the miss happened.

The decision rule was fixed before the first run (README, Part H): a hybrid variant wins only if its
article recall@3 is at least vector-only's in every language and higher in at least one. A tie keeps
vector-only. Writes eval/results/retrieval_compare_<lang>.csv. Needs OLLAMA_EMBED_MODEL=bge-m3.
Uses the evaluation database (scripts/eval_db.py), never the dev one, and loads the KB into it first.
"""

import argparse
import csv
import sys
import time

from app.config import get_settings
from app.db import connect
from app.kb import retrieve
from app.llm.embed import ollama_embedder
from app.pipeline.triage import KB_COLLECTION, TOP_K
from scripts import eval_db
from scripts.retrieval_parity import COLUMNS, EVAL, LANGS, metrics, pct, read_rows, result_row, titles

MODES = ("vector", "hybrid", "hybrid_and")
# The classifier's stored summary of the damaged-table ticket (README, known issues).
E21_SUMMARY = "Dining table damaged on arrival; wants replacement and additional chairs added."


def cases(lang: str) -> list[dict[str, str]]:
    return [*read_rows(EVAL / "data" / f"retrieval_cases_{lang}.csv"),
            *read_rows(EVAL / "data" / f"retrieval_cases_hard_{lang}.csv")]


def winners(recall: dict[str, dict[str, int]]) -> list[str]:
    """Hybrid variants that beat vector-only under the pre-registered rule; recall[mode][lang] is the
    number of expected articles found. Best total first; empty means vector-only stays."""
    won = [
        mode for mode in MODES[1:]
        if all(recall[mode][lang] >= recall["vector"][lang] for lang in recall["vector"])
        and any(recall[mode][lang] > recall["vector"][lang] for lang in recall["vector"])
    ]
    return sorted(won, key=lambda mode: -sum(recall[mode].values()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lang", choices=(*LANGS, "all"), default="all", help="cases to run (default: all)")
    parser.add_argument("--database-url", help=f"evaluation database (default: DATABASE_URL with database {eval_db.EVAL_DB})")
    args = parser.parse_args()

    settings = get_settings()
    model = settings.ollama_embed_model or ""
    if settings.ollama_url is None or not model.startswith("bge-m3"):
        sys.exit(f"Need OLLAMA_URL and OLLAMA_EMBED_MODEL=bge-m3 (it is {model!r})")
    url = eval_db.use_eval_database(args.database_url)

    embed = ollama_embedder(settings.ollama_url, model)
    embed(["retrieval compare warmup"])  # not timed
    langs = LANGS if args.lang == "all" else (args.lang,)
    table: list[tuple[str, str, tuple[int, int, int, int], tuple[int, int, int, int]]] = []
    recall: dict[str, dict[str, int]] = {mode: {} for mode in MODES}
    with connect(url) as conn:
        for lang in langs:
            rows: dict[str, list[dict[str, str]]] = {mode: [] for mode in MODES}
            print(f"\n{lang}:")
            for case in cases(lang):
                started = time.perf_counter()
                vector = embed([case["query"]])[0]
                embed_s = time.perf_counter() - started
                expected = titles(case["expected_titles"])
                line = []
                for mode in MODES:
                    started = time.perf_counter()
                    got = [t for t, _ in retrieve(conn, KB_COLLECTION, vector, TOP_K, query=case["query"], mode=mode)]
                    rows[mode].append(result_row(case["id"], expected, got, embed_s + time.perf_counter() - started))
                    line.append(f"{mode} {sum(t in got for t in expected)}/{len(expected)}")
                print(f"  {case['id']}: {', '.join(line)}")
            with (EVAL / "results" / f"retrieval_compare_{lang}.csv").open("w", newline="", encoding="utf-8") as out:
                writer = csv.DictWriter(out, fieldnames=["mode", *COLUMNS])
                writer.writeheader()
                for mode in MODES:
                    writer.writerows({"mode": mode, **row} for row in rows[mode])
            for mode in MODES:
                hard = [r for r in rows[mode] if r["id"].startswith("X")]
                table.append((lang, mode, metrics(rows[mode]), metrics(hard)))
                recall[mode][lang] = metrics(rows[mode])[2]

        print(f"\nE21-summary (ticket path), query: {E21_SUMMARY!r}")
        vector = embed([E21_SUMMARY])[0]
        for mode in MODES:
            got = [t for t, _ in retrieve(conn, KB_COLLECTION, vector, TOP_K, query=E21_SUMMARY, mode=mode)]
            print(f"  {mode}: {' | '.join(got)}  Warranty in top {TOP_K}: {'yes' if 'Warranty' in got else 'no'}")

    print(f"\n| Language | Mode | Ticket hit@{TOP_K} | **Article recall@{TOP_K}** | Exact-term cases (X01-X10) recall@{TOP_K} |")
    print("|---|---|---|---|---|")
    for lang, mode, (hits, n, matched, total), (_, _, x_matched, x_total) in table:
        print(f"| {lang} | {mode} | {pct(hits, n)} | **{pct(matched, total)}** | {pct(x_matched, x_total)} |")
    won = winners(recall)
    print(f"\nDecision: {won[0] + ' wins' if won else 'no hybrid variant wins; vector-only stays'} "
          f"(rule: recall@{TOP_K} >= vector-only in every language, > in at least one)")
    if len(langs) < len(LANGS):
        print("Only some languages were run: the decision needs all three.")
    print("Saved " + ", ".join(f"retrieval_compare_{lang}.csv" for lang in langs) + " in eval/results")


if __name__ == "__main__":
    main()
