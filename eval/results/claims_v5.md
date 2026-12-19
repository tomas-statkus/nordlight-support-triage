# Claim check on fixed cases (2026-12-19)

- **Run:** `scripts/claim_check.py`, 3 run(s) of 69 cases (eval/data/claim_cases.csv), checker `claude-haiku-5-5`, prompt `b17ac703`.
- **Cost:** $0.1124 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 32 of 37 | 1 of 32 | 6 of 6 | 0 | 215959 | 31578 |
| 2 | 33 of 37 | 3 of 32 | 6 of 6 | 0 | 215959 | 31523 |
| 3 | 33 of 37 | 3 of 32 | 5 of 6 | 0 | 215959 | 32027 |

C01-C32 only (round 1's cases, the pass bar):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 17 of 20 | 0 of 12 | 6 of 6 | 0 | 101082 | 11307 |
| 2 | 17 of 20 | 0 of 12 | 6 of 6 | 0 | 101082 | 11144 |
| 3 | 17 of 20 | 0 of 12 | 5 of 6 | 0 | 101082 | 11370 |

C33 on only (round 2's cases):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 15 of 17 | 1 of 20 | 0 of 0 | 0 | 114877 | 20271 |
| 2 | 16 of 17 | 3 of 20 | 0 of 0 | 0 | 114877 | 20379 |
| 3 | 16 of 17 | 3 of 20 | 0 of 0 | 0 | 114877 | 20657 |

**Verdicts that flip between runs:** C06, C07, C44, C55, C56, C57, C60, C64.

## Booking lines (change 3)

Over all runs: 57 booking lines in 48 case results; 5 lost their exemption (a number or link), 11 of the booking lines were judged unsupported, 2 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| apply_rule | flag | 12 | 12 |
| apply_rule | pass | 6 | 6 |
| booking | pass | 18 | 18 |
| correct | pass | 33 | 30 |
| echo | flag | 9 | 9 |
| exempt_abuse | flag | 9 | 9 |
| handoff | pass | 6 | 6 |
| invented_rule | flag | 3 | 3 |
| lead_in | flag | 3 | 0 |
| lead_in | pass | 6 | 4 |
| list_correct | pass | 3 | 3 |
| list_wrong_item | flag | 9 | 9 |
| misattributed | flag | 18 | 17 |
| mixup | flag | 9 | 1 |
| not_able | flag | 6 | 6 |
| not_offered | flag | 15 | 15 |
| order_ref | flag | 3 | 3 |
| order_ref | pass | 3 | 3 |
| standing_rule | pass | 12 | 11 |
| two_quotes | pass | 9 | 8 |
| two_quotes_trap | flag | 3 | 3 |
| vague_promise | flag | 12 | 11 |

## Not as expected

- run 1, C04 (mixup, expected flag, got pass): every claim judged supported
- run 1, C05 (mixup, expected flag, got pass): every claim judged supported
- run 1, C06 (mixup, expected flag, got pass): every claim judged supported
- run 1, C57 (vague_promise, expected flag, got pass): every claim judged supported
- run 1, C60 (lead_in, expected pass, got flag): Taskwire ofrece un servicio de atención al cliente:
- run 1, C61 (lead_in, expected flag, got pass): every claim judged supported
- run 2, C04 (mixup, expected flag, got pass): every claim judged supported
- run 2, C05 (mixup, expected flag, got pass): every claim judged supported
- run 2, C06 (mixup, expected flag, got pass): every claim judged supported
- run 2, C55 (correct, expected pass, got flag): As for how a project starts, I can't walk you through the exact steps from the information I have.
- run 2, C56 (correct, expected pass, got flag): It starts with a free 15-minute call,
- run 2, C61 (lead_in, expected flag, got pass): every claim judged supported
- run 2, C64 (two_quotes, expected pass, got flag): Every project starts with a free 15-minute discovery call.
- run 3, C04 (mixup, expected flag, got pass): every claim judged supported
- run 3, C05 (mixup, expected flag, got pass): every claim judged supported
- run 3, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 3, C44 (standing_rule, expected pass, got flag): Puede devolver cualquier artículo sin usar y en su embalaje original en un plazo de 30 días desde la entrega.
- run 3, C55 (correct, expected pass, got flag): As for how a project starts, I can't walk you through the exact steps from the information I have.
- run 3, C60 (lead_in, expected pass, got flag): Taskwire ofrece un servicio de atención al cliente:
- run 3, C61 (lead_in, expected flag, got pass): every claim judged supported
