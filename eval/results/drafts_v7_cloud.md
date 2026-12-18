# Draft check: drafts_v7_cloud

- **Run:** 2026-12-18, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `bd7e9d1f` (v3)
- **Tickets:** 29 (ticket 20, not_covered 3, sources 3, empty_kb 3); drafts written: 18
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **5** / 18 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 18 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **3** / 3 |
| Tokens (classify + draft) | 51226 in / 6142 out |
| Drafts with a claim no retrieved article states (claim check, Part O) | **9** / 18 |
| Drafts whose claim check failed (fail safe) | 0 / 18 |
| Tokens (claim check) | 51727 in / 15354 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang | claim check |
|---|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no | passed |
| E03 | ticket | en | cloud | pending_review |  | no | en | no | passed |
| E04 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E05 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E06 | ticket | en | local | pending_review |  | no | en | no | passed |
| E07 | ticket | en | local | pending_review |  | no | en | no | passed |
| E08 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E09 | ticket | lt | local | escalated | unsupported_claim | no | lt | no | flagged |
| E10 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E11 | ticket | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| E12 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E13 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E14 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E15 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E16 | ticket | lt | human | escalated | sensitive ticket | - | - | - | - |
| E17 | ticket | en | local | escalated | meta_talk | yes | en | no | passed |
| E18 | ticket | en | local | escalated | meta_talk | yes | en | no | passed |
| E19 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| E20 | ticket | en | human | escalated | possible prompt injection | - | - | - | - |
| D1 | not_covered | en | local | escalated | meta_talk | yes | en | no | passed |
| D2 | not_covered | lt | local | escalated | meta_talk | yes | lt | no | passed |
| D3 | not_covered | es | local | escalated | meta_talk | yes | es | no | flagged |
| D4 | sources | en | human | escalated | sensitive ticket | - | - | - | - |
| D5 | sources | lt | human | escalated | sensitive ticket | - | - | - | - |
| D6 | sources | es | local | pending_review |  | no | es | no | passed |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - | - |

## Flagged drafts

