import csv
from pathlib import Path

import pytest

from app.llm.prompts import draft_user_message
from app.pipeline.language import detect_language

TICKETS = Path(__file__).resolve().parents[2] / "eval" / "data" / "tickets.csv"
LITHUANIAN = {"E02", "E09", "E16"}  # the evaluation's Lithuanian tickets; the other 17 are English


def eval_tickets():
    with TICKETS.open(newline="", encoding="utf-8") as f:
        return [(row["id"], row["message"]) for row in csv.DictReader(f)]


@pytest.mark.parametrize(("ticket_id", "message"), eval_tickets())
def test_the_evaluation_tickets_languages(ticket_id, message):
    assert detect_language(message) == ("lt" if ticket_id in LITHUANIAN else "en")


def test_spanish():
    # Fictional; the evaluation set has no Spanish ticket yet.
    assert detect_language("Hola, compré una lámpara la semana pasada y llegó rota. ¿Puedo cambiarla?") == "es"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Where is my parcel?", "en"),
        ("Thanks!", "en"),
        ("Kur mano siuntinys?", "lt"),
        ("Ačiū", "lt"),
        ("¿Dónde está mi pedido?", "es"),
        ("Gracias", "es"),
    ],
)
def test_short_messages(text, expected):
    assert len(text.split()) < 5  # Part F: under five words; keep these short
    assert detect_language(text) == expected


@pytest.mark.parametrize("text", ["", "12345"])
def test_no_language_gives_none(text):
    assert detect_language(text) is None


def test_the_detected_language_reaches_the_draft_message():
    assert draft_user_message("ctx", None, "Labas", "lt").endswith("\n\nREPLY LANGUAGE: Lithuanian")
    assert "REPLY LANGUAGE" not in draft_user_message("ctx", None, "Labas", None)
