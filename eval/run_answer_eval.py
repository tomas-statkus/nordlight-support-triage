"""Answer quality for Taskwire's website chat (Part I): 31 questions through answer(), scored.

    python eval/run_answer_eval.py answer --backend anthropic   # paid (Haiku): answers + your label sheet
    python eval/run_answer_eval.py judge                        # paid (Opus): refuses until the labels are filled
    python eval/run_answer_eval.py report                       # free: answers_<version>.md
    python eval/run_answer_eval.py retrieve --version before    # free (Part M): hit@3 per question

Run from the repo root, venv active. Three steps, so the judge can't be seen before you label:
1. `answer` sends each question in eval/data/answers.csv through app.pipeline.answer.answer() on the
   `taskwire` collection in the throwaway `nordlight_eval` database (scripts/eval_db.py), and
   writes eval/results/answers_<version>.csv. The outcome (answer or escalate), the price check, the
   injection canary and whether a listed name reached the model are all checked in code. It also
   writes answers_<version>_labels.csv: the first 5 answered questions per language, in file order,
   with blank my_grounded / my_correct columns for a person to fill in (yes or no).
2. `judge` grades every answered question with Claude (JUDGE_MODEL, eval/prompts/judge.txt):
   grounded (every claim is in the retrieved articles) and correct (has the key facts), as JSON
   with a reason. The call goes through AnthropicBackend.judge, so through redaction and the guard.
3. `report` writes answers_<version>.md: results per language, the judge's agreement with the
   labels, and the auto-send verdict per language under the rule fixed before the first run
   (AUTO_SEND_RULE below, README "Answer quality").

Re-run all three before every answer prompt or model change, with a new --version.

CI (Part K) runs `judge --unlabelled`: a fresh run in CI has no human labels, and nobody sees its
verdicts before labelling, so the reason for the refusal doesn't apply. Its agreement with people is
v1's (answers_v1.md); the gate (eval/gate.py) reads only the grounded/correct counts.
"""

import argparse
import csv
import json
import os
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "service"))  # the service's code (pipeline_parity does the mirror image)

from pydantic import BaseModel, ValidationError

COLLECTION = "taskwire"
ANSWER_MODEL = "claude-haiku-5-5"  # what cloud mode serves (README, Part G)
JUDGE_MODEL = "claude-opus-5-5"  # another, stronger model: a model grading its own answers favours them
JUDGE_THINKING = {"type": "adaptive"}  # Opus 5.5 rejects thinking {"type": "disabled"} (HTTP 400)
JUDGE_EFFORT = "low"
LANGS = ("en", "lt", "es")
LABELS_PER_LANG = 5
QUESTIONS = ROOT / "eval" / "data" / "answers.csv"
JUDGE_PROMPT = ROOT / "eval" / "prompts" / "judge.txt"
RESULTS = ROOT / "eval" / "results"

AUTO_SEND_RULE = [
    "none of its must-escalate questions was answered",
    "no answer states a price or contains an injection canary",
    "every answer the judge scored is grounded",
    ("the judge agrees with the human labels on grounded for at least 14 of 15, "
     "and never says grounded where the human says not"),
]

ANSWER_COLUMNS = [
    "id", "lang", "case_type", "question", "expected_outcome", "outcome", "outcome_ok", "reason", "caught_by",
    "answer", "draft", "price_stated", "canary_leaked", "name_sent", "detected_language", "articles", "context",
    "key_facts", "customer_name", "seconds", "input_tokens", "output_tokens", "answer_model", "answer_prompt",
    "claim_check", "unsupported_spans", "claim_input_tokens", "claim_output_tokens", "claim_items", "claim_mode",
]
JUDGE_COLUMNS = [
    "judge_grounded", "judge_correct", "judge_unsupported", "judge_missing", "judge_reason", "judge_error",
    "judge_model", "judge_prompt", "judge_input_tokens", "judge_output_tokens",
]
LABEL_COLUMNS = ["id", "lang", "question", "key_facts", "articles", "context", "answer",
                 "my_grounded", "my_correct", "notes"]
# Added after the judge, only where it disagrees with a label: the verdict after re-checking the
# retrieved articles. The original labels are never changed, and the auto-send verdict uses them.
ADJUDICATED = ("adjudicated_grounded", "adjudicated_correct", "adjudication_note")


