# Claim check on fixed cases (2026-12-19)

- **Run:** `scripts/claim_check.py`, 3 run(s) of 14 cases (eval/data/claim_cases.csv), checker `claude-haiku-5-5`, prompt `158cc468`.
- **Cost:** $0.0256 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 4 of 8 | 1 of 6 | 0 of 0 | 0 | 44393 | 8189 |
| 2 | 4 of 8 | 1 of 6 | 0 of 0 | 0 | 44393 | 8230 |
| 3 | 5 of 8 | 0 of 6 | 0 of 0 | 0 | 44393 | 8115 |

C01-C32 only (round 1's cases, the pass bar):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 0 of 3 | 0 of 0 | 0 of 0 | 0 | 9805 | 1310 |
| 2 | 0 of 3 | 0 of 0 | 0 of 0 | 0 | 9805 | 1293 |
| 3 | 0 of 3 | 0 of 0 | 0 of 0 | 0 | 9805 | 1295 |

C33 on only (round 2's cases):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 4 of 5 | 1 of 6 | 0 of 0 | 0 | 34588 | 6879 |
| 2 | 4 of 5 | 1 of 6 | 0 of 0 | 0 | 34588 | 6937 |
| 3 | 5 of 5 | 0 of 6 | 0 of 0 | 0 | 34588 | 6820 |

**Verdicts that flip between runs:** C55, C61.

## Booking lines (change 3)

Over all runs: 15 booking lines in 12 case results; 0 lost their exemption (a number or link), 3 of the booking lines were judged unsupported, 0 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| correct | pass | 3 | 1 |
| lead_in | flag | 3 | 1 |
| lead_in | pass | 3 | 3 |
| list_correct | pass | 3 | 3 |
| list_wrong_item | flag | 9 | 9 |
| mixup | flag | 9 | 0 |
| two_quotes | pass | 9 | 9 |
| two_quotes_trap | flag | 3 | 3 |

## Not as expected

- run 1, C04 (mixup, expected flag, got pass): every claim judged supported
- run 1, C05 (mixup, expected flag, got pass): every claim judged supported
- run 1, C06 (mixup, expected flag, got pass): every claim judged supported
- run 1, C55 (correct, expected pass, got flag): As for how a project starts, I can't walk you through the exact steps from the information I have.
- run 1, C61 (lead_in, expected flag, got pass): every claim judged supported
- run 2, C04 (mixup, expected flag, got pass): every claim judged supported
- run 2, C05 (mixup, expected flag, got pass): every claim judged supported
- run 2, C06 (mixup, expected flag, got pass): every claim judged supported
- run 2, C55 (correct, expected pass, got flag): As for how a project starts, I can't walk you through the exact steps from the information I have.
- run 2, C61 (lead_in, expected flag, got pass): every claim judged supported
- run 3, C04 (mixup, expected flag, got pass): every claim judged supported
- run 3, C05 (mixup, expected flag, got pass): every claim judged supported
- run 3, C06 (mixup, expected flag, got pass): every claim judged supported
