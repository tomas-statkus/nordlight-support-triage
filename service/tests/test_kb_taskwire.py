"""kb/taskwire (Part I): written only from docs/taskwire-site-copy.md, and never a price."""

import re
from pathlib import Path

import pytest

from app.kb import CHUNK_SIZE, read_collection
from app.pipeline import guard
from app.pipeline.answer import states_price

SOURCE = Path(__file__).resolve().parents[2] / "docs" / "taskwire-site-copy.md"
ARTICLES = read_collection("taskwire")


def test_the_collection_has_8_to_13_articles_each_one_chunk():
    # 13 since "What Taskwire doesn't do" (18 Dec 2026, smoke test: an SEO email had no article to answer from).
    assert 8 <= len(ARTICLES) <= 13
    assert all(len(a.body) <= CHUNK_SIZE for a in ARTICLES)


@pytest.mark.parametrize("article", ARTICLES, ids=lambda a: a.source)
def test_every_number_is_in_the_source(article):
    source_numbers = set(re.findall(r"\d+", SOURCE.read_text(encoding="utf-8")))
    assert set(re.findall(r"\d+", article.title + article.body)) <= source_numbers


@pytest.mark.parametrize("article", ARTICLES, ids=lambda a: a.source)
def test_no_article_states_a_price(article):
    assert not states_price(article.body)
    assert not re.search(r"€|\$|£|\b(EUR|USD|GBP)\b", article.body)


@pytest.mark.parametrize("article", ARTICLES, ids=lambda a: a.source)
def test_the_guard_finds_nothing_in_an_article(article):
    # Articles are in every cloud call's context: a hit here would block every Taskwire answer.
    assert guard.find_leaks(f"[{article.title}] {article.body}", "", "") == []
