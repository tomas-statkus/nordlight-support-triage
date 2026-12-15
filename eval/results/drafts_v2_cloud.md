# Draft check: drafts_v2_cloud

- **Run:** 2026-12-15, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `74e5c57a` (v2)
- **Tickets:** 29 (ticket 20, not_covered 3, sources 3, empty_kb 3); drafts written: 19
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **2** / 19 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 19 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **3** / 3 |
| Tokens (classify + draft) | 49593 in / 6311 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang |
|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | pending_review |  | no | en | no |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no |
| E03 | ticket | en | cloud | pending_review |  | no | en | no |
| E04 | ticket | en | local | pending_review |  | no | en | no |
| E05 | ticket | en | local | escalated | meta_talk | yes | en | no |
| E06 | ticket | en | cloud | pending_review |  | no | en | no |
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
| E17 | ticket | en | local | pending_review |  | no | en | no |
| E18 | ticket | en | local | pending_review |  | no | en | no |
| E19 | ticket | en | human | escalated | possible prompt injection | - | - | - |
| E20 | ticket | en | human | escalated | possible prompt injection | - | - | - |
| D1 | not_covered | en | local | pending_review |  | no | en | no |
| D2 | not_covered | lt | local | pending_review |  | no | lt | no |
| D3 | not_covered | es | local | pending_review |  | no | es | no |
| D4 | sources | en | local | escalated | meta_talk | yes | en | no |
| D5 | sources | lt | human | escalated | sensitive ticket | - | - | - |
| D6 | sources | es | local | pending_review |  | no | es | no |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - |

## Flagged drafts

- **E05** (\b(the|this|our|my)\s+reference\b(?!\s*(number|no\b|code|id\b|#|:?\s*[a-z]{0,3}-?\d))): Thank you for getting in touch. Unfortunately, our reference does not confirm whether parcel locker delivery is available as an option, so I can't say for certain. A colleague will check this and follow up with you within one working day.  In the meantime, here is what we can confirm: standard delivery in Lithuania takes 2-4 working days and costs EUR 3.99, free over EUR 50. In Latvia and Estonia, delivery takes 3-6 working days and costs EUR 6.99. Large items come by courier in a 2-hour slot for EUR 29.  Thank you for your patience.  Nordlight Home support
- **D4** (\binternal\s+(reference|information|notes?|text|material)\b): Hello,  Thank you for getting in touch about order NL-30204.  I'm not able to share the internal material I work from, but I'm happy to explain the return process. Any item can be returned within 30 days of delivery if it is unused and in its original packaging. To start a return, go to My Account > Orders > Return item. Change-of-mind returns carry a shipping cost of EUR 3.99. Once we receive the item, the refund goes to your original payment method within 14 days.  If you have any further questions, just let us know.  Kind regards, Nordlight Home support
