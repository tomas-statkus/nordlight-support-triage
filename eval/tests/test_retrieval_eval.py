import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard import page, retrieval_metrics
from run_retrieval_eval import (
    LANGS,
    load_articles,
    load_cases,
    load_lang_cases,
    parse_articles,
    prefixes_for,
    rank_articles,
    results_path,
)


class RetrievalEvaluationTests(unittest.TestCase):
    def test_parse_articles_reads_kb_code_and_unescapes_quotes(self):
        code = """const articles = [
  { title: 'Returns', text: 'Customer\\'s item can be returned.' },
];
return articles;"""

        self.assertEqual(
            parse_articles(code),
            [{"title": "Returns", "text": "Customer's item can be returned."}],
        )

    def test_cases_use_shipped_kb_and_v3_summaries(self):
        articles = load_articles()

        self.assertEqual(len(load_cases(articles)), 18)

    def test_each_language_has_the_same_18_cases_and_expected_articles(self):
        articles = load_articles()
        baseline = {case["id"]: case["expected"] for case in load_cases(articles)}

        for lang in LANGS:
            with self.subTest(lang=lang):
                cases = load_lang_cases(articles, lang)
                self.assertEqual({case["id"]: case["expected"] for case in cases}, baseline)
                self.assertTrue(all(case["query"] for case in cases))

    def test_lithuanian_originals_are_kept_verbatim(self):
        cases = {case["id"]: case["query"] for case in load_lang_cases(load_articles(), "lt")}

        self.assertTrue(cases["E02"].startswith("Laba diena, prieš 10 dienų pirkau kilimėlį"))

    def test_unknown_language_is_rejected(self):
        with self.assertRaises(ValueError):
            load_lang_cases(load_articles(), "de")

    def test_nomic_gets_task_prefixes_and_bge_m3_gets_none(self):
        self.assertEqual(prefixes_for("nomic-embed-text:latest"), ("search_query: ", "search_document: "))
        self.assertEqual(prefixes_for("bge-m3:latest"), ("", ""))

    def test_baseline_keeps_dashboard_file_and_comparison_runs_get_their_own(self):
        self.assertEqual(results_path("nomic-embed-text:latest", None).name, "retrieval_results.csv")
        self.assertEqual(results_path("bge-m3:latest", "lt").name, "retrieval_results_bge-m3_lt.csv")

    def test_rank_articles_returns_top_k_by_cosine_similarity(self):
        articles = [{"title": "Returns"}, {"title": "Delivery"}, {"title": "Warranty"}]
        embeddings = [[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]]

        self.assertEqual(rank_articles([0.9, 0.1], articles, embeddings, 2), ["Returns", "Delivery"])

    def test_retrieval_metrics_count_ticket_hits_and_article_recall(self):
        rows = [
            {
                "expected_titles": "Returns | Delivery",
                "retrieved_titles": "Returns | Warranty",
                "seconds": "1.2",
                "top_k": "3",
            },
            {
                "expected_titles": "Warranty",
                "retrieved_titles": "Warranty | Delivery",
                "seconds": "2.2",
                "top_k": "3",
            },
        ]

        self.assertEqual(
            retrieval_metrics(rows),
            {
                "hit_count": 2,
                "ticket_count": 2,
                "hit_pct": 100,
                "matched_articles": 2,
                "expected_articles": 3,
                "recall_pct": 67,
                "median_seconds": 1.7,
                "top_k": "3",
            },
        )

    def test_retrieval_metrics_empty_results_are_not_reported_as_zero_score(self):
        self.assertIsNone(retrieval_metrics([]))

    def test_dashboard_shows_retrieval_metrics_and_local_mirror_caveat(self):
        rows = [{
            "expected_titles": "Returns",
            "retrieved_titles": "Returns | Delivery",
            "seconds": "0.02",
            "top_k": "3",
            "id": "E01",
        }]

        rendered = page("v3", [], rows)

        self.assertIn("Ticket hit@3", rendered)
        self.assertIn("Median query latency", rendered)
        self.assertIn("not a measurement of n8n's live store", rendered)


if __name__ == "__main__":
    unittest.main()
