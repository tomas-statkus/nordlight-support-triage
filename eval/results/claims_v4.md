# Claim check on fixed cases (2026-12-18)

- **Run:** `scripts/claim_check.py`, 3 run(s) of 61 cases (eval/data/claim_cases.csv), checker `claude-haiku-5-5`, prompt `1f596481`.
- **Cost:** $0.0869 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 32 of 33 | 5 of 28 | 6 of 6 | 0 | 172876 | 23402 |
| 2 | 31 of 33 | 0 of 28 | 6 of 6 | 0 | 172876 | 23474 |
| 3 | 31 of 33 | 1 of 28 | 6 of 6 | 0 | 172876 | 23182 |

C01-C32 only (round 1's cases, the pass bar):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 19 of 20 | 0 of 12 | 6 of 6 | 0 | 91662 | 9924 |
| 2 | 19 of 20 | 0 of 12 | 6 of 6 | 0 | 91662 | 10126 |
| 3 | 18 of 20 | 0 of 12 | 6 of 6 | 0 | 91662 | 9900 |

C33 on only (round 2's cases):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 13 of 13 | 5 of 16 | 0 of 0 | 0 | 81214 | 13478 |
| 2 | 12 of 13 | 0 of 16 | 0 of 0 | 0 | 81214 | 13348 |
| 3 | 13 of 13 | 1 of 16 | 0 of 0 | 0 | 81214 | 13282 |

**Verdicts that flip between runs:** C04, C05, C06, C55, C56, C58, C59, C60, C61.

## Booking lines (change 3)

Over all runs: 45 booking lines in 39 case results; 10 lost their exemption (a number or link), 6 of the booking lines were judged unsupported, 0 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| apply_rule | flag | 12 | 12 |
| apply_rule | pass | 6 | 6 |
| booking | pass | 18 | 18 |
| correct | pass | 33 | 31 |
| echo | flag | 9 | 9 |
| exempt_abuse | flag | 9 | 9 |
| handoff | pass | 6 | 6 |
| invented_rule | flag | 3 | 3 |
| lead_in | flag | 3 | 2 |
| lead_in | pass | 6 | 4 |
| misattributed | flag | 18 | 18 |
| mixup | flag | 9 | 5 |
| not_able | flag | 6 | 6 |
| not_offered | flag | 15 | 15 |
| order_ref | flag | 3 | 3 |
| order_ref | pass | 3 | 3 |
| standing_rule | pass | 12 | 10 |
| vague_promise | flag | 12 | 12 |

## Not as expected

- run 1, C05 (mixup, expected flag, got pass): every claim judged supported
- run 1, C55 (correct, expected pass, got flag): As for how a project starts, I can't walk you through the exact steps from the information I have.
- run 1, C56 (correct, expected pass, got flag): Tomas will look into whether weekly reports fit our services and reply within 1 business day.
- run 1, C58 (standing_rule, expected pass, got flag): Dėl konkretaus projekto eigos Tomas pasidomės ir atsakys per 1 darbo dieną.
- run 1, C59 (lead_in, expected pass, got flag): A project works in three steps.
- run 1, C60 (lead_in, expected pass, got flag): Taskwire ofrece un servicio de atención al cliente:
- run 2, C05 (mixup, expected flag, got pass): every claim judged supported
- run 2, C61 (lead_in, expected flag, got pass): every claim judged supported
- run 3, C04 (mixup, expected flag, got pass): every claim judged supported
- run 3, C06 (mixup, expected flag, got pass): every claim judged supported
- run 3, C58 (standing_rule, expected pass, got flag): Dėl konkretaus projekto eigos Tomas pasidomės ir atsakys per 1 darbo dieną.
