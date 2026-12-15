"""scripts/label.py: only the three label columns change, every row is saved, and it resumes."""

import csv

import pytest

from scripts.label import label, show

COLUMNS = ["id", "lang", "question", "key_facts", "articles", "context", "answer", "my_grounded", "my_correct", "notes"]
ROWS = [
    {"id": "en01", "lang": "en", "question": "What does Taskwire do?", "key_facts": "automation",
     "articles": "About Taskwire", "context": "[About Taskwire] Line one.\n\n- a dash line\n=not a formula",
     "answer": "Taskwire builds automation.\n- second line", "my_grounded": "", "my_correct": "", "notes": ""},
    {"id": "lt01", "lang": "lt", "question": "Ką daro Taskwire?", "key_facts": "", "articles": "About Taskwire",
     "context": "[About Taskwire] Šešios paslaugos.", "answer": "Taskwire kuria automatizavimą, ąčęėįšųūž.",
     "my_grounded": "", "my_correct": "", "notes": ""},
    {"id": "es01", "lang": "es", "question": "¿Qué hacéis?", "key_facts": "", "articles": "Pricing",
     "context": "[Pricing] Sin precios.", "answer": "Automatización, señor.", "my_grounded": "", "my_correct": "",
     "notes": ""},
]


@pytest.fixture
def sheet(tmp_path):
    path = tmp_path / "answers_vX_labels.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(ROWS)
    return path


def read(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def answers(*replies):
    queue = list(replies)

    def ask(prompt):
        if not queue:
            raise AssertionError(f"asked more than expected: {prompt!r}")
        return queue.pop(0)
    return ask


def test_labels_are_written_and_nothing_else_changes(sheet):
    assert label(sheet, ask=answers("y", "y", "y", "n", "misses the second service", "yes", "no", "x")) == 3
    rows = read(sheet)
    assert [(r["my_grounded"], r["my_correct"], r["notes"]) for r in rows] == [
        ("yes", "yes", ""), ("yes", "no", "misses the second service"), ("yes", "no", "x")]
    for before, after in zip(ROWS, rows, strict=True):
        for column in COLUMNS[:7]:
            assert after[column] == before[column], column  # multi-line, "-" lines, UTF-8 kept as they were
    assert list(rows[0]) == COLUMNS


def test_it_saves_after_every_row_and_resumes(sheet, capsys):
    assert label(sheet, ask=answers("y", "y", "q")) == 1  # stops during the second row
    assert [r["my_grounded"] for r in read(sheet)] == ["yes", "", ""]
    assert label(sheet, ask=answers("n", "y", "wrong article", "y", "y")) == 2  # en01 isn't asked again
    assert [(r["id"], r["my_grounded"]) for r in read(sheet)] == [("en01", "yes"), ("lt01", "no"), ("es01", "yes")]
    assert not sheet.with_name(sheet.name + ".tmp").exists()


def test_ctrl_c_keeps_what_was_saved(sheet):
    def ask(prompt):
        raise KeyboardInterrupt
    assert label(sheet, ask=ask) == 0
    assert read(sheet)[0]["id"] == "en01"


def test_a_no_needs_a_note_and_bad_input_is_asked_again(sheet):
    label(sheet, ask=answers("maybe", "n", "n", "", "made up a price", "q"))
    assert (read(sheet)[0]["my_grounded"], read(sheet)[0]["notes"]) == ("no", "made up a price")


def test_the_row_shows_id_question_articles_and_answer_separately():
    text = show(ROWS[0], 1, 3)
    for part in ("en01", "--- QUESTION", "--- RETRIEVED ARTICLES", "--- ANSWER", "- a dash line", "[About Taskwire]"):
        assert part in text
    assert text.index("RETRIEVED ARTICLES") < text.index("--- ANSWER")
