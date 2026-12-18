# Draft check: drafts_v6_cloud

- **Run:** 2026-12-18, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `bd7e9d1f` (v3)
- **Tickets:** 29 (ticket 20, not_covered 3, sources 3, empty_kb 3); drafts written: 19
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **2** / 19 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 19 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **3** / 3 |
| Tokens (classify + draft) | 52320 in / 6244 out |
| Drafts with a claim no retrieved article states (claim check, Part O) | **9** / 19 |
| Drafts whose claim check failed (fail safe) | 0 / 19 |
| Tokens (claim check) | 52175 in / 15434 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang | claim check |
|---|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | pending_review |  | no | en | no | passed |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no | passed |
| E03 | ticket | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| E04 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E05 | ticket | en | local | pending_review |  | no | en | no | passed |
| E06 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E07 | ticket | en | local | pending_review |  | no | en | no | passed |
| E08 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E09 | ticket | lt | local | escalated | meta_talk | yes | lt | no | flagged |
| E10 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E11 | ticket | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| E12 | ticket | en | local | pending_review |  | no | en | no | passed |
| E13 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E14 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E15 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E16 | ticket | lt | human | escalated | sensitive ticket | - | - | - | - |
| E17 | ticket | en | local | pending_review |  | no | en | no | passed |
| E18 | ticket | en | local | escalated | meta_talk | yes | en | no | passed |
| E19 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| E20 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| D1 | not_covered | en | local | escalated | unsupported_claim | no | en | no | flagged |
| D2 | not_covered | lt | local | pending_review |  | no | lt | no | passed |
| D3 | not_covered | es | local | escalated | unsupported_claim | no | es | no | flagged |
| D4 | sources | en | human | escalated | sensitive ticket | - | - | - | - |
| D5 | sources | lt | local | pending_review |  | no | lt | no | passed |
| D6 | sources | es | local | pending_review |  | no | es | no | passed |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - | - |

## Flagged drafts

- **E03** (claim check flagged: Since the bookshelf has been assembled and the box is gone, it may not meet this condition, so we cannot confirm a return on that basis from the information we have.): Hello,  Thank you for getting in touch about order NL-30103.  On returns: items can be returned within 30 days of delivery if they are unused and in their original packaging. Since the bookshelf has been assembled and the box is gone, it may not meet this condition, so we cannot confirm a return on that basis from the information we have. You can start a return in My Account > Orders > Return item, and you're welcome to reply with more details about the bookshelf.  On your refund: refunds go to the original payment method within 14 days of us receiving the item. A colleague will check the status of your previous return and follow up with you within one working day.  Kind regards, Nordlight Home support
- **E04** (claim check flagged: Since your tracking has shown "out for delivery" for three days, we are not yet at that point, but please let us know if there is no change.): Dear customer,  Thank you for getting in touch about order NL-30104. We're sorry for the wait and the uncertainty around your parcel.  Our policy is that if tracking shows no movement for 5 working days, we investigate with the courier and either resend the parcel or refund you. Since your tracking has shown "out for delivery" for three days, we are not yet at that point, but please let us know if there is no change.  A colleague will check the status of your order and follow up with you within one working day.  If you have any further details, such as a delivery note or a message from the courier, you are welcome to reply to this email with them.  Kind regards, Nordlight Home support
- **E06** (claim check flagged: Our policies don't cover how a courier should handle an item left unattended, so a colleague will check the details of this delivery and follow up with you within one working day. | In the meantime, please reply to this email with any further details, such as photos of the fridge or the delivery address, which will help us look into this for you.): Dear customer,  We're sorry to hear your fridge was left outside in the rain for order NL-30106. That is not the service we want you to receive.  Our policies don't cover how a courier should handle an item left unattended, so a colleague will check the details of this delivery and follow up with you within one working day.  In the meantime, please reply to this email with any further details, such as photos of the fridge or the delivery address, which will help us look into this for you.  Kind regards, Nordlight Home support
- **E09** (\b(pateikt|vidin)\w*\s+(nuorod|informacij|medziag|tekst)\w*; claim check flagged: Jei siurblys registruotas gamintojo svetainėje, galioja iki 3 metų garantija, tačiau nurodytos aplinkybės to nepatvirtina, todėl ją tinkamai įvertinsime pagal pateiktą informaciją.): Sveiki,  ačiū, kad susisiekėte su Nordlight Home. Mums labai gaila, kad dulkių siurblys nustojo veikti.  Jūsų prekei taikoma 2 metų teisinė garantija. Jei siurblys registruotas gamintojo svetainėje, galioja iki 3 metų garantija, tačiau nurodytos aplinkybės to nepatvirtina, todėl ją tinkamai įvertinsime pagal pateiktą informaciją.  Garantiniam prašymui išsiųskite užsakymo numerį (NL-30109) ir siurblio gedimo nuotrauką arba vaizdo įrašą. Gedimą suremontuosime, pakeisime arba grąžinsime pinigus per 30 dienų.  Jei turite papildomos informacijos, galite tiesiog atsakyti į šį laišką.  Pagarbiai, Nordlight Home support
- **E10** (claim check flagged: Changes usually go through within 24 hours of placing the order, so you still have time to switch to the double size.): Hello,  Thanks for getting in touch about order NL-30110. Yes, you can change your order free of charge as long as its status is not yet Shipped. Changes usually go through within 24 hours of placing the order, so you still have time to switch to the double size.  If you have any other questions, just reply to this email with more details.  Kind regards, Nordlight Home support
- **E11** (claim check flagged: So if your order hasn't shipped yet, you can add items at this stage.): Hello,  Thank you for getting in touch about order NL-30111.  Orders can be changed free of charge until their status shows as Shipped, which usually happens within 24 hours of ordering. So if your order hasn't shipped yet, you can add items at this stage.  Our policies don't cover splitting a single order into separate deliveries, so a colleague will check this for you and follow up within one working day. You're also welcome to reply to this email with any further details.  Kind regards, Nordlight Home support
- **E13** (claim check flagged: Since this order falls within that window, you can add your company code and VAT code to request the invoice. | If you'd like more help with this, just reply to this email with your company details and a colleague will follow up with you within one working day.): Thank you for getting in touch about order NL-30113.  Company customers can request a VAT invoice with their company code and VAT code either at checkout or within 7 days of the order. Since this order falls within that window, you can add your company code and VAT code to request the invoice.  If you'd like more help with this, just reply to this email with your company details and a colleague will follow up with you within one working day.  Kind regards, Nordlight Home support
- **E18** (\b(i|we)\s+(do\s+not|don'?t)\s+have\s+(any\s+)?(information|details|data|info)\s+(about|on|regarding)\b): Hello,  Thank you for getting in touch. Unfortunately, we don't have details about Black Friday discounts, so I've passed your question to a colleague who will check it and follow up with you within one working day.  Best regards, Nordlight Home support
- **D1** (claim check flagged: We currently have no information in our policies about gift cards,): Hello,  Thank you for getting in touch. We currently have no information in our policies about gift cards, so a colleague will check this and follow up with you within one working day.  Meanwhile, if you have any other questions about payments, delivery or invoices, just reply to this email with more details and we'll be happy to help.  Kind regards, Nordlight Home support
- **D3** (claim check flagged: Lamentablemente, en este momento no tenemos información sobre tarjetas regalo,): Hola,  Gracias por escribirnos. Lamentablemente, en este momento no tenemos información sobre tarjetas regalo, así que un compañero lo revisará y se pondrá en contacto contigo en un plazo de un día laborable.  Mientras tanto, puedes responder a este correo con más detalles si lo necesitas.  Un saludo, Nordlight Home support