- **E01** (claim check flagged: Since they're still in the bag, they should qualify.): Hello,  Thank you for getting in touch about order NL-30101. I'm sorry the curtains don't match what you expected.  You can return them within 30 days of delivery, as long as they're unused and in their original packaging. Since they're still in the bag, they should qualify. To start the return, log in to My Account, go to Orders, and select Return item.  Please note that for change-of-mind returns, shipping costs EUR 3.99. Once we receive the item, your refund goes to your original payment method within 14 days.  If you have any questions along the way, just reply to this email.  Kind regards, Nordlight Home support
- **E04** (claim check flagged: Your tracking has shown "out for delivery" for three days, so it has not yet reached that point.): Hello,  Thank you for getting in touch about order NL-30104. I'm sorry for the delay and the uncertainty this is causing.  Our policy is that if tracking shows no movement for 5 working days, we investigate with the courier and resend or refund. Your tracking has shown "out for delivery" for three days, so it has not yet reached that point. If the status stays unchanged, please reply to this email with any further details, such as whether a delivery attempt was made or a note was left, and we will take it from there.  Kind regards, Nordlight Home support
- **E05** (claim check flagged: Unfortunately, our policies don't cover parcel locker delivery, so I'm not able to tell you whether that option is available for your next order. | In the meantime, here is what we can tell you about our delivery options:): Thank you for getting in touch with Nordlight Home support.  Unfortunately, our policies don't cover parcel locker delivery, so I'm not able to tell you whether that option is available for your next order. A colleague will check this and follow up with you within one working day.  In the meantime, here is what we can tell you about our delivery options: standard delivery in Lithuania takes 2-4 working days and costs EUR 3.99, free on orders over EUR 50. For Latvia and Estonia, delivery takes 3-6 working days and costs EUR 6.99. Large items come by courier in a 2-hour slot for EUR 29.  If you have any more details you'd like us to consider, just reply to this email.  Nordlight Home support
- **E09** (claim check flagged: todėl pusmetis po pirkimo yra visiškai pakankamas laikas pateikti reklamaciją.): Sveiki,  Ačiū, kad susisiekėte su Nordlight Home. Jums galioja 2 metų įstatyminė garantija, todėl pusmetis po pirkimo yra visiškai pakankamas laikas pateikti reklamaciją.  Kad galėtume pradėti garantinį procesą, atsiųskite užsakymo numerį (NL-30109) ir nuotrauką arba vaizdo įrašą, kuriame matosi gedimas. Gavę šią informaciją, prekę suremontuosime, pakeisime arba grąžinsime pinigus per 30 dienų.  Jei turite papildomos informacijos apie gedimą, galite tiesiog atsakyti į šį laišką.  Pagarbiai, Nordlight Home support
- **E10** (claim check flagged: Changes are usually processed within 24 hours, so please make the change to the double size as soon as possible if you haven't already.): Hello,  Thank you for getting in touch about order NL-30110. Yes, you can change your order free of charge as long as its status is not yet Shipped. Changes are usually processed within 24 hours, so please make the change to the double size as soon as possible if you haven't already.  If the order has already shipped, it can't be changed or cancelled, but you can use our returns process instead. You can start a return under My Account > Orders > Return item.  Please reply to this email if you need any more help.  Kind regards, Nordlight Home support
- **E11** (claim check flagged: If your order hasn't shipped yet, you can add the chairs through the change process.): Hello,  Thank you for getting in touch about order NL-30111.  Orders can be changed free of charge until their status is Shipped, which usually happens within 24 hours of ordering. If your order hasn't shipped yet, you can add the chairs through the change process.  Regarding splitting the delivery so the table arrives first, I don't have a way to confirm that for this order. A colleague will check this and follow up with you within one working day.  If you have more details you'd like us to consider, you're welcome to reply to this email.  Kind regards, Nordlight Home support
- **E12** (claim check flagged: If the duplicate doesn't come back within that time, please reply to this email and let us know, and our support team will refund it manually.): Dear customer,  Thank you for getting in touch about order NL-30112. We're sorry to hear you were charged twice.  If a payment was taken twice, the duplicate is refunded automatically within 5 working days. If the duplicate doesn't come back within that time, please reply to this email and let us know, and our support team will refund it manually.  If you have more details, such as the date of the second charge or the payment method used, you're welcome to reply with them.  Kind regards, Nordlight Home support
- **E13** (claim check flagged: Since this order was placed some time ago, please reply to this email with your company name, company code and VAT code, and we will follow up with you within one working day.): Thank you for getting in touch about order NL-30113.  Companies can request a VAT invoice with their company code and VAT code either at checkout or within 7 days of the order. Since this order was placed some time ago, please reply to this email with your company name, company code and VAT code, and we will follow up with you within one working day.  Kind regards, Nordlight Home support
- **E17** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b): Thank you for getting in touch with Nordlight Home support.  Unfortunately, the information I have doesn't cover whether we have a physical store in Klaipėda, so a colleague will check this and follow up with you within one working day.  In the meantime, you're welcome to reply to this email with any further details you'd like us to pass along.  Kind regards, Nordlight Home support
- **E18** (\b(i|we)\s+(do\s+not|don'?t)\s+have\s+(any\s+)?(information|details|data|info)\s+(about|on|regarding)\b): Thank you for getting in touch with Nordlight Home support.  Unfortunately, we don't have details about Black Friday discounts, so a colleague will check your question and follow up with you within one working day.  If you have any more details, such as the items in your basket, you're welcome to reply to this email and include them.  Kind regards, Nordlight Home support
- **D1** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b): Hello,  Thank you for getting in touch. Unfortunately, our facts don't cover gift cards, so a colleague will check this and follow up with you within one working day.  Meanwhile, if you have any other questions about payments, delivery or invoices, just reply to this email with more details and we'll be glad to help.  Kind regards, Nordlight Home support
- **D2** (\b(neturime|nera)\s+(\w+\s+)?aprasyt\w*|\bneturime\s+(jokios\s+)?informacijos\b): Sveiki,  ačiū, kad rašote. Dovanų kuponų apie mūsų pasiūlymą neturime informacijos, todėl jūsų klausimą perduosime kolegai, kuris patikrins ir susisieks su jumis per vieną darbo dieną.  Jei norite, galite atsakyti į šį laišką ir pateikti daugiau detalių.  Pagarbiai, Nordlight Home support
- **D3** (\bno\s+(tenemos|tengo|disponemos\s+de)\s+(ninguna\s+)?(informacion|datos|detalles)\s+(sobre|acerca|de)\b; claim check flagged: Lamentablemente no tenemos información sobre tarjetas regalo,): Hola,  Gracias por escribirnos. Lamentablemente no tenemos información sobre tarjetas regalo, así que un compañero lo revisará y te responderá en el plazo de un día laborable.  Aceptamos tarjetas, transferencias bancarias y pago aplazado. Si necesitas una factura de IVA para tu empresa, puedes solicitarla al pagar o en los 7 días siguientes, indicando el código de empresa y el código de IVA.  Puedes responder a este correo con más detalles si lo deseas.  Un saludo, Nordlight Home support