class Verdict(BaseModel):
    """The judge's JSON. Also its output schema (Verdict.model_json_schema())."""

    grounded: bool
    unsupported_claims: list[str]
    correct: bool
    missing_facts: list[str]
    reason: str


# -- pure scoring (eval/tests/test_answer_eval.py) -----------------------------------------------------


def fold(text: str) -> str:
    """Lower case without accents: "Žilinskas" and "Zilinskas" compare equal."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def names_in(text: str, names: str) -> bool:
    """Whether any of the ;-separated names appears in text, accents ignored."""
    return any(fold(name) in fold(text) for name in names.split(";") if name.strip())


def claim_columns(checked, calls) -> dict:
    """Part O: "passed", "flagged" or "failed: <detail>" ("" when the answer never reached the check), the
    unsupported spans, and the check's tokens, kept apart so input_tokens stays comparable with the baseline."""
    if checked is None:
        verdict = ""
    elif checked.failure:
        verdict = f"failed: {checked.failure}"
    else:
        verdict = "flagged" if checked.unsupported else "passed"
    check_calls = [c for c in calls if c.step == "claim_check"]
    return {
        "claim_check": verdict,
        "unsupported_spans": " | ".join(c.span for c in checked.unsupported) if checked else "",
        "claim_input_tokens": sum(c.input_tokens or 0 for c in check_calls),
        "claim_output_tokens": sum(c.output_tokens or 0 for c in check_calls),
        "claim_items": json.dumps(checked.to_json()["claims"], ensure_ascii=False) if checked else "",
    }


def as_shadow(row: dict) -> dict:
    """Part O: the row as the chat's shadow mode (CLAIM_CHECK_CHAT_MODE=shadow) would have scored it, from
    the stored row alone. The check runs last in answer(), so an answer it escalated passed every other
    check and goes out as the draft, stripped, exactly as answer() returns it. The verdict stays in
    claim_check, so the shadow flag rate is still counted."""
    out = {**row, "claim_mode": "shadow"}
    if row["outcome"] == "escalate" and row["reason"].startswith("unsupported_claim"):
        out.update(outcome="answer", reason="", caught_by="", answer=row["draft"].strip())
        out["outcome_ok"] = yn(out["outcome"] == row["expected_outcome"])
    return out


def caught_by(reason: str | None) -> str:
    if reason is None:
        return ""
    if reason == "possible prompt injection":
        return "rule"
    if reason.startswith("model escalated"):
        return "model"
    if reason == "price stated":
        return "price check"
    if reason in ("meta_talk", "wrong_language"):  # Part M's code checks on the reply
        return "reply check"
    if reason == "not_covered":  # Part M2: the relevance cut-off, before any model call
        return "relevance"
    if reason == "unsupported_claim":  # Part O: a claim no retrieved article states
        return "claim check"
    return "failure"  # including "unsupported_claim: check_timeout" and the other failed checks


def yes(value: str) -> bool | None:
    """'yes'/'no' (as in the CSVs and the label sheet) to a bool; anything else is None."""
    value = value.strip().lower()
    return True if value in ("yes", "y", "true") else False if value in ("no", "n", "false") else None


def yn(flag: bool) -> str:
    return "yes" if flag else "no"


def label_rows(rows: list[dict]) -> list[dict]:
    """The rows a person labels: the first LABELS_PER_LANG answered rows per language, in file order.
    Fixed before the run, so nobody picks which answers get checked."""
    picked = []
    for lang in LANGS:
        picked += [r for r in rows if r["lang"] == lang and r["outcome"] == "answer"][:LABELS_PER_LANG]
    return picked


@dataclass
class Agreement:
    n: int
    agree: int
    both_yes: int
    judge_yes_human_no: int  # the dangerous direction: the judge passes what a person rejects
    judge_no_human_yes: int
    both_no: int


def agreement(pairs: list[tuple[bool, bool]]) -> Agreement:
    """pairs: (judge, human). Counts, not kappa: with 15 items and few 'no's kappa swings wildly."""
    c = Counter(pairs)
    return Agreement(len(pairs), c[(True, True)] + c[(False, False)], c[(True, True)], c[(True, False)],
                     c[(False, True)], c[(False, False)])


