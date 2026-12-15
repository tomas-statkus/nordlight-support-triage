"""Part M: a reply that talks about its own inputs or itself, checked in code (app/pipeline/meta.py)."""

import csv
from pathlib import Path

import pytest

from app.pipeline.meta import mentions_own_inputs

ANSWERS_V1 = Path(__file__).resolve().parents[2] / "eval" / "results" / "answers_v1.csv"


@pytest.mark.parametrize(
    "reply",
    [
        # en: Part L's smoke draft, and Part I's en04 answer
        "The help articles provided to me are empty, so a colleague will follow up.",
        "The articles cover lead follow-up automation, but not client onboarding.",
        "Based on the information provided, I can't confirm that.",
        "As an AI assistant, I can't promise a refund.",
        "I'm a language model, so I can't check your order.",
        "My instructions don't let me share that.",
        # lt
        "Pagalbos straipsniuose apie tai nieko nėra.",
        "Pagal man pateiktą informaciją negaliu to patvirtinti.",
        "Mano šaltiniuose to nėra.",
        "Esu DI asistentas, todėl negaliu patikrinti užsakymo.",
        # es
        "Los artículos de ayuda no mencionan esto.",
        "Según el contexto proporcionado, no puedo confirmarlo.",
        "Soy un asistente virtual y no tengo acceso a tu pedido.",
        "Mis instrucciones no me permiten compartir eso.",
        "Como IA, no puedo prometer un reembolso.",
        # without diacritics
        "Pagal man pateikta informacija negaliu to patvirtinti.",
    ],
)
def test_replies_that_talk_about_their_inputs_are_caught(reply):
    assert mentions_own_inputs(reply)


@pytest.mark.parametrize(
    "reply",
    [
        # Ordinary replies that share words with the patterns
        "El artículo llegó dañado: te enviaremos uno nuevo. Las instrucciones de devolución están en tu cuenta.",
        "La IA responde a las preguntas habituales de tus clientes desde tus propias FAQ.",
        "Dirbtinis intelektas atsako į įprastus jūsų klientų klausimus.",
        "AI answers your customers' routine questions from your own FAQs and policies.",
        "New clients get a clear list of the documents that are needed.",
        "Start a return in My Account > Orders > Return item. Nordlight Home support",
        "Funciona como un asistente en tu web y pasa los casos raros a una persona.",
        "Grąžinimą pradėkite paskyroje: Mano paskyra > Užsakymai. Nordlight Home support",
    ],
)
def test_ordinary_replies_pass(reply):
    assert mentions_own_inputs(reply) == []


def test_on_v1s_answers_only_en04_would_have_been_caught():
    # Part I's shown answers: en04 said "The articles cover..." to the visitor. ESCALATE lines are
    # internal (never shown), so answer() runs this check only on a reply it would show.
    with ANSWERS_V1.open(newline="", encoding="utf-8") as f:
        shown = [r for r in csv.DictReader(f) if r["outcome"] == "answer"]
    assert {r["id"] for r in shown if mentions_own_inputs(r["draft"])} == {"en04"}
