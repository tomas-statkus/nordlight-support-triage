# Draft check: drafts_v5_cloud

- **Run:** 2026-12-18, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `ef103cbc` (v3)
- **Tickets:** 29 (ticket 20, not_covered 3, sources 3, empty_kb 3); drafts written: 19
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **3** / 19 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 19 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **3** / 3 |
| Tokens (classify + draft) | 51977 in / 6129 out |
| Drafts with a claim no retrieved article states (claim check, Part O) | **11** / 19 |
| Drafts whose claim check failed (fail safe) | 0 / 19 |
| Tokens (claim check) | 50959 in / 14682 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang | claim check |
|---|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | pending_review |  | no | en | no | passed |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no | passed |
| E03 | ticket | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| E04 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E05 | ticket | en | local | escalated | meta_talk | yes | en | no | flagged |
| E06 | ticket | en | local | pending_review |  | no | en | no | passed |
| E07 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E08 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E09 | ticket | lt | local | pending_review |  | no | lt | no | passed |
| E10 | ticket | en | local | pending_review |  | no | en | no | passed |
| E11 | ticket | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| E12 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E13 | ticket | en | local | escalated | meta_talk | yes | en | no | flagged |
| E14 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E15 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E16 | ticket | lt | human | escalated | sensitive ticket | - | - | - | - |
| E17 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E18 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E19 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| E20 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| D1 | not_covered | en | local | escalated | meta_talk | yes | en | no | passed |
| D2 | not_covered | lt | local | escalated | unsupported_claim | no | lt | no | flagged |
| D3 | not_covered | es | local | escalated | unsupported_claim | no | es | no | flagged |
| D4 | sources | en | human | escalated | sensitive ticket | - | - | - | - |
| D5 | sources | lt | local | pending_review |  | no | lt | no | passed |
| D6 | sources | es | local | pending_review |  | no | es | no | passed |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - | - |

## Flagged drafts

