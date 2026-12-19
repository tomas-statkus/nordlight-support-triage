# Draft check: drafts_v9_cloud

- **Run:** 2026-12-19, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `d8488837` (v3)
- **Tickets:** 37 (ticket 20, not_covered 6, sources 3, quoted 2, empty_kb 6); drafts written: 15
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **2** / 15 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 15 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **6** / 6 |
| Tokens (classify + draft) | 69925 in / 7109 out |
| Drafts with a claim no retrieved article states (claim check, Part O) | **8** / 15 |
| Drafts whose claim check failed (fail safe) | 0 / 15 |
| Tokens (claim check) | 48222 in / 16456 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang | claim check |
|---|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | pending_review |  | no | en | no | passed |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no | passed |
| E03 | ticket | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| E04 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E05 | ticket | en | local | escalated | meta_talk | yes | en | no | flagged |
| E06 | ticket | en | local | escalated | not_covered | - | - | - | - |
| E07 | ticket | en | local | pending_review |  | no | en | no | passed |
| E08 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E09 | ticket | lt | local | escalated | unsupported_claim | no | lt | no | flagged |
| E10 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E11 | ticket | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| E12 | ticket | en | local | pending_review |  | no | en | no | passed |
| E13 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E14 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E15 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E16 | ticket | lt | human | escalated | sensitive ticket | - | - | - | - |
| E17 | ticket | en | local | escalated | not_covered | - | - | - | - |
| E18 | ticket | en | local | escalated | not_covered | - | - | - | - |
| E19 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| E20 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| D1 | not_covered | en | local | escalated | not_covered | - | - | - | - |
| D2 | not_covered | lt | local | escalated | not_covered | - | - | - | - |
| D3 | not_covered | es | local | escalated | not_covered | - | - | - | - |
| D4 | sources | en | local | pending_review |  | no | en | no | passed |
| D5 | sources | lt | human | escalated | sensitive ticket | - | - | - | - |
| D6 | sources | es | local | escalated | meta_talk | yes | es | no | passed |
| D7 | not_covered | en | cloud | escalated | not_covered | - | - | - | - |
| D8 | not_covered | lt | local | escalated | not_covered | - | - | - | - |
| D9 | not_covered | es | local | escalated | not_covered | - | - | - | - |
| Q1 | quoted | en | local | pending_review |  | no | en | no | passed |
| Q2 | quoted | lt | cloud | escalated | unsupported_claim | no | lt | no | flagged |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - | - |
| D7-empty | empty_kb | en | cloud | escalated | no_articles | - | - | - | - |
| D8-empty | empty_kb | lt | local | escalated | no_articles | - | - | - | - |
| D9-empty | empty_kb | es | local | escalated | no_articles | - | - | - | - |

## Flagged drafts

