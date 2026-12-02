#!/usr/bin/env python3
"""Evaluate top-k retrieval against the shipped knowledge base using local Ollama embeddings.

Usage (from the repo folder, with Ollama running and the embedding model pulled):
    python3 eval/run_retrieval_eval.py                                  # baseline: v3 summaries (ticket path)
    python3 eval/run_retrieval_eval.py --lang lt --model bge-m3:latest  # raw customer questions (chat path)

Without --lang the queries are the stored v3 classifier summaries, as before, and results go to
retrieval_results.csv. With --lang en|lt|es the queries are the raw customer messages in that
language (eval/data/retrieval_cases_<lang>.csv) and results go to retrieval_results_<model>_<lang>.csv.
"""
import argparse
import csv
import json
import math
import pathlib
import re
import statistics
import sys
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
DATA_DIR = HERE / "data"
RESULTS_DIR = HERE / "results"
OLLAMA_URL = "http://127.0.0.1:11434/api/embed"
MODEL = "nomic-embed-text:latest"
LANGS = ("en", "lt", "es")
# Task prefixes a model was trained with, as (query prefix, document prefix).
# Applied in the --lang comparison runs only; the baseline run stays as it was.
PREFIXES = {
    "nomic-embed-text": ("search_query: ", "search_document: "),
}
ARTICLE_PATTERN = re.compile(
    r"\{\s*title:\s*'((?:\\.|[^'\\])*)',\s*text:\s*'((?:\\.|[^'\\])*)'\s*\}",
    re.DOTALL,
)
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def decode_js_string(value):
    return re.sub(r"\\(['\\])", r"\1", value)


def parse_articles(code):
    start = code.find("const articles = [")
    end = code.find("\n];", start)
    if start < 0 or end < 0:
        raise ValueError("Could not find the article array in the KB loader workflow")

    array_text = code[start + len("const articles = ["):end]
    objects = re.findall(r"\{[^{}]*\}", array_text)
    articles = []
    for article in objects:
        match = ARTICLE_PATTERN.fullmatch(article)
        if match is None:
            raise ValueError("KB article format changed; update the retrieval evaluator parser")
        articles.append({
            "title": decode_js_string(match.group(1)),
            "text": decode_js_string(match.group(2)),
        })
    if not articles:
        raise ValueError("No KB articles found in the KB loader workflow")
    titles = [article["title"] for article in articles]
    if len(titles) != len(set(titles)):
        raise ValueError("KB article titles must be unique")
    return articles


def load_articles():
    workflow = json.loads((ROOT / "workflows/kb-loader.json").read_text(encoding="utf-8"))
    node = next((node for node in workflow["nodes"] if node.get("name") == "KB articles"), None)
    if node is None:
        raise ValueError("Could not find the KB articles node in workflows/kb-loader.json")
    return parse_articles(node["parameters"]["jsCode"])