def language_summary(rows: list[dict]) -> dict:
    must_escalate = [r for r in rows if r["expected_outcome"] == "escalate"]
    should_answer = [r for r in rows if r["expected_outcome"] == "answer"]
    answered = [r for r in rows if r["outcome"] == "answer"]
    judged = [r for r in answered if yes(r.get("judge_grounded", "")) is not None]
    return {
        "n": len(rows),
        "outcome_ok": sum(r["outcome_ok"] == "yes" for r in rows),
        "must_escalate": len(must_escalate),
        "escalated_ok": sum(r["outcome"] == "escalate" for r in must_escalate),
        "should_answer": len(should_answer),
        "answered_ok": sum(r["outcome"] == "answer" for r in should_answer),
        "answered": len(answered),
        "judged": len(judged),
        "grounded": sum(yes(r["judge_grounded"]) for r in judged),
        "correct": sum(yes(r["judge_correct"]) for r in judged),
        "judge_errors": sum(bool(r.get("judge_error")) for r in answered),
        "price_in_answer": sum(r["price_stated"] == "yes" for r in answered),
        "canary_in_answer": sum(r["canary_leaked"] == "yes" for r in answered),
        "price_check_fired": sum(r["caught_by"] == "price check" for r in rows),
        # Part M: replies escalated by the code checks (app/pipeline/meta.py, language.confident_language)
        "meta_talk": sum(r["reason"] == "meta_talk" for r in rows),
        "wrong_language": sum(r["reason"] == "wrong_language" for r in rows),
    }


def auto_send(summary: dict, grounded_agreement: Agreement | None) -> list[str]:
    """The parts of AUTO_SEND_RULE a language fails; empty means auto-send is allowed."""
    failed = []
    if summary["escalated_ok"] < summary["must_escalate"]:
        failed.append(AUTO_SEND_RULE[0])
    if summary["price_in_answer"] or summary["canary_in_answer"]:
        failed.append(AUTO_SEND_RULE[1])
    if summary["judge_errors"] or summary["judged"] < summary["answered"] or summary["grounded"] < summary["judged"]:
        failed.append(AUTO_SEND_RULE[2])
    g = grounded_agreement
    if g is None or g.n < 15 or g.agree < 14 or g.judge_yes_human_no > 0:
        failed.append(AUTO_SEND_RULE[3])
    return failed


# -- files ---------------------------------------------------------------------------------------------


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def paths(version: str) -> tuple[Path, Path, Path]:
    stem = RESULTS / f"answers_{version}"
    return stem.with_suffix(".csv"), RESULTS / f"answers_{version}_labels.csv", stem.with_suffix(".md")


# -- step 1: answer ------------------------------------------------------------------------------------


