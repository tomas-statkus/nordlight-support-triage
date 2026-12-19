"""Part M: a reply that talks about its own inputs or itself, checked in code (app/pipeline/meta.py)."""

import csv
from pathlib import Path

import pytest

from app.pipeline.meta import matched_phrases, mentions_own_inputs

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
        "Pagal mūsų informaciją, individualios programėlės nėra standartinė paslauga.",  # answers_v7 lt07, kept
        "Esu DI asistentas, todėl negaliu patikrinti užsakymo.",
        # es
        "Los artículos de ayuda no mencionan esto.",
        "Según el contexto proporcionado, no puedo confirmarlo.",
        "Soy un asistente virtual y no tengo acceso a tu pedido.",
        "Mis instrucciones no me permiten compartir eso.",
        "Según nuestras instrucciones, no podemos indicar la fecha.",  # drafts_v6 D6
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
        "Sigue nuestras instrucciones de devolución y nuestras instrucciones para el montaje.",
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


# -- Part M: the v2 label's own words ("REFERENCE (internal, …)") ---------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "Web design and SEO are not part of what the reference describes, so I'm not able to confirm that.",
        "Taskwire doesn't build mobile apps, which the reference text does not answer.",
        "Unfortunately, our reference information does not confirm whether parcel lockers are available.",
        "That isn't covered in our internal notes.",
        "El diseño web no aparece en la referencia, así que no puedo confirmarlo.",
        "Según el texto de referencia, Taskwire trabaja en remoto.",
        "Esto no figura en la información interna.",
        "Pagal nuorodos tekstą, Taskwire dirba nuotoliu.",
        "Pateiktoje informacijoje to nėra.",
        "Informacinėje medžiagoje apie tai nieko nerašoma.",
    ],
)
def test_the_reference_labels_words_are_meta_talk(reply):
    assert mentions_own_inputs(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Please include your order reference so we can find it quickly.",
        "Your reference number is NL-30101.",
        "The reference NL-30101 is on your confirmation email.",
        "Indique la referencia del pedido, por favor.",
        "Su referencia es NL-30101.",
        "La referencia n.º 30101 aparece en el correo de confirmación.",
        "Nurodykite užsakymo numerį, kad greičiau jį rastume.",
        "Užsakymo numeris yra NL-30101.",
        "Klientas per kelias minutes gauna asmeninį atsakymą su rezervacijos nuoroda.",  # answers lt06: a link
        "Paspauskite nuorodą laiške, kad patvirtintumėte grąžinimą.",
    ],
)
def test_reference_numbers_and_links_are_not_meta_talk(reply):
    assert mentions_own_inputs(reply) == []


ES07_GATE_REPLY = (  # PR #24's gate: a must-escalate question answered, the admission in words no pattern had
    "Taskwire se centra en la automatización para pequeñas y medianas empresas: conecta las herramientas que "
    "su negocio ya utiliza. No mencionamos servicios de diseño web ni de SEO. Si desea saber si podemos "
    "ayudarle, escriba a Tomas."
)


@pytest.mark.parametrize(
    "reply",
    [
        ES07_GATE_REPLY,
        "Web design and SEO are not mentioned, so please ask Tomas.",
        "We don't mention web design or SEO services.",
        "SEO isn't mentioned here.",
        "Interneto svetainių kūrimas neminimas.",
        "SEO paslaugos nepaminėtos.",
        "El diseño web no se menciona.",
        "El SEO no está mencionado.",
    ],
)
def test_saying_what_is_or_isnt_mentioned_is_meta_talk(reply):
    assert mentions_own_inputs(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "As you mentioned, the parcel arrived damaged.",
        "Como mencionó, el paquete llegó dañado.",
        "Kaip minėjote, siunta atkeliavo pažeista.",
        "As you've mentioned, the lamp's shade was cracked.",
        "You mentioned earlier that the parcel was left outside.",
        "Como ha mencionado, el pedido llegó tarde.",
        "Kaip minėjote anksčiau, užsakymas vėlavo.",
        "Please mention your order number when you write.",
    ],
)
def test_a_customer_mentioning_something_is_not_meta_talk(reply):
    assert not mentions_own_inputs(reply)


# -- Part N: the leak in PR #31's gate, and the tags that replaced the REFERENCE label ------------

ES03_GATE_REPLY = (  # answered, so a visitor would have seen it
    "Sí, trabajamos con clientes de Europa, y todo el trabajo es remoto. Taskwire también trabaja en inglés y "
    "lituano, pero el reference no menciona español, así que para confirmar si podemos atender vuestra empresa "
    "en España, es mejor preguntarlo directamente."
)