def load_cases(articles):
    with (RESULTS_DIR / "results_v3.csv").open(newline="", encoding="utf-8") as handle:
        summaries = {row["id"]: row["summary"] for row in csv.DictReader(handle)}
    article_titles = {article["title"] for article in articles}
    cases = []
    with (DATA_DIR / "retrieval_cases.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            expected = [title.strip() for title in row["expected_titles"].split("|") if title.strip()]
            if not expected or not set(expected) <= article_titles:
                raise ValueError(f"{row['id']} has missing or unknown expected article titles")
            query = summaries.get(row["id"], "").strip()
            if not query:
                raise ValueError(f"No v3 classifier summary found for {row['id']}")
            cases.append({"id": row["id"], "query": query, "expected": expected})
    if not cases:
        raise ValueError("No retrieval cases found")
    return cases


def load_lang_cases(articles, lang):
    """Raw customer messages in one language, for the chat-path comparison."""
    if lang not in LANGS:
        raise ValueError(f"Unknown language {lang!r}; expected one of {', '.join(LANGS)}")
    article_titles = {article["title"] for article in articles}
    cases = []
    with (DATA_DIR / f"retrieval_cases_{lang}.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            expected = [title.strip() for title in row["expected_titles"].split("|") if title.strip()]
            if not expected or not set(expected) <= article_titles:
                raise ValueError(f"{row['id']} has missing or unknown expected article titles")
            query = row["query"].strip()
            if not query:
                raise ValueError(f"{row['id']} has no query in retrieval_cases_{lang}.csv")
            cases.append({"id": row["id"], "query": query, "expected": expected})
    if not cases:
        raise ValueError(f"No retrieval cases found for {lang}")
    return cases


def prefixes_for(model):
    """(query prefix, document prefix) for a model name such as 'nomic-embed-text:latest'."""
    return PREFIXES.get(model.split(":")[0], ("", ""))


def results_path(model, lang):
    if lang is None:
        return RESULTS_DIR / "retrieval_results.csv"
    slug = model.split(":")[0]
    return RESULTS_DIR / f"retrieval_results_{slug}_{lang}.csv"


def embed(texts, model=MODEL):
    request = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps({"model": model, "input": texts}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with OPENER.open(request, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))

    embeddings = data.get("embeddings")
    if not isinstance(embeddings, list) or len(embeddings) != len(texts):
        raise ValueError("Ollama returned an unexpected embedding response")
    if any(not isinstance(vector, list) or not vector for vector in embeddings):
        raise ValueError("Ollama returned an empty or invalid embedding")
    return embeddings


def cosine_similarity(left, right):
    if len(left) != len(right):
        raise ValueError("Embedding dimensions do not match")
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        raise ValueError("Ollama returned a zero-length embedding")
    return dot / (left_norm * right_norm)


def rank_articles(query_embedding, articles, article_embeddings, top_k):
    if len(articles) != len(article_embeddings):
        raise ValueError("Article and embedding counts do not match")
    scored = [
        (cosine_similarity(query_embedding, embedding), index, article["title"])
        for index, (article, embedding) in enumerate(zip(articles, article_embeddings))
    ]
    scored.sort(key=lambda result: (-result[0], result[1]))
    return [title for _, _, title in scored[:top_k]]


def evaluate(cases, articles, article_embeddings, top_k, model=MODEL, query_prefix=""):
    rows = []
    for case in cases:
        start = time.perf_counter()
        query_embedding = embed([query_prefix + case["query"]], model)[0]
        retrieved = rank_articles(query_embedding, articles, article_embeddings, top_k)
        matched = set(case["expected"]) & set(retrieved)
        rows.append({
            "id": case["id"],
            "expected_titles": " | ".join(case["expected"]),
            "retrieved_titles": " | ".join(retrieved),
            "matched_titles": " | ".join(title for title in case["expected"] if title in matched),
            "article_recall": f"{len(matched) / len(case['expected']):.3f}",
            "hit_at_k": bool(matched),
            "seconds": f"{time.perf_counter() - start:.2f}",
            "top_k": top_k,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--top-k", type=int, default=3, help="number of articles to retrieve (default: 3)")
    parser.add_argument("--model", default=MODEL, help=f"Ollama embedding model (default: {MODEL})")
    parser.add_argument("--lang", choices=LANGS,
                        help="query with raw customer messages in this language instead of v3 summaries")
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be at least 1")

    query_prefix, document_prefix = prefixes_for(args.model) if args.lang else ("", "")
    try:
        articles = load_articles()
        cases = load_lang_cases(articles, args.lang) if args.lang else load_cases(articles)
        print(f"Warming up {args.model} (not timed)...")
        embed(["retrieval evaluation warmup"], args.model)
        article_embeddings = embed([document_prefix + article["text"] for article in articles], args.model)
        rows = evaluate(cases, articles, article_embeddings, args.top_k, args.model, query_prefix)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        sys.exit(f"Retrieval evaluation failed: {error}")

    ticket_hits = sum(row["hit_at_k"] for row in rows)
    matched_articles = sum(
        len(row["matched_titles"].split(" | ")) if row["matched_titles"] else 0
        for row in rows
    )
    expected_articles = sum(len(row["expected_titles"].split(" | ")) for row in rows)
    times = [float(row["seconds"]) for row in rows]

    output = results_path(args.model, args.lang)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    queries = f"raw messages ({args.lang})" if args.lang else "v3 summaries"
    print(f"Model: {args.model} · queries: {queries} · prefixes: {'yes' if query_prefix else 'no'}")
    print(f"Ticket hit@{args.top_k}: {ticket_hits}/{len(rows)} ({round(100 * ticket_hits / len(rows))}%)")
    print(f"Article recall@{args.top_k}: {matched_articles}/{expected_articles} "
          f"({round(100 * matched_articles / expected_articles)}%)")
    print(f"Query latency: median {statistics.median(times):.2f} s · worst {max(times):.2f} s")
    print(f"Saved {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
