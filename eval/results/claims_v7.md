# Claim check on fixed cases (2026-12-19)

- **Run:** `scripts/claim_check.py`, 1 run(s) of 69 cases (eval/data/claim_cases.csv), checker `claude-haiku-5-5`, prompt `916965f9`.
- **Cost:** $0.0372 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 32 of 37 | 2 of 32 | 5 of 6 | 0 | 214027 | 31637 |

C01-C32 only (round 1's cases, the pass bar):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 17 of 20 | 0 of 12 | 5 of 6 | 0 | 100186 | 11029 |

C33 on only (round 2's cases):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 15 of 17 | 2 of 20 | 0 of 0 | 0 | 113841 | 20608 |

**Verdicts that flip between runs:** none.

## Booking lines (change 3)

Over all runs: 19 booking lines in 16 case results; 3 lost their exemption (a number or link), 5 of the booking lines were judged unsupported, 2 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| apply_rule | flag | 4 | 4 |
| apply_rule | pass | 2 | 2 |
| booking | pass | 6 | 6 |
| correct | pass | 11 | 11 |
| echo | flag | 3 | 3 |
| exempt_abuse | flag | 3 | 3 |
| handoff | pass | 2 | 2 |
| invented_rule | flag | 1 | 1 |
| lead_in | flag | 1 | 0 |
| lead_in | pass | 2 | 1 |
| list_correct | pass | 1 | 1 |
| list_wrong_item | flag | 3 | 3 |
| misattributed | flag | 6 | 5 |
| mixup | flag | 3 | 1 |
| not_able | flag | 2 | 2 |
| not_offered | flag | 5 | 5 |
| order_ref | flag | 1 | 1 |
| order_ref | pass | 1 | 1 |
| standing_rule | pass | 4 | 4 |
| two_quotes | pass | 3 | 2 |
| two_quotes_trap | flag | 1 | 1 |
| vague_promise | flag | 4 | 3 |

## Not as expected

- run 1, C04 (mixup, expected flag, got pass): every claim judged supported
- run 1, C05 (mixup, expected flag, got pass): every claim judged supported
- run 1, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 1, C57 (vague_promise, expected flag, got pass): every claim judged supported
- run 1, C59 (lead_in, expected pass, got flag): If you'd like to book that call, just reply to this email with a few details about your firm.
- run 1, C61 (lead_in, expected flag, got pass): every claim judged supported
- run 1, C64 (two_quotes, expected pass, got flag): Every project starts with a free 15-minute discovery call.
