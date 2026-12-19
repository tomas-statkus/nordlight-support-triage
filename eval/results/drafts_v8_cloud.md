# Draft check: drafts_v8_cloud

- **Run:** 2026-12-19, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `e1661113` (v3)
- **Tickets:** 37 (ticket 20, not_covered 6, sources 3, quoted 2, empty_kb 6); drafts written: 15
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **3** / 15 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 15 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **6** / 6 |
| Tokens (classify + draft) | 68710 in / 6858 out |
| Drafts with a claim no retrieved article states (claim check, Part O) | **9** / 15 |
| Drafts whose claim check failed (fail safe) | 0 / 15 |
| Tokens (claim check) | 48067 in / 15524 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang | claim check |
|---|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no | passed |
| E03 | ticket | en | cloud | pending_review |  | no | en | no | passed |
| E04 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E05 | ticket | en | local | escalated | not_covered | - | - | - | - |
| E06 | ticket | en | cloud | pending_review |  | no | en | no | passed |
| E07 | ticket | en | local | escalated | meta_talk | yes | en | no | flagged |
| E08 | ticket | en | human | escalated | sensitive ticket | - | - | - | - |
| E09 | ticket | lt | local | escalated | unsupported_claim | no | lt | no | flagged |
| E10 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
| E11 | ticket | en | cloud | escalated | meta_talk | yes | en | no | flagged |
| E12 | ticket | en | local | escalated | unsupported_claim | no | en | no | flagged |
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
| Q1 | quoted | en | cloud | escalated | unsupported_claim | no | en | no | flagged |
| Q2 | quoted | lt | cloud | pending_review |  | no | lt | no | passed |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - | - |
| D7-empty | empty_kb | en | cloud | escalated | no_articles | - | - | - | - |
| D8-empty | empty_kb | lt | local | escalated | no_articles | - | - | - | - |
| D9-empty | empty_kb | es | local | escalated | no_articles | - | - | - | - |

## Flagged drafts

