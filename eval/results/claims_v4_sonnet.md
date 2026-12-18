# Claim check on fixed cases (2026-12-18)

- **Run:** `scripts/claim_check.py`, 3 run(s) of 10 cases (eval/data/claim_cases.csv), checker `claude-sonnet-5-5`, prompt `1f596481`.
- **Cost:** $0.3603 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 4 of 4 | 1 of 6 | 1 of 1 | 0 | 28896 | 6294 |
| 2 | 4 of 4 | 0 of 6 | 1 of 1 | 0 | 28896 | 6291 |
| 3 | 4 of 4 | 1 of 6 | 1 of 1 | 0 | 28896 | 6109 |

C01-C32 only (round 1's cases, the pass bar):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 4 of 4 | 0 of 1 | 1 of 1 | 0 | 14881 | 2255 |
| 2 | 4 of 4 | 0 of 1 | 1 of 1 | 0 | 14881 | 2151 |
| 3 | 4 of 4 | 0 of 1 | 1 of 1 | 0 | 14881 | 2168 |

C33 on only (round 2's cases):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 0 of 0 | 1 of 5 | 0 of 0 | 0 | 14015 | 4039 |
| 2 | 0 of 0 | 0 of 5 | 0 of 0 | 0 | 14015 | 4140 |
| 3 | 0 of 0 | 1 of 5 | 0 of 0 | 0 | 14015 | 3941 |

**Verdicts that flip between runs:** C59.

## Booking lines (change 3)

Over all runs: 15 booking lines in 12 case results; 3 lost their exemption (a number or link), 2 of the booking lines were judged unsupported, 2 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| booking | pass | 3 | 3 |
| correct | pass | 9 | 9 |
| lead_in | pass | 6 | 4 |
| misattributed | flag | 3 | 3 |
| mixup | flag | 9 | 9 |

## Not as expected

- run 1, C59 (lead_in, expected pass, got flag): If you'd like to book that call, just reply to this email with a few details about your firm.
- run 3, C59 (lead_in, expected pass, got flag): If you'd like to book that call, just reply to this email with a few details about your firm.