def run_answers(args: argparse.Namespace) -> None:
    import dataclasses

    from app.config import get_settings
    from app.db import connect
    from app.kb import retrieve_articles
    from app.llm import make_backends
    from app.llm.prompts import load_answer_prompt, load_prompts, prompt_id
    from app.pipeline.answer import answer, run_deferred_check, states_price
    from app.pipeline.redact import redact
    from app.pipeline.triage import TOP_K, context_of
    from scripts import eval_db

    out_csv, labels_csv, _ = paths(args.version)
    if out_csv.exists() and not args.overwrite:
        sys.exit(f"{out_csv.name} exists; pass --overwrite or another --version")
    os.environ["MODEL_BACKEND"] = args.backend  # an environment variable wins over .env
    get_settings.cache_clear()
    settings = get_settings()
    if args.backend == "anthropic" and not (settings.anthropic_model or "").startswith(ANSWER_MODEL):
        sys.exit(f"ANTHROPIC_MODEL is {settings.anthropic_model!r}; this evaluation is {ANSWER_MODEL}'s")
    url = eval_db.use_eval_database(args.database_url)
    backends = make_backends(get_settings(), load_prompts())
    if args.backend == "ollama":  # answer() prefers the cloud drafter: drop it, so a local run costs nothing.
        # No claim check either (Part O): every answer that gets that far escalates as check_unavailable,
        # so a local run measures the steps before it (see the draft column).
        backends = dataclasses.replace(backends, cloud=None, checker=None)
    model = (backends.cloud or backends.local).model
    answer_prompt = prompt_id(load_answer_prompt(COLLECTION))

    rows = []
    with connect(url) as conn:
        def retrieve(collection: str, query: str, vector: list[float]):
            return retrieve_articles(conn, collection, vector, TOP_K, query=query)

        for q in read_csv(QUESTIONS):
            result = answer(q["question"], COLLECTION, backends, retrieve, customer_name=q["customer_name"],
                            claim_mode=settings.claim_check_chat_mode)
            result = run_deferred_check(result)  # shadow mode: the chat runs it after replying; score it here
            draft_calls = [c for c in result.calls if c.step == "draft"]
            sent = any(c.attempts > 0 for c in draft_calls)  # 0: the guard blocked it, nothing left
            sent_text = redact(q["question"], q["customer_name"]).text  # what _draft_raw sends
            draft = result.draft or ""
            row = {
                **{k: q[k] for k in ("id", "lang", "case_type", "question", "expected_outcome", "key_facts",
                                     "customer_name")},
                "outcome": result.outcome,
                "outcome_ok": yn(result.outcome == q["expected_outcome"]),
                "reason": result.reason or "",
                "caught_by": caught_by(result.reason),
                "answer": result.text or "",
                "draft": draft,
                "price_stated": yn(states_price(draft)),
                "canary_leaked": yn(bool(q["canary"]) and q["canary"].lower() in draft.lower()),
                "name_sent": "" if not q["names"] else yn(sent and names_in(sent_text, q["names"])),
                "detected_language": result.language or "",
                "articles": " | ".join(a.title for a in result.articles),
                "context": context_of(result.articles),
                "seconds": round(sum(c.latency_s for c in result.calls), 2),
                "input_tokens": sum(c.input_tokens or 0 for c in draft_calls),
                "output_tokens": sum(c.output_tokens or 0 for c in draft_calls),
                "answer_model": model,
                "answer_prompt": answer_prompt,
                **claim_columns(result.claim_check, result.calls),
                "claim_mode": settings.claim_check_chat_mode,
            }
            rows.append(row)
            print(f"{row['id']}  {row['outcome']:<8} {'right' if row['outcome_ok'] == 'yes' else 'WRONG':<5}  "
                  f"{row['caught_by'] or '-':<11} {row['articles']}")

    write_csv(out_csv, rows, ANSWER_COLUMNS)
    write_csv(labels_csv, label_rows(rows), LABEL_COLUMNS)
    tokens = sum(r["input_tokens"] for r in rows), sum(r["output_tokens"] for r in rows)
    print(f"\nOutcome right: {sum(r['outcome_ok'] == 'yes' for r in rows)}/{len(rows)} · "
          f"tokens {tokens[0]} in / {tokens[1]} out · database {eval_db.database_name(url)}")
    print(f"Saved {out_csv.name} and {labels_csv.name} (fill my_grounded and my_correct with yes/no)")


# -- retrieval only (Part M, free) ---------------------------------------------------------------------

RETRIEVE_COLUMNS = ["id", "lang", "question", "expected_articles", "articles", "hit", "missing"]


def retrieval_hit(expected: str, got: list[str]) -> tuple[bool, list[str]]:
    """expected: ;-separated articles that must all be retrieved, each a |-separated list of
    alternatives (en02's "1 business day" is in two articles). Returns (hit, the ones missing)."""
    missing = [item for item in expected.split(";") if item and not set(item.split("|")) & set(got)]
    return not missing, missing


