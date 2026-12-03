"""Part C's acceptance check: Postgres retrieval gives the same ordered top 3 as the Part A
in-memory evaluation, for all 18 English chat-path cases.

    cd service && python -m scripts.retrieval_parity

Compares against eval/results/retrieval_results_bge-m3_en.csv, so OLLAMA_EMBED_MODEL must be
bge-m3 and the nordlight collection must be loaded (python -m scripts.load_kb). Exits 1 on a mismatch.
"""

import csv
import sys
from pathlib import Path

from app.config import get_settings
from app.db import connect
from app.kb import retrieve
from app.llm.embed import ollama_embedder

EVAL = Path(__file__).resolve().parents[2] / "eval"
CASES = EVAL / "data" / "retrieval_cases_en.csv"
EXPECTED = EVAL / "results" / "retrieval_results_bge-m3_en.csv"


def read_csv(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["id"]: row for row in csv.DictReader(handle)}


def main() -> None:
    settings = get_settings()
    if settings.database_url is None or settings.ollama_url is None:
        sys.exit("Not set: DATABASE_URL or OLLAMA_URL")
    model = settings.ollama_embed_model or ""
    if not model.startswith("bge-m3"):
        sys.exit(f"OLLAMA_EMBED_MODEL is {model!r}; the expected results are bge-m3's")

    cases, expected = read_csv(CASES), read_csv(EXPECTED)
    embed = ollama_embedder(settings.ollama_url, model)
    vectors = embed([cases[case_id]["query"] for case_id in expected])
    mismatches = 0
    with connect(settings.database_url.get_secret_value()) as conn:
        for (case_id, row), vector in zip(expected.items(), vectors, strict=True):
            want = row["retrieved_titles"].split(" | ")
            got = retrieve(conn, "nordlight", vector, k=len(want))
            same = [title for title, _ in got] == want
            mismatches += not same
            detail = ", ".join(f"{title} ({1 - distance:.4f})" for title, distance in got)
            print(f"{case_id} {'same' if same else 'DIFFERENT'}: {detail}")
            if not same:
                print(f"    expected: {' | '.join(want)}")
    print(f"{len(expected) - mismatches}/{len(expected)} cases have the same ordered top 3")
    sys.exit(1 if mismatches else 0)


if __name__ == "__main__":
    main()
