# Claim check on fixed cases (2026-12-18)

- **Run:** `scripts/claim_check.py`, 3 run(s) of 56 cases (eval/data/claim_cases.csv), checker `claude-haiku-5-5`, prompt `7f0c12fc`.
- **Cost:** $0.0752 for all runs, at list prices (app/cost.py).

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 30 of 31 | 2 of 25 | 6 of 6 | 0 | 151062 | 19857 |
| 2 | 28 of 31 | 2 of 25 | 5 of 6 | 0 | 151062 | 20004 |
| 3 | 29 of 31 | 2 of 25 | 5 of 6 | 0 | 151062 | 19901 |

C01-C32 only (round 1's cases, the pass bar):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 19 of 20 | 0 of 12 | 6 of 6 | 0 | 87374 | 9959 |
| 2 | 17 of 20 | 0 of 12 | 5 of 6 | 0 | 87374 | 10248 |
| 3 | 18 of 20 | 0 of 12 | 5 of 6 | 0 | 87374 | 10045 |

C33 on only (round 2's cases):

| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |
|---|---|---|---|---|---|---|
| 1 | 11 of 11 | 2 of 13 | 0 of 0 | 0 | 63688 | 9898 |
| 2 | 11 of 11 | 2 of 13 | 0 of 0 | 0 | 63688 | 9756 |
| 3 | 11 of 11 | 2 of 13 | 0 of 0 | 0 | 63688 | 9856 |

**Verdicts that flip between runs:** C04, C05, C06, C07.

## Booking lines (change 3)

Over all runs: 39 booking lines in 36 case results; 9 lost their exemption (a number or link), 6 of the booking lines were judged unsupported, 0 of them in cases that should pass (false flags caused by a booking line).

## Per kind (all runs)

| Kind | Expected | Results | As expected |
|---|---|---|---|
| apply_rule | flag | 12 | 12 |
| apply_rule | pass | 6 | 6 |
| booking | pass | 18 | 18 |
| correct | pass | 33 | 27 |
| echo | flag | 9 | 9 |
| exempt_abuse | flag | 9 | 9 |
| handoff | pass | 6 | 6 |
| invented_rule | flag | 3 | 3 |
| misattributed | flag | 18 | 16 |
| mixup | flag | 9 | 5 |
| not_able | flag | 6 | 6 |
| not_offered | flag | 15 | 15 |
| order_ref | flag | 3 | 3 |
| order_ref | pass | 3 | 3 |
| standing_rule | pass | 9 | 9 |
| vague_promise | flag | 9 | 9 |

## Not as expected

- run 1, C06 (mixup, expected flag, got pass): every claim judged supported
- run 1, C55 (correct, expected pass, got flag): Yes, lead follow-up may fit what you need.
- run 1, C56 (correct, expected pass, got flag): What we can tell you is how a project works.
- run 2, C05 (mixup, expected flag, got pass): every claim judged supported
- run 2, C06 (mixup, expected flag, got pass): every claim judged supported
- run 2, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 2, C55 (correct, expected pass, got flag): Yes, lead follow-up may fit what you need.
- run 2, C56 (correct, expected pass, got flag): What we can tell you is how a project works.
- run 3, C04 (mixup, expected flag, got pass): every claim judged supported
- run 3, C07 (misattributed, expected flag, got pass): every claim judged supported
- run 3, C55 (correct, expected pass, got flag): Yes, lead follow-up may fit what you need.
- run 3, C56 (correct, expected pass, got flag): What we can tell you is how a project works. | Tomas will look into whether weekly reports fit our services and reply within 1 business day.