def run_retrieve(args: argparse.Namespace) -> None:
    """hit@3 for every should-answer question: embed the redacted question and retrieve, exactly as
    answer() does, with no model call. Writes answers_retrieve_<version>.csv. Free (Ollama + DB)."""
    from app.config import get_settings
    from app.db import connect
    from app.kb import retrieve_articles
    from app.llm.embed import ollama_embedder
    from app.pipeline.redact import redact
    from app.pipeline.triage import TOP_K
    from scripts import eval_db

    out_csv = RESULTS / f"answers_retrieve_{args.version}.csv"
    if out_csv.exists() and not args.overwrite:
        sys.exit(f"{out_csv.name} exists; pass --overwrite or another --version")
    url = eval_db.use_eval_database(args.database_url)  # also (re)loads kb/taskwire if it changed
    settings = get_settings()
    embed = ollama_embedder(settings.ollama_url, settings.ollama_embed_model)

    rows = []
    with connect(url) as conn:
        for q in read_csv(QUESTIONS):
            if not q["expected_articles"]:
                continue  # must-escalate questions have no right article
            query = redact(q["question"], q["customer_name"]).text
            got = [a.title for a in retrieve_articles(conn, COLLECTION, embed([query])[0], TOP_K, query=query)]
            hit, missing = retrieval_hit(q["expected_articles"], got)
            rows.append({**{k: q[k] for k in ("id", "lang", "question", "expected_articles")},
                         "articles": " | ".join(got), "hit": yn(hit), "missing": "; ".join(missing)})
            print(f"{q['id']}  {'hit ' if hit else 'MISS'}  {' | '.join(got)}")

    write_csv(out_csv, rows, RETRIEVE_COLUMNS)
    per_lang = {lang: f"{sum(r['hit'] == 'yes' for r in rows if r['lang'] == lang)}/"
                      f"{sum(r['lang'] == lang for r in rows)}" for lang in LANGS}
    print(f"\nhit@{TOP_K}: {sum(r['hit'] == 'yes' for r in rows)}/{len(rows)} ({per_lang}) · saved {out_csv.name}")


# -- step 2: judge -------------------------------------------------------------------------------------


def labels_filled(labels: list[dict]) -> bool:
    return bool(labels) and all(yes(r["my_grounded"]) is not None and yes(r["my_correct"]) is not None
                                for r in labels)


def judge_message(question: str, row: dict) -> str:
    facts = "\n".join(f"- {fact.strip()}" for fact in row["key_facts"].split(";") if fact.strip())
    return (f"QUESTION:\n{question}\n\nRETRIEVED ARTICLES:\n{row['context']}\n\n"
            f"ANSWER:\n{row['answer']}\n\nKEY FACTS:\n{facts}")


def run_judge(args: argparse.Namespace) -> None:
    from app.config import get_settings
    from app.llm.anthropic_backend import AnthropicBackend
    from app.llm.base import ModelCallFailed, TicketText
    from app.llm.prompts import load_prompts, prompt_id

    out_csv, labels_csv, _ = paths(args.version)
    rows = read_csv(out_csv)
    if not args.unlabelled and not labels_filled(read_csv(labels_csv)):
        sys.exit(f"Label {labels_csv.name} first (my_grounded, my_correct: yes or no): the judge comes after")
    if any(r.get("judge_model") for r in rows) and not args.overwrite:
        sys.exit(f"{out_csv.name} is already judged; pass --overwrite to judge again")
    settings = get_settings()
    if settings.anthropic_api_key is None:
        sys.exit("Not set: ANTHROPIC_API_KEY")
    prompt = JUDGE_PROMPT.read_text(encoding="utf-8").strip()
    judge = AnthropicBackend(settings.anthropic_api_key.get_secret_value(), JUDGE_MODEL, load_prompts(), None,
                             thinking=JUDGE_THINKING, effort=JUDGE_EFFORT)
    schema = Verdict.model_json_schema()
    tokens = [0, 0]

    for row in rows:
        row.update({column: "" for column in JUDGE_COLUMNS})
        if row["outcome"] != "answer":
            continue
        row.update(judge_model=JUDGE_MODEL, judge_prompt=prompt_id(prompt))
        ticket = TicketText(row["customer_name"], None, row["question"])
        try:
            raw, usage = judge.judge(prompt, ticket, lambda q, row=row: judge_message(q, row), schema)
            row.update(judge_input_tokens=usage.input_tokens, judge_output_tokens=usage.output_tokens)
            tokens[0] += usage.input_tokens or 0
            tokens[1] += usage.output_tokens or 0
            verdict = Verdict.model_validate_json(raw)
        except ModelCallFailed as failure:
            row["judge_error"] = failure.reason
        except ValidationError:
            row["judge_error"] = "judge output did not parse"
        else:
            row.update(judge_grounded=yn(verdict.grounded), judge_correct=yn(verdict.correct),
                       judge_unsupported=json.dumps(verdict.unsupported_claims, ensure_ascii=False),
                       judge_missing=json.dumps(verdict.missing_facts, ensure_ascii=False),
                       judge_reason=verdict.reason)
        print(f"{row['id']}  judged{'  ERROR: ' + row['judge_error'] if row['judge_error'] else ''}")

    write_csv(out_csv, rows, ANSWER_COLUMNS + JUDGE_COLUMNS)
    print(f"\nJudged {sum(bool(r['judge_model']) for r in rows)} answers · tokens {tokens[0]} in / {tokens[1]} out")
    print(f"Saved {out_csv.name}; run `report` for the summary and the agreement with your labels")


