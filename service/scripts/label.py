"""Label an answer run in the terminal (Part M): python -m scripts.label eval/results/answers_v2_labels.csv

Excel mangles the label sheet: multi-line cells, UTF-8, and lines starting with "-" become formulas.
This shows one row at a time (id, question, the retrieved article text, the answer), asks
"grounded? (y/n)" and "correct? (y/n)", and a note when either is n. It writes only my_grounded,
my_correct and notes; every other column is written back exactly as read.

The file is saved after every row (to a temporary file, then renamed over the original, so stopping
mid-write can't leave half a file). Stop any time with q or Ctrl-C; run it again to resume: rows
with both labels filled are skipped. --redo asks every row again.

The path is taken as given, or else from the repo root, so it works from service/ too.
"""

import argparse
import csv
import os
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LABELS = ("my_grounded", "my_correct")
WIDTH = 100
RULE = "=" * WIDTH


class Quit(Exception):
    """The labeller typed q."""


def read(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        columns = list(reader.fieldnames or [])
    missing = [c for c in ("id", "question", "context", "answer", *LABELS, "notes") if c not in columns]
    if missing:
        sys.exit(f"{path.name} has no {', '.join(missing)} column: is it an answers_<version>_labels.csv?")
    return columns, rows


def save(path: Path, columns: list[str], rows: list[dict]) -> None:
    """Write the whole file (same columns, same order, as eval/run_answer_eval.write_csv), atomically."""
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temporary, path)  # atomic on the same filesystem


def labelled(row: dict) -> bool:
    return all(row[c].strip().lower() in ("yes", "no") for c in LABELS)


def block(title: str, text: str) -> str:
    """A titled section; each paragraph wrapped, blank lines kept."""
    paragraphs = text.strip().split("\n") if text.strip() else ["(empty)"]
    body = "\n".join(textwrap.fill(p, WIDTH - 2, initial_indent="  ", subsequent_indent="  ") if p.strip() else ""
                     for p in paragraphs)
    return f"--- {title} " + "-" * (WIDTH - len(title) - 5) + "\n" + body


def show(row: dict, position: int, total: int) -> str:
    parts = [RULE, f"{row['id']}  ({position}/{total})", RULE, block("QUESTION", row["question"])]
    if row.get("key_facts"):
        parts.append(block("KEY FACTS (expected)", row["key_facts"]))
    parts += [block("RETRIEVED ARTICLES", row["context"]), block("ANSWER", row["answer"])]
    return "\n\n".join(parts) + "\n"


def ask_yes_no(prompt: str, ask: Callable[[str], str]) -> str:
    while True:
        reply = ask(prompt).strip().lower()
        if reply in ("y", "yes"):
            return "yes"
        if reply in ("n", "no"):
            return "no"
        if reply == "q":
            raise Quit
        print("  y, n, or q to stop (saved so far)")


def ask_note(ask: Callable[[str], str], current: str) -> str:
    hint = f" [Enter keeps: {current}]" if current else ""
    while True:
        note = ask(f"note (why n?){hint}: ").strip()
        if note == "q":
            raise Quit
        if note or current:
            return note or current
        print("  a note is needed when either answer is n")


def label(path: Path, redo: bool = False, ask: Callable[[str], str] = input) -> int:
    """Label the rows still open; returns how many were labelled in this session."""
    columns, rows = read(path)
    todo = [r for r in rows if redo or not labelled(r)]
    print(f"{path.name}: {len(rows) - len(todo)} of {len(rows)} labelled, {len(todo)} to go. q stops.\n")
    done = 0
    try:
        for row in todo:
            print(show(row, rows.index(row) + 1, len(rows)))
            grounded = ask_yes_no("grounded? (y/n) ", ask)
            correct = ask_yes_no("correct? (y/n) ", ask)
            note = ask_note(ask, row["notes"]) if "no" in (grounded, correct) else row["notes"]
            row.update(my_grounded=grounded, my_correct=correct, notes=note)
            save(path, columns, rows)
            done += 1
            print(f"  saved ({sum(map(labelled, rows))}/{len(rows)})\n")
    except (Quit, KeyboardInterrupt, EOFError):
        print(f"\nStopped. {sum(map(labelled, rows))}/{len(rows)} labelled; run again to resume.")
        return done
    print(f"All {len(rows)} rows labelled. Next: `python eval/run_answer_eval.py judge` (paid: ask first).")
    return done


def resolve(given: str) -> Path:
    path = Path(given)
    if not path.exists() and (REPO / given).exists():
        path = REPO / given
    if not path.exists():
        sys.exit(f"No such file: {given}")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("path", help="an answers_<version>_labels.csv")
    parser.add_argument("--redo", action="store_true", help="ask every row again, even labelled ones")
    args = parser.parse_args()
    label(resolve(args.path), redo=args.redo)


if __name__ == "__main__":
    main()