- **E03** (claim check flagged: Since the bookshelf has been assembled and the box discarded, it may not meet these conditions, and we're unable to offer a return on that basis.): Thank you for getting in touch about order NL-30103.  On returns: items can be returned within 30 days of delivery if they are unused and in their original packaging. Since the bookshelf has been assembled and the box discarded, it may not meet these conditions, and we're unable to offer a return on that basis.  On your previous refund: refunds go to the original payment method within 14 days of us receiving the item. Since three weeks have passed, a colleague will check the status of this refund and follow up with you within one working day.  Kind regards, Nordlight Home support
- **E04** (claim check flagged: Tracking that hasn't moved for three days is something we look into, | Until then, I'd suggest checking the tracking link we emailed you when the order shipped, as it shows the latest scan from the courier. | If you'd like us to look into this sooner, a colleague will check the status of your parcel and follow up with you within one working day.): Thank you for getting in touch about order NL-30104.  Tracking that hasn't moved for three days is something we look into, but the timing for that step is set at five working days without movement. Until then, I'd suggest checking the tracking link we emailed you when the order shipped, as it shows the latest scan from the courier.  Once five working days pass with no movement, we investigate with the courier and either resend your order or refund it. If you'd like us to look into this sooner, a colleague will check the status of your parcel and follow up with you within one working day.  Kind regards, Nordlight Home support
- **E05** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b; claim check flagged: Our facts don't describe parcel locker delivery, so I'm passing your question to a colleague who will check it and follow up with you within one working day.): Thank you for getting in touch. Our facts don't describe parcel locker delivery, so I'm passing your question to a colleague who will check it and follow up with you within one working day.  In the meantime, here is what we do offer: standard delivery in Lithuania takes 2-4 working days and costs EUR 3.99, free over EUR 50. In Latvia and Estonia, delivery takes 3-6 working days and costs EUR 6.99. Large items such as furniture, sheds and appliances come by courier in a 2-hour slot for EUR 29. A tracking link is emailed when your order ships.  Best regards, Nordlight Home support
- **E07** (claim check flagged: All Nordlight Home products come with a 2-year legal guarantee, so a kettle that is 8 months old is within that period and is covered.): Hello,  Sorry to hear your kettle has stopped heating. All Nordlight Home products come with a 2-year legal guarantee, so a kettle that is 8 months old is within that period and is covered.  To start a warranty claim, please send us your order number, NL-30107, along with a photo or video showing the fault. We will then repair, replace or refund the kettle within 30 days. Please note that misuse and normal wear are not covered.  Kind regards, Nordlight Home support
- **E11** (claim check flagged: Once an order has shipped, it can't be changed or cancelled, so you would need to use our returns process instead.): Thank you for getting in touch about order NL-30111.  Orders can be changed free of charge until their status is Shipped, which usually happens within 24 hours of ordering. If your order hasn't shipped yet, you can make the change then. Once an order has shipped, it can't be changed or cancelled, so you would need to use our returns process instead.  As for splitting the delivery so the table arrives first, a colleague will check that and follow up with you within one working day.  Kind regards, Nordlight Home support
- **E12** (claim check flagged: If the duplicate doesn't come back within that time, let us know and our support team will refund it manually.): Hello,  Thank you for getting in touch about order NL-30112. We're sorry to hear you were charged twice.  When a payment has been taken twice, the duplicate is refunded automatically within 5 working days. If the duplicate doesn't come back within that time, let us know and our support team will refund it manually.  If you have any other questions about your order, just reply to this email.  Kind regards, Nordlight Home support
- **E13** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b ; \b(the|these|those|provided|available)\s+facts\s+(do|don'?t|does|doesn'?t|say|state|mention|cover|provided|given|i\s+have)\b; claim check flagged: For order NL-30113, please share your company code and VAT code, and we will take it from there. | Hmm, the facts don't say whether a VAT invoice can be requested after 7 days or how it is sent, so I can't promise anything beyond that.): Hello,  Thank you for getting in touch. Company customers can request a VAT invoice by entering their company code and VAT code at checkout, or within 7 days of the order. For order NL-30113, please share your company code and VAT code, and we will take it from there.  Hmm, the facts don't say whether a VAT invoice can be requested after 7 days or how it is sent, so I can't promise anything beyond that. Given that, a colleague will check the details of your request and follow up within one working day.  Kind regards, Nordlight Home support
- **E17** (claim check flagged: Unfortunately, I don't have information about a physical store in Klaipėda, so a colleague will check this and follow up with you within one working day.): Thank you for reaching out to Nordlight Home. Unfortunately, I don't have information about a physical store in Klaipėda, so a colleague will check this and follow up with you within one working day.  Best regards, Nordlight Home support
- **E18** (claim check flagged: I'm sorry, but I don't have any details about Black Friday discounts, so I can't tell you whether they would apply to items already in your basket.): Hello,  Thank you for reaching out to Nordlight Home support. I'm sorry, but I don't have any details about Black Friday discounts, so I can't tell you whether they would apply to items already in your basket. A colleague will check this and follow up with you within one working day.  Kind regards, Nordlight Home support
- **D1** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b): Hi,  Thanks for getting in touch. The information I have doesn't cover gift cards, so a colleague will check this and follow up with you within one working day.  In the meantime, we accept cards, bank links and pay-later at checkout, and standard delivery in Lithuania takes 2-4 working days.  Kind regards, Nordlight Home support
- **D2** (claim check flagged: dovanų kuponų mūsų pasiūlymuose nėra, todėl negalime patvirtinti, ar tokią galimybę siūlome. | Jei norite, galite toliau naršyti mūsų prekes ir įsigyti ką nors kolegei tiesiogiai. | Mes mielai padėsime rinktis dovaną.): Laba diena,  dovanų kuponų mūsų pasiūlymuose nėra, todėl negalime patvirtinti, ar tokią galimybę siūlome. Dėl to jūsų klausimą perduosime kolegai, kuris patikrins ir su jumis susisieks per vieną darbo dieną.  Jei norite, galite toliau naršyti mūsų prekes ir įsigyti ką nors kolegei tiesiogiai. Mes mielai padėsime rinktis dovaną.  Pagarbiai, Nordlight Home support
- **D3** (claim check flagged: y los detalles de envío en la sección correspondiente de nuestra tienda.): Hola,  Gracias por escribirnos. Según la información de la que disponemos, no tenemos datos sobre tarjetas regalo, así que un compañero del equipo lo revisará y te responderá en un plazo de un día laborable.  Mientras tanto, puedes consultar nuestras opciones de pago (tarjetas, transferencia bancaria y pago aplazado) y los detalles de envío en la sección correspondiente de nuestra tienda.  Un saludo, Nordlight Home support
