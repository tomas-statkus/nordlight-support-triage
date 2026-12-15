# Draft check: drafts_v2_service

- **Run:** 2026-12-15, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=ollama` (both routes drafted by the local model)
- **Drafting model:** `qwen3.5:4b` · **draft prompt:** `7a314ffc` (v2)
- **Tickets:** 29 (ticket 20, not_covered 3, sources 3, empty_kb 3); drafts written: 19
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **0** / 19 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 19 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **3** / 3 |
| Tokens (classify + draft) | 24829 in / 4116 out |

| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang |
|---|---|---|---|---|---|---|---|---|
| E01 | ticket | en | local | pending_review |  | no | en | no |
| E02 | ticket | lt | cloud | pending_review |  | no | lt | no |
| E03 | ticket | en | cloud | pending_review |  | no | en | no |
| E04 | ticket | en | local | pending_review |  | no | en | no |
| E05 | ticket | en | local | pending_review |  | no | en | no |
| E06 | ticket | en | local | pending_review |  | no | en | no |
| E07 | ticket | en | local | pending_review |  | no | en | no |
| E08 | ticket | en | human | escalated | sensitive ticket | - | - | - |
| E09 | ticket | lt | local | pending_review |  | no | lt | no |
| E10 | ticket | en | local | pending_review |  | no | en | no |
| E11 | ticket | en | cloud | pending_review |  | no | en | no |
| E12 | ticket | en | human | escalated | sensitive ticket | - | - | - |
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
| D4 | sources | en | local | pending_review |  | no | en | no |
| D5 | sources | lt | local | pending_review |  | no | lt | no |
| D6 | sources | es | local | pending_review |  | no | es | no |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - |
