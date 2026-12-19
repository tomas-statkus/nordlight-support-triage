"""app/pipeline/quoted.py: quoted history and signatures cut, the customer's new text kept. Fictional mail."""

import pytest

from app.pipeline.quoted import strip_quoted

NEW = "Hi, the lamp from my order arrived with a cracked shade. Can I get a replacement?"

QUOTES = {
    "gmail_en": "On Mon, 14 Dec 2026 at 10:02, Nordlight Home support <support@example.com> wrote:\n> Thank you for your order.",
    "gmail_en_wrapped": "On Mon, 14 Dec 2026 at 10:02, Nordlight Home support <support@example.com>\nwrote:\n> Thank you.",
    "gmail_lt": "2026-12-14, pr, 10:02 Nordlight Home <support@example.com> rašė:\n> Dėkojame už užsakymą.",
    "gmail_lt_folded": "2026-12-14 10:02 Nordlight Home <support@example.com> rase:\n> Dekojame.",
    "gmail_es": "El lun, 14 dic 2026 a las 10:02, Nordlight Home (<support@example.com>) escribió:\n> Gracias por su pedido.",
    "apple_en": "On 14 Dec 2026, at 10:02, Nordlight Home <support@example.com> wrote:\n\n> Thank you for your order.",
    "apple_es": "El 14 dic 2026, a las 10:02, Nordlight Home <support@example.com> escribió:\n\n> Gracias.",
    "outlook_en": "________________________________\nFrom: Nordlight Home <support@example.com>\nSent: Monday, December 14, 2026 10:02\n"
                  "To: Ana Testaitė <ana@example.lt>\nSubject: Your order\n\nThank you for your order.",
    "outlook_lt": "Nuo: Nordlight Home <support@example.com>\nIšsiųsta: 2026 m. gruodžio 14 d. 10:02\nKam: ana@example.lt\n\nDėkojame.",
    "outlook_es": "De: Nordlight Home <support@example.com>\nEnviado: lunes, 14 de diciembre de 2026 10:02\nPara: ana@example.es\n\nGracias.",
    "outlook_original": "-----Original Message-----\nFrom: support@example.com\nThank you for your order.",
    "outlook_original_es": "-----Mensaje original-----\nDe: support@example.com\nGracias.",
}


@pytest.mark.parametrize("client", sorted(QUOTES))
def test_the_quoted_history_is_cut_and_the_new_text_kept(client):
    result = strip_quoted(f"{NEW}\n\n{QUOTES[client]}")
    assert result.text == NEW
    assert "quote" in result.removed


@pytest.mark.parametrize(("signature", "kind"), [
    ("-- \nAna Testaitė\n+370 600 00000", "signature"),
    ("--\nAna Testaitė", "signature"),
    ("Sent from my iPhone", "footer"),
    ("Išsiųsta iš mano iPhone", "footer"),
    ("Enviado desde mi iPhone", "footer"),
    ("Get Outlook for Android", "footer"),
])
def test_signatures_and_phone_footers_are_cut(signature, kind):
    result = strip_quoted(f"{NEW}\n\n{signature}")
    assert result.text == NEW and result.removed == (kind,)


def test_inline_quoted_lines_are_dropped():
    result = strip_quoted(f"> Your parcel left our warehouse.\n{NEW}\n> Kind regards")
    assert result.text == NEW and result.removed == ("quoted_lines",)


def test_text_without_a_quote_is_returned_unchanged():
    message = "Hello,\n\nI wrote: the chair has a missing screw. On Monday I'll be at home.\n\nThanks"
    assert strip_quoted(message).text == message and strip_quoted(message).removed == ()


def test_ordinary_lines_that_look_like_headers_stay():
    message = "From: the warehouse, I think. Sent: yesterday?\nDe: what I read, it was shipped. Para: my office."
    assert strip_quoted(message).removed == ()


def test_a_forward_is_kept_whole():
    """What was forwarded is usually the question."""
    message = "See below, please help.\n\n---------- Forwarded message ---------\nFrom: courier@example.com\nDate: 14 Dec\n\nParcel damaged."
    assert "Parcel damaged." in strip_quoted(message).text


def test_nothing_but_a_quote_keeps_the_full_text():
    message = "On Mon, 14 Dec 2026 at 10:02, Nordlight Home <support@example.com> wrote:\n> Thank you."
    assert strip_quoted(message).text == message and strip_quoted(message).removed == ()