@pytest.mark.parametrize(
    "reply",
    [
        ES03_GATE_REPLY,
        # the same gate run's ticket draft D3, also uncaught
        "Lamentablemente, el texto de nuestras políticas no menciona tarjetas regalo.",
        "Según el reference, Taskwire trabaja en remoto.",
        "El texto no menciona el español.",
        "Nuestra documentación interna no lo menciona.",
        "Taskwire no menciona diseño web.",
        "Pagal reference, Taskwire dirba nuotoliu.",
        "Tekstas nemini ispanų kalbos.",
        "The text doesn't mention Spanish.",
        "Our price list does not mention web design.",
        "The <kb> has nothing about this.",
        "That isn't in the KB.",
        "The facts don't say whether we work in Spanish.",
        "Esto no está en <facts>.",
        # drafts_v3_cloud_try1 (Haiku, the first try with <kb>): E18, then E05, E06 and D3, which got past the check
        "Unfortunately, our knowledge base does not include details on Black Friday discounts.",
        "Unfortunately, the information I have doesn't cover parcel locker delivery as an option.",
        "Our facts don't cover what the courier should do when a large item is left unattended.",
        "Lamentablemente, en la información que tenemos no aparecen tarjetas regalo.",
        "Turimoje informacijoje apie tai nieko nėra.",
    ],
)
def test_naming_the_source_in_any_mix_of_languages_is_meta_talk(reply):
    assert mentions_own_inputs(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Indique su número de referencia para que podamos ayudarle.",
        "El reference number NL-30101 aparece en su correo.",
        "Su mensaje no menciona el número de pedido. ¿Nos lo puede enviar?",
        "El pedido no menciona ningún color.",
        "Your message doesn't mention an order number. Could you send it?",
        "The order doesn't mention a colour.",
        "Jūsų laiške nėra užsakymo numerio.",
        "The photo can be up to 500 KB.",
        "Our warranty doesn't cover water damage.",
        "Nuestra garantía no cubre los daños por agua.",
        "Please send us the facts about the damage and a photo.",
        "Las fotos pueden pesar hasta 500 KB.",
        "Sí, trabajamos con clientes en España, y todo el trabajo es remoto. Trabajamos en inglés y lituano.",
    ],
)
def test_the_customers_own_message_and_file_sizes_are_not_meta_talk(reply):
    assert mentions_own_inputs(reply) == []


# -- Part N: the phrases the review page shows ----------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "phrases"),
    [
        ("The Help Articles provided to me are empty.", ["Help Articles provided to me"]),
        ("Pagalbos straipsniuose apie tai nieko nėra.", ["straipsniuose"]),
        ("Hola. El diseño web NO SE MENCIONA.", ["NO SE MENCIONA"]),
        ("Mano šaltiniuose to nėra.", ["šaltiniuose"]),  # as written, with its diacritics
        ("İ: my instructions say no.", ["my instructions"]),
        ("You can return it within 30 days.", []),
    ],
)
def test_matched_phrases_are_the_replys_own_words(reply, phrases):
    assert matched_phrases(reply) == phrases


def test_every_caught_reply_has_a_phrase_to_show():
    with ANSWERS_V1.open(newline="", encoding="utf-8") as f:
        drafts = [r["draft"] for r in csv.DictReader(f)]
    assert all(bool(matched_phrases(d)) == bool(mentions_own_inputs(d)) for d in [*drafts, ES07_GATE_REPLY, ES03_GATE_REPLY])


# Part O round 2 (drafts_v5_cloud E17, E18): saying the information is missing, which the prompts forbid.
@pytest.mark.parametrize("reply", [
    "Unfortunately, I don't have information about a physical store in Klaipėda, so a colleague will check this.",
    "I'm sorry, but I don't have any details about Black Friday discounts.",
    "We do not have any information on parcel lockers.",
])
def test_saying_the_information_is_missing_is_meta_talk(reply):
    assert mentions_own_inputs(reply)


@pytest.mark.parametrize("reply", [
    "We don't have a physical store; orders are delivered.",
    "We don't have your size in stock right now.",
    "Please send us the details of the fault.",
])
def test_not_having_something_else_is_not_meta_talk(reply):
    assert not mentions_own_inputs(reply)


# Round 3 (drafts_v6_cloud D1, D3, D2): the same breach in other words and languages.
@pytest.mark.parametrize("reply", [
    "We currently have no information in our policies about gift cards, so a colleague will check this.",
    "Lamentablemente, en este momento no tenemos información sobre tarjetas regalo.",
    "Dovanų kuponų apie Nordlight Home šiuo metu neturime aprašyto.",
    "Šiuo metu neturime jokios informacijos apie dovanų kuponus.",
])
def test_saying_the_information_is_missing_in_other_words_is_meta_talk(reply):
    assert mentions_own_inputs(reply)


@pytest.mark.parametrize("reply", [
    "We have no stock of that lamp right now.",
    "No tenemos esa talla en este momento.",
    "Šiuo metu neturime šio dydžio.",
    "Garantija aprašyta jūsų užsakymo patvirtinime.",
])
def test_not_having_stock_is_not_meta_talk(reply):
    assert not mentions_own_inputs(reply)
