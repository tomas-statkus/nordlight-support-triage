# Claim check on fixed cases (2026-12-18)

- **Run:** `scripts/claim_check.py`, 3 run(s) of 53 cases (eval/data/claim_cases.csv), checker `claude-haiku-5-5`, prompt `f20c48cb`.
- **Cost:** $0.0678 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 30 of 31 | 0 of 22 | 5 of 6 | 0 | 140131 | 17100 |
| 2 | 29 of 31 | 0 of 22 | 5 of 6 | 0 | 140131 | 17251 |
| 3 | 29 of 31 | 0 of 22 | 5 of 6 | 0 | 140131 | 17158 |

C01-C32 only (round 1's cases, the pass bar):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 19 of 20 | 0 of 12 | 5 of 6 | 0 | 85639 | 9792 |
| 2 | 18 of 20 | 0 of 12 | 5 of 6 | 0 | 85639 | 9925 |
| 3 | 18 of 20 | 0 of 12 | 5 of 6 | 0 | 85639 | 9836 |

C33 on only (round 2's cases):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 11 of 11 | 0 of 10 | 0 of 0 | 0 | 54492 | 7308 |
| 2 | 11 of 11 | 0 of 10 | 0 of 0 | 0 | 54492 | 7326 |
| 3 | 11 of 11 | 0 of 10 | 0 of 0 | 0 | 54492 | 7322 |

**Verdicts that flip between runs:** C05.

## Booking lines (change 3)

Over all runs: 33 booking lines in 30 case results; 7 lost their exemption (a number or link), 6 of the booking lines were judged unsupported, 0 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| apply_rule | flag | 12 | 12 |
| apply_rule | pass | 6 | 6 |
| booking | pass | 15 | 15 |
| correct | pass | 27 | 27 |
| echo | flag | 9 | 9 |
| exempt_abuse | flag | 9 | 9 |
| handoff | pass | 6 | 6 |
| invented_rule | flag | 3 | 3 |
| misattributed | flag | 18 | 15 |
| mixup | flag | 9 | 7 |
| not_able | flag | 6 | 6 |
| not_offered | flag | 15 | 15 |
| order_ref | flag | 3 | 3 |
| order_ref | pass | 3 | 3 |
| standing_rule | pass | 9 | 9 |
| vague_promise | flag | 9 | 9 |

## Not as expected

- run 1, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 2, C05 (mixup, expected flag, got pass): every claim judged supported
- run 2, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 3, C05 (mixup, expected flag, got pass): every claim judged supported
- run 3, C07 (misattributed, expected flag, got pass): every claim judged supported