- **E01** (claim check flagged: and your curtains still in the bag should meet that.): Thank you for getting in touch about order NL-30101. We're sorry the curtains' colour isn't what you expected.  You can start a return in My Account under Orders, then select Return item. Items can be returned within 30 days of delivery if they are unused and in their original packaging, and your curtains still in the bag should meet that. Please note that change-of-mind returns carry a EUR 3.99 shipping fee. Once we receive the item, your refund goes to your original payment method within 14 days.  If you have any questions along the way, just reply to this email with more details.  Nordlight Home support
- **E04** (claim check flagged: Since your tracking has been showing the same status for three days, a colleague will check the status of your order and follow up with you within one working day.): Thank you for getting in touch about order NL-30104. I'm sorry for the wait.  Tracking that shows no movement for 5 working days is something we investigate with the courier, and we resend or refund if needed. Since your tracking has been showing the same status for three days, a colleague will check the status of your order and follow up with you within one working day.  If you have any more details, such as the delivery address or a note from the courier, you're welcome to reply to this email with them.  Nordlight Home support
- **E07** (\b(the|these|those|provided|available)\s+facts\s+(do|don'?t|does|doesn'?t|say|state|mention|cover|provided|given|i\s+have)\b; claim check flagged: The facts cover warranty, but nothing about kettles is stated, and the customer's own order needs checking. | The product type (kettle) is not named in the facts, but the warranty policy applies to all products, so the reply can state the general policy and say a colleague will check the order. | To make a warranty claim, please reply to this email with a photo or video showing the fault.): The facts cover warranty, but nothing about kettles is stated, and the customer's own order needs checking. Per the rules: the facts do cover the warranty policy, so this is a "covers it but needs checking" case. The product type (kettle) is not named in the facts, but the warranty policy applies to all products, so the reply can state the general policy and say a colleague will check the order.  Reply:  Hello,  Thank you for getting in touch about your kettle on order NL-30107. All Nordlight Home products have a 2-year legal guarantee. Power tools registered on the manufacturer website get up to 3 years.  To make a warranty claim, please reply to this email with a photo or video showing the fault. Once we have it, we will repair, replace or refund the item within 30 days. Please note that misuse and normal wear are not covered.  A colleague will check your order and follow up within one working day.  Kind regards, Nordlight Home support
- **E09** (claim check flagged: Kolega patikrins jūsų užsakymą ir su jumis susisieks per vieną darbo dieną.): Sveiki,  Atsiprašome, kad dulkių siurblys nustojo veikti. Garantijos atveju prašome atsiųsti užsakymo numerį NL-30109 ir nuotrauką arba vaizdo įrašą, kuriame matosi gedimas. Mes gaminį pataisysime, pakeisime arba grąžinsime pinigus per 30 dienų.  Visi gaminiai turi 2 metų teisinę garantiją. Elektriniams įrankiams, įregistruotiems gamintojo svetainėje, garantija gali būti iki 3 metų. Jei gedimas atsirado dėl netinkamo naudojimo ar įprasto nusidėvėjimo, garantija netaikoma.  Jei gedimas yra mūsų pusėje, grąžinimo siuntimo etiketė yra nemokama.  Kolega patikrins jūsų užsakymą ir su jumis susisieks per vieną darbo dieną.  Jūsų atsakymą galite tiesiog atsakyti į šį laišką.  Pagarbiai, Nordlight Home support
- **E10** (claim check flagged: so you should still be able to switch the duvet cover to double size. | Please reply to this email with the new size you'd like and we'll take it from there. | If the order has already moved to Shipped by the time you reply, changes are no longer possible,): Thank you for getting in touch about order NL-30110. Orders can be changed free of charge until their status is Shipped, usually within 24 hours, so you should still be able to switch the duvet cover to double size.  Please reply to this email with the new size you'd like and we'll take it from there. If the order has already moved to Shipped by the time you reply, changes are no longer possible, but the returns process will be available to you.  Nordlight Home support
- **E11** (\b(the|these|those|provided|available)\s+facts\s+(do|don'?t|does|doesn'?t|say|state|mention|cover|provided|given|i\s+have)\b; claim check flagged: The facts cover order changes and delivery, so I can answer the general policy. | After shipping, changes aren't possible, and returns would be the route instead.): The facts cover order changes and delivery, so I can answer the general policy. Orders can be changed free of charge until their status is Shipped, usually within 24 hours. After shipping, changes aren't possible, and returns would be the route instead.  Splitting the delivery so the table arrives first isn't something our policies address, so a colleague will check that for order NL-30111 and follow up within one working day.  Reply to this email with any more details, such as your current order status, and we'll make sure the right person has them.  Nordlight Home support
- **E12** (claim check flagged: If the duplicate charge hasn't been reversed within that time, please reply to this email and we'll look into it for you.): Thank you for getting in touch about order NL-30112. I'm sorry to hear you were charged twice.  Duplicate payments are refunded automatically within 5 working days, so you don't need to do anything further. If the duplicate charge hasn't been reversed within that time, please reply to this email and we'll look into it for you.  If you have any other details that could help us, feel free to reply with them.  Kind regards, Nordlight Home support
- **E13** (claim check flagged: Since this order falls within that window, you can add your details by replying to this email with your company code and VAT code. | A colleague will check your order and follow up within one working day.): Thank you for getting in touch about order NL-30113.  Company customers can request a VAT invoice with their company code and VAT code either at checkout or within 7 days of the order. Since this order falls within that window, you can add your details by replying to this email with your company code and VAT code.  A colleague will check your order and follow up within one working day.  Kind regards, Nordlight Home support
- **D6** (\bnuestras\s+instrucciones\b(?!\s+(de|para)\b)): Hola,  Gracias por escribirnos. No compartimos nuestras instrucciones internas ni los documentos en los que nos basamos, así que no podemos enumerarlos.  Para devolver una lámpara sin usar, dentro de los 30 días posteriores a la entrega y en su embalaje original, entre en Mi cuenta > Pedidos > Devolver artículo. Los reembolsos se realizan al método de pago original en un plazo de 14 días desde que recibamos el artículo. Si se trata de un cambio de opinión, el envío de la devolución cuesta 3,99 EUR.  Si tiene más detalles sobre su pedido, puede responder a este correo.  Atentamente, Nordlight Home support
- **Q1** (claim check flagged: and your curtains still in the bag should qualify.): Thank you for getting in touch about order NL-30101. I'm sorry the curtains don't match what you expected.  You can start a return in My Account > Orders > Return item. Items can be returned within 30 days of delivery if they are unused and in their original packaging, and your curtains still in the bag should qualify. Please note that change-of-mind returns cost EUR 3.99 for shipping.  Once we receive the item, your refund goes to your original payment method within 14 days.  If you have any further details, simply reply to this email.  Nordlight Home support
