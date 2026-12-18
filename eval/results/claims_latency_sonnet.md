# Claim check on fixed cases (2026-12-18)

- **Run:** `scripts/claim_check.py`, 5 run(s) of 1 cases (eval/data/claim_cases.csv), checker `claude-sonnet-5-5`, prompt `1f596481`.
- **Cost:** $0.0453 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 0 of 0 | 0 of 1 | 0 of 0 | 0 | 2834 | 343 |
| 2 | 0 of 0 | 0 of 1 | 0 of 0 | 0 | 2834 | 338 |
| 3 | 0 of 0 | 0 of 1 | 0 of 0 | 0 | 2834 | 348 |
| 4 | 0 of 0 | 0 of 1 | 0 of 0 | 0 | 2834 | 338 |
| 5 | 0 of 0 | 0 of 1 | 0 of 0 | 0 | 2834 | 333 |

**Verdicts that flip between runs:** none.

## Booking lines (change 3)

Over all runs: 5 booking lines in 5 case results; 5 lost their exemption (a number or link), 0 of the booking lines were judged unsupported, 0 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| booking | pass | 5 | 5 |

## Not as expected

None.