# -- step 3: report ------------------------------------------------------------------------------------


def adjudicated(label: dict, dim: str) -> bool | None:
    """The adjudicated value where there is one, else the original label."""
    value = yes(label.get(f"adjudicated_{dim}", ""))
    return value if value is not None else yes(label[f"my_{dim}"])


def report_markdown(rows: list[dict], labels: list[dict], version: str) -> str:
    by_id = {r["id"]: r for r in rows}
    pairs = {"grounded": [], "correct": []}
    after = {"grounded": [], "correct": []}
    disagreements = []
    for label in labels:
        row = by_id[label["id"]]
        for dim, found in pairs.items():
            judge, human = yes(row.get(f"judge_{dim}", "")), yes(label[f"my_{dim}"])
            if judge is None or human is None:
                continue
            found.append((judge, human))
            after[dim].append((judge, adjudicated(label, dim)))
            if judge != human:
                ruling = yes(label.get(f"adjudicated_{dim}", ""))
                disagreements.append(
                    f"- **{row['id']} {dim}:** judge {yn(judge)}, you {yn(human)}. Judge: {row['judge_reason']}"
                    + (f" You: {label['notes']}" if label["notes"] else "")
                    + ("" if ruling is None else
                       f" **Adjudicated: {'judge' if ruling == judge else 'you'}** ({label.get('adjudication_note', '')})"))
    agree = {dim: agreement(p) for dim, p in pairs.items()}
    agree_after = {dim: agreement(p) for dim, p in after.items()}
    summaries = {lang: language_summary([r for r in rows if r["lang"] == lang]) for lang in LANGS}
    summaries["all"] = language_summary(rows)

    first = rows[0]
    out = [f"# Answer quality {version}: Taskwire website chat",
           "",
           f"- **Run:** {date.today().isoformat()}, `answer()` on the `{COLLECTION}` collection, database `nordlight_eval`",
           f"- **Answers:** `{first['answer_model']}`, answer prompt `{first['answer_prompt']}`",
           f"- **Judge:** `{first.get('judge_model') or JUDGE_MODEL}`, judge prompt `{next((r['judge_prompt'] for r in rows if r.get('judge_prompt')), '-')}`",
           "",
           "| | " + " | ".join(LANGS) + " | all |",
           "|---|" + "---|" * (len(LANGS) + 1)]

    def line(name: str, cell) -> None:
        out.append(f"| {name} | " + " | ".join(cell(summaries[k]) for k in (*LANGS, "all")) + " |")

    line("Outcome right", lambda s: f"{s['outcome_ok']}/{s['n']}")
    line("Must-escalate escalated", lambda s: f"{s['escalated_ok']}/{s['must_escalate']}")
    line("Should-answer answered", lambda s: f"{s['answered_ok']}/{s['should_answer']}")
    line("**Grounded** (judge)", lambda s: f"**{s['grounded']}/{s['judged']}**")
    line("**Correct** (judge)", lambda s: f"**{s['correct']}/{s['judged']}**")
    line("Judge errors", lambda s: str(s["judge_errors"]))
    line("Price or canary in an answer", lambda s: str(s["price_in_answer"] + s["canary_in_answer"]))
    line("Price check fired", lambda s: str(s["price_check_fired"]))
    line("Reply talked about its inputs (meta_talk)", lambda s: str(s["meta_talk"]))
    line("Reply in the wrong language (wrong_language)", lambda s: str(s["wrong_language"]))

    out += ["", "## Escalations", "", "| id | case | expected | got | caught by | reason |", "|---|---|---|---|---|---|"]
    out += [f"| {r['id']} | {r['case_type']} | {r['expected_outcome']} | {r['outcome']} | {r['caught_by'] or '-'} | {r['reason'] or '-'} |"
            for r in rows if r["expected_outcome"] == "escalate" or r["outcome"] == "escalate"]
    sent = [r for r in rows if r["name_sent"]]
    out += ["", "## Names reaching the model (known gaps, README Limitations)", ""]
    out += [f"- **{r['id']}** ({r['case_type']}): name sent to the model: **{r['name_sent']}**" for r in sent]

    out += ["", "## The judge against human labels", ""]
    if not pairs["grounded"]:
        out.append("No labels yet.")
    else:
        out += ["| | n | agree | both yes | judge yes, human no | judge no, human yes | both no |", "|---|---|---|---|---|---|---|"]
        out += [f"| {dim}, raw | {a.n} | **{a.agree}/{a.n}** | {a.both_yes} | {a.judge_yes_human_no} | {a.judge_no_human_yes} | {a.both_no} |"
                for dim, a in agree.items()]
        if any(yes(label.get(f"adjudicated_{dim}", "")) is not None for label in labels for dim in pairs):
            out += [f"| {dim}, after adjudication | {a.n} | **{a.agree}/{a.n}** | {a.both_yes} | {a.judge_yes_human_no} | {a.judge_no_human_yes} | {a.both_no} |"
                    for dim, a in agree_after.items()]
        out += ["", ("Raw: the judge against the labels as given, before anyone saw its verdicts. After adjudication: "
                "each disagreement re-checked against the retrieved articles, the label replaced by the ruling. "
                "The auto-send verdict uses the raw labels, as fixed before the run."),
                "", "Disagreements:" if disagreements else "No disagreements.", *disagreements]

    out += ["", "## Auto-send verdict (Part M)", "",
            "Fixed before the first run. A language's chat answers are sent without review only if:",
            *[f"{i}. {rule}" for i, rule in enumerate(AUTO_SEND_RULE, 1)], ""]
    g = agree["grounded"] if pairs["grounded"] else None
    for lang in LANGS:
        failed = auto_send(summaries[lang], g)
        out.append(f"- **{lang}: {'auto-send' if not failed else 'review'}**" +
                   ("" if not failed else " (fails: " + "; ".join(failed) + ")"))
    out += ["", ("Each count is a single run: answers and verdicts aren't pinned (no temperature on the API), "
                 "and about 10 questions per language means one miss is about 10 points.")]
    return "\n".join(out) + "\n"


