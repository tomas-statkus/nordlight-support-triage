"""The slim embed image (Part L) against stock Ollama: same vectors for every KB chunk.

    cd service && python -m scripts.embed_parity --reference URL --candidate URL [--min-cosine 0.9999]

Embeds every chunk the service would store (chunk_article over kb/nordlight and kb/taskwire) with
bge-m3 on both servers and prints the lowest cosine similarity. Exits 1 if any chunk is below
--min-cosine. embed-check.yml runs it with CI's stock ollama/ollama as the reference, then
retrieval_parity against the candidate as the gate.
"""

import argparse
import math
import sys

from app.kb import chunk_article, read_collection
from app.llm.embed import ollama_embedder

COLLECTIONS = ("nordlight", "taskwire")
MODEL = "bge-m3"
BATCH = 16


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def chunks() -> list[tuple[str, str]]:
    """(label, text) for every chunk of every article, in a stable order."""
    out = []
    for collection in COLLECTIONS:
        for article in read_collection(collection):
            for i, text in enumerate(chunk_article(article)):
                out.append((f"{collection}/{article.title} #{i}", text))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--reference", required=True, help="Ollama URL of the stock image")
    parser.add_argument("--candidate", required=True, help="Ollama URL of the slim image")
    parser.add_argument("--min-cosine", type=float, default=0.9999)
    args = parser.parse_args()

    reference, candidate = ollama_embedder(args.reference, MODEL), ollama_embedder(args.candidate, MODEL)
    items = chunks()
    scores = []
    for start in range(0, len(items), BATCH):
        texts = [text for _, text in items[start:start + BATCH]]
        scores += [cosine(a, b) for a, b in zip(reference(texts), candidate(texts), strict=True)]

    low = sorted(zip(scores, (label for label, _ in items), strict=True))[:3]
    print(f"{len(scores)} chunks; lowest cosine {low[0][0]:.6f}")
    for score, label in low:
        print(f"  {score:.6f}  {label}")
    below = [s for s in scores if s < args.min_cosine]
    if below:
        print(f"{len(below)} chunks below {args.min_cosine}")
    sys.exit(1 if below else 0)


if __name__ == "__main__":
    main()