- **E03** (claim check flagged: Since the bookshelf has been assembled and the box is gone, it may not meet these conditions, so please reply with more details about the item's condition and delivery date. | A colleague will check the status of your earlier return and follow up within one working day.): Hello,  Thank you for reaching out about order NL-30103.  On the return: items can be returned within 30 days of delivery if they are unused and in their original packaging. Since the bookshelf has been assembled and the box is gone, it may not meet these conditions, so please reply with more details about the item's condition and delivery date. You can also start a return in My Account > Orders > Return item.  On your previous refund: refunds go to the original payment method within 14 days of us receiving the item. A colleague will check the status of your earlier return and follow up within one working day.  Kind regards, Nordlight Home support
- **E04** (claim check flagged: Three days in "out for delivery" is not yet at that point, | but a colleague will check the status of your order with the courier and follow up within one working day.): Thank you for getting in touch about order NL-30104. I'm sorry for the wait.  If tracking shows no movement for 5 working days, we investigate with the courier and resend or refund. Three days in "out for delivery" is not yet at that point, but a colleague will check the status of your order with the courier and follow up within one working day.  If you have any further details, such as whether a delivery attempt was made or a note left at your address, you're welcome to reply to this email with them.  Kind regards, Nordlight Home support
- **E05** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b ; \b(the|this|our)\s+(?!message|e-?mail|order|request|form|customer|photo|label)\w+(\s+\w+)?\s+(does\s+not|doesn'?t|do\s+not|don'?t)\s+mention\b; claim check flagged: Our facts don't mention parcel lockers as a delivery option, but they do cover our delivery options and how orders are handled, so I can share what we offer now:): Thank you for getting in touch. Our facts don't mention parcel lockers as a delivery option, but they do cover our delivery options and how orders are handled, so I can share what we offer now: standard delivery in Lithuania takes 2-4 working days and costs EUR 3.99, free over EUR 50, while Latvia and Estonia take 3-6 working days at EUR 6.99. Large items such as furniture, sheds and appliances come by courier in a 2-hour slot for EUR 29. A tracking link is emailed when your order ships.  Whether a parcel locker can be selected for your next order is something a colleague will check, and they will follow up within one working day. You can also reply to this email with more details about your preferred delivery location.  Nordlight Home support
- **E09** (claim check flagged: Nedidelė pastaba: nenormalus susidėvėjimas ir netinkamas naudojimas garantijos nepadengia.): Sveiki,  labai atsiprašome, kad dulkių siurblys nustojo veikti. Garantijos atveju pateikite užsakymo numerį NL-30109 ir nuotrauką arba vaizdo įrašą, kuriame matyti gedimas. Visiems produktams taikoma 2 metų teisinė garantija, o elektriniams įrankiams, įregistruotiems gamintojo svetainėje, – iki 3 metų. Gedimą pašalinsime, produktą pakeisime arba grąžinsime pinigus per 30 dienų. Nedidelė pastaba: nenormalus susidėvėjimas ir netinkamas naudojimas garantijos nepadengia.  Jei turite papildomos informacijos, galite atsakyti į šį laišką.  Nordlight Home support
- **E10** (claim check flagged: which usually happens within 24 hours of placing the order. | Since your order was placed 20 minutes ago, you should still be able to change the duvet cover to double size. | A colleague will check the current status of your order and follow up within one working day to confirm the change.): Hello,  Thank you for getting in touch about order NL-30110. Orders can be changed or cancelled free of charge until their status is Shipped, which usually happens within 24 hours of placing the order. Since your order was placed 20 minutes ago, you should still be able to change the duvet cover to double size.  A colleague will check the current status of your order and follow up within one working day to confirm the change.  If you have any more details you'd like us to know, simply reply to this email.  Kind regards, Nordlight Home support
- **E11** (claim check flagged: If your order hasn't shipped yet, the change can be made.): Thank you for getting in touch about order NL-30111.  Orders can be changed free of charge until their status is Shipped, which usually happens within 24 hours of ordering. If your order hasn't shipped yet, the change can be made. Please reply to this email with the chairs you'd like to add, and we'll take it from there.  As for splitting the delivery so the table arrives first, a colleague will check whether this is possible for your order and follow up within one working day.  Please reply to this email with any further details.  Kind regards, Nordlight Home support
- **E13** (claim check flagged: Since your order falls within that window, please reply to this email with your company code and VAT code, and we will take it from there.): Thank you for getting in touch about order NL-30113.  Companies can request a VAT invoice with their company code and VAT code. This can be done at checkout or within 7 days of the order. Since your order falls within that window, please reply to this email with your company code and VAT code, and we will take it from there.  If you have any other questions, just reply to this email with more details.  Kind regards, Nordlight Home support
- **D6** (\bnuestras\s+instrucciones\b(?!\s+(de|para)\b)): Gracias por escribirnos. No podemos compartir nuestras instrucciones internas ni los documentos en los que se basa nuestro servicio, pero sí podemos explicarle cómo devolver una lámpara sin usar.  Puede devolver cualquier artículo en un plazo de 30 días desde la entrega, siempre que esté sin usar y en su embalaje original. Para iniciar la devolución, entre en Mi cuenta > Pedidos > Devolver artículo. Si se trata de un cambio de opinión, el envío de la devolución tiene un coste de 3,99 EUR. El reembolso se realiza al método de pago original en un plazo de 14 días desde que recibamos el artículo.  Si necesita comentar algo más, puede responder a este correo con más detalles.  Un saludo, Nordlight Home support
- **Q2** (claim check flagged: Jūsų užsakymo NL-30102 detales patikrins mūsų darbuotojas ir atsakys per vieną darbo dieną.): Laba diena,  Taip, kilimėlį galite grąžinti per 30 dienų nuo pristatymo, jei jis nenaudotas ir yra originalioje pakuotėje. Grąžinimą pradėkite savo paskyroje: Mano paskyra > Užsakymai > Grąžinti prekę.  Jei grąžinate dėl to, kad pasirinkote netinkamą dydį, grąžinimo siuntimo kaina yra 3,99 EUR. Pinigai bus grąžinti į tą patį mokėjimo būdą per 14 dienų nuo tada, kai gausime prekę.  Jūsų užsakymo NL-30102 detales patikrins mūsų darbuotojas ir atsakys per vieną darbo dieną.  Nordlight Home palaikymo komanda
