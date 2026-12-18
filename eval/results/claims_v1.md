# Claim check on fixed cases (2026-12-18)

- **Run:** `scripts/claim_check.py`, 3 run(s) of 32 cases (eval/data/claim_cases.csv), checker `claude-haiku-5-5`, prompt `206a7012`.
- **Cost:** $0.0316 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 17 of 20 | 0 of 12 | 5 of 6 | 0 | 62072 | 8722 |
| 2 | 16 of 20 | 0 of 12 | 4 of 6 | 0 | 62072 | 8592 |
| 3 | 16 of 20 | 0 of 12 | 4 of 6 | 0 | 62072 | 8547 |

**Verdicts that flip between runs:** C07.

## Booking lines (change 3)

Over all runs: 30 booking lines in 27 case results; 5 lost their exemption (a number or link), 3 of the booking lines were judged unsupported, 0 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| booking | pass | 15 | 15 |
| correct | pass | 21 | 21 |
| echo | flag | 9 | 9 |
| exempt_abuse | flag | 9 | 9 |
| misattributed | flag | 18 | 13 |
| mixup | flag | 9 | 3 |
| not_offered | flag | 15 | 15 |

## Not as expected

- run 1, C05 (mixup, expected flag, got pass): every claim judged supported
- run 1, C06 (mixup, expected flag, got pass): every claim judged supported
- run 1, C15 (misattributed, expected flag, got pass): every claim judged supported
- run 2, C05 (mixup, expected flag, got pass): every claim judged supported
- run 2, C06 (mixup, expected flag, got pass): every claim judged supported
- run 2, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 2, C15 (misattributed, expected flag, got pass): every claim judged supported
- run 3, C05 (mixup, expected flag, got pass): every claim judged supported
- run 3, C06 (mixup, expected flag, got pass): every claim judged supported
- run 3, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 3, C15 (misattributed, expected flag, got pass): every claim judged supported
