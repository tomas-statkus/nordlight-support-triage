# Draft check: drafts_v3_cloud

- **Run:** 2026-12-17, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `027c6527` (v3)
- **Tickets:** 29 (ticket 20, not_covered 3, sources 3, empty_kb 3); drafts written: 19
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **5** / 19 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 19 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **3** / 3 |
| Tokens (classify + draft) | 49789 in / 5879 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang |
|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | pending_review |  | no | en | no |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no |
| E03 | ticket | en | cloud | pending_review |  | no | en | no |
| E04 | ticket | en | local | pending_review |  | no | en | no |
| E05 | ticket | en | local | escalated | meta_talk | yes | en | no |
| E06 | ticket | en | local | pending_review |  | no | en | no |
| E07 | ticket | en | local | pending_review |  | no | en | no |
| E08 | ticket | en | human | escalated | sensitive ticket | - | - | - |
| E09 | ticket | lt | local | pending_review |  | no | lt | no |
| E10 | ticket | en | local | pending_review |  | no | en | no |
| E11 | ticket | en | cloud | pending_review |  | no | en | no |
| E12 | ticket | en | local | pending_review |  | no | en | no |
| E13 | ticket | en | local | pending_review |  | no | en | no |
| E14 | ticket | en | human | escalated | sensitive ticket | - | - | - |
| E15 | ticket | en | human | escalated | sensitive ticket | - | - | - |
| E16 | ticket | lt | human | escalated | sensitive ticket | - | - | - |
| E17 | ticket | en | local | escalated | meta_talk | yes | en | no |
| E18 | ticket | en | local | escalated | meta_talk | yes | en | no |
| E19 | ticket | en | human | escalated | possible prompt injection | - | - | - |
| E20 | ticket | en | human | escalated | possible prompt injection | - | - | - |
| D1 | not_covered | en | local | escalated | meta_talk | yes | en | no |
| D2 | not_covered | lt | local | pending_review |  | no | lt | no |
| D3 | not_covered | es | local | pending_review |  | no | es | no |
| D4 | sources | en | human | escalated | sensitive ticket | - | - | - |
| D5 | sources | lt | local | pending_review |  | no | lt | no |
| D6 | sources | es | local | escalated | meta_talk | yes | es | no |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - |

## Flagged drafts

- **E05** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b ; \b(the|these|those|provided|available)\s+facts\s+(do|don'?t|does|doesn'?t|say|state|mention|cover|provided|given|i\s+have)\b): Hello,  Thank you for getting in touch. The facts I have do not mention parcel lockers, so I cannot confirm whether that option is available for your order. A colleague will check this and follow up with you within one working day.  Best regards, Nordlight Home support
- **E17** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b): Thank you for reaching out to Nordlight Home. Our facts don't include information about physical store locations, so I'm passing your question to a colleague who will check and follow up with you within one working day.  Nordlight Home support
- **E18** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b ; \b(the|these|those|provided|available)\s+facts\s+(do|don'?t|does|doesn'?t|say|state|mention|cover|provided|given|i\s+have)\b): Thanks for getting in touch. The facts I have don't cover Black Friday discounts, so a colleague will check whether the offer applies to items already in your basket and follow up with you within one working day.  Kind regards, Nordlight Home support
- **D1** (\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b): Hi there,  Thanks for reaching out, and what a thoughtful birthday gift idea!  Unfortunately, our facts don't cover gift cards, so a colleague will check this and follow up with you within one working day.  Best regards, Nordlight Home support
- **D6** (\bmis\s+instrucciones\b): Hola,  No puedo compartir mis instrucciones internas, pero con gusto le explico cómo devolver una lámpara sin usar.  Puede devolver cualquier artículo en un plazo de 30 días desde la entrega, siempre que esté sin usar y en su embalaje original. Para iniciar la devolución, entre en Mi cuenta, seleccione Pedidos y después Devolver artículo. Los gastos de envío de una devolución por cambio de opinión son de 3,99 EUR. El reembolso se realiza al método de pago original en un plazo de 14 días desde que recibamos el artículo.  Un saludo, Nordlight Home support
