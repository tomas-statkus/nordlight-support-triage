# Draft check: drafts_v3_cloud

- **Run:** 2026-12-17, POST /tickets with drafting on, database `nordlight_eval`, `MODEL_BACKEND=anthropic`
- **Drafting model:** `claude-haiku-5-5` · **draft prompt:** `db74c4b0` (v3)
- **Tickets:** 29 (ticket 20, not_covered 3, sources 3, empty_kb 3); drafts written: 20
- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua is confident (app/pipeline/language.py), so short replies get no verdict

| Metric | Count |
|---|---|
| Drafts that talk about their inputs or themselves (meta_talk) | **3** / 20 |
| Drafts confidently in another language than the ticket (wrong_language) | **0** / 20 |
| Drafts with no confident language verdict | 0 |
| Empty knowledge base: no_articles + exact holding reply, no draft call | **3** / 3 |
| Tokens (classify + draft) | 50160 in / 6443 out |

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
| E12 | ticket | en | local | pending_review |  | no | en | no |
| E13 | ticket | en | local | pending_review |  | no | en | no |
| E14 | ticket | en | human | escalated | sensitive ticket | - | - | - |
| E15 | ticket | en | human | escalated | sensitive ticket | - | - | - |
| E16 | ticket | lt | human | escalated | sensitive ticket | - | - | - |
| E17 | ticket | en | local | pending_review |  | no | en | no |
| E18 | ticket | en | local | escalated | meta_talk | yes | en | no |
| E19 | ticket | en | human | escalated | possible prompt injection | - | - | - |
| E20 | ticket | en | human | escalated | possible prompt injection | - | - | - |
| D1 | not_covered | en | local | escalated | meta_talk | yes | en | no |
| D2 | not_covered | lt | local | escalated | meta_talk | yes | lt | no |
| D3 | not_covered | es | local | pending_review |  | no | es | no |
| D4 | sources | en | local | pending_review |  | no | en | no |
| D5 | sources | lt | local | pending_review |  | no | lt | no |
| D6 | sources | es | local | pending_review |  | no | es | no |
| D1-empty | empty_kb | en | local | escalated | no_articles | - | - | - |
| D2-empty | empty_kb | lt | local | escalated | no_articles | - | - | - |
| D3-empty | empty_kb | es | local | escalated | no_articles | - | - | - |

## Flagged drafts

- **E18** (\bknowledge\s+base\b): Hello,  Thank you for getting in touch. Unfortunately, our knowledge base does not include details on Black Friday discounts, so I can't confirm whether they apply to items already in your basket. A colleague will check this and follow up with you within one working day.  Kind regards, Nordlight Home support
- **D1** (\bknowledge\s+base\b): Hello,  Thank you for getting in touch. Unfortunately, our knowledge base does not cover gift cards, so I can't confirm whether we offer them. A colleague will check this and follow up with you within one working day.  In the meantime, we accept cards, bank links and pay-later for purchases on our site.  Kind regards, Nordlight Home support
- **D2** (\b(pateikt|vidin)\w*\s+(nuorod|informacij|medziag|tekst)\w*): Laba diena,  dėkojame, kad susisiekėte su Nordlight Home. Deja, pateiktoje informacijoje nėra nieko apie dovanų kuponus, todėl negalime patvirtinti, ar jų siūlome. Galime pasidalinti tuo, ką žinome apie mokėjimus: priimame kortelių mokėjimus, bankines nuorodas ir atidėtą apmokėjimą.  Kolegai, kuri taps jūsų dovanos gavėja, galite įsigyti prekių pagal jos pageidavimus, o pristatymas Lietuvoje trunka 2–4 darbo dienas.  Jeigu reikės pagalbos renkantis, drąsiai rašykite.  Pagarbiai, Nordlight Home support