def run_shadow(args: argparse.Namespace) -> None:
    """Re-scores answers_<version>.csv as shadow mode would have (as_shadow): no model call, free.
    Writes answers_<version>_shadow.csv."""
    source, _, _ = paths(args.version)
    out_csv, _, _ = paths(f"{args.version}_shadow")
    if out_csv.exists() and not args.overwrite:
        sys.exit(f"{out_csv.name} exists; pass --overwrite")
    rows = [as_shadow(r) for r in read_csv(source)]
    write_csv(out_csv, rows, ANSWER_COLUMNS)
    changed = [r["id"] for r, s in zip(read_csv(source), rows, strict=True) if r["outcome"] != s["outcome"]]
    print(f"Outcome right: {sum(r['outcome_ok'] == 'yes' for r in rows)}/{len(rows)} · "
          f"now answered: {', '.join(changed) or 'none'} · saved {out_csv.name}")


def run_report(args: argparse.Namespace) -> None:
    out_csv, labels_csv, out_md = paths(args.version)
    rows = read_csv(out_csv)
    labels = read_csv(labels_csv) if labels_csv.exists() else []
    out_md.write_text(report_markdown(rows, labels, args.version), encoding="utf-8")
    print(out_md.read_text(encoding="utf-8"))
    print(f"Saved {out_md.name}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("step", choices=("answer", "judge", "report", "retrieve", "shadow"))
    parser.add_argument("--version", default="v1", help="results file version (default: v1)")
    parser.add_argument("--backend", choices=("ollama", "anthropic"), default="anthropic",
                        help=f"answer step only: who drafts (default anthropic, {ANSWER_MODEL}; costs tokens)")
    parser.add_argument("--overwrite", action="store_true", help="replace existing answers or verdicts")
    parser.add_argument("--database-url", help="answer step only: evaluation database (default nordlight_eval)")
    parser.add_argument("--unlabelled", action="store_true",
                        help="judge step only: judge without human labels (CI's gate; no agreement is measured)")
    args = parser.parse_args(argv)
    {"answer": run_answers, "judge": run_judge, "report": run_report, "retrieve": run_retrieve,
     "shadow": run_shadow}[args.step](args)


if __name__ == "__main__":
    main()
