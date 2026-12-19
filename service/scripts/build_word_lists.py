"""Rebuilds app/pipeline/words/{en,lt,es}.txt: the 30,000 most frequent words per language, from wordfreq.

The PII guard and redaction use them to tell a first name from an ordinary word (Part O PR 2: a Grace's
"gracias", a Will's "I will be away"). wordfreq is not a dependency of the service: install it in a throwaway
environment to rebuild (pip install wordfreq==3.1.1), then

    python service/scripts/build_word_lists.py

Each line is a word, accent-folded and lower-case, as the guard compares (app/pipeline/fold.py). The data is
wordfreq's (Robyn Speer), licensed CC-BY-SA 4.0; each file says so in its header, and so do the files' terms:
they may be shared and changed under the same licence, with this attribution.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.fold import fold

LANGS = ("en", "lt", "es")
TOP_N = 30_000
OUT = Path(__file__).resolve().parents[1] / "app" / "pipeline" / "words"
HEADER = """# The {n} most frequent {lang} words, accent-folded and lower-case, one per line.
# From wordfreq {version} by Robyn Speer (https://github.com/rspeer/wordfreq), top_n_list("{lang}", {n}).
# Data licence: Creative Commons Attribution-ShareAlike 4.0 (https://creativecommons.org/licenses/by-sa/4.0/).
# This file is a derivative of that data and is shared under the same licence. wordfreq's data includes
# Google Books Ngrams (http://books.google.com/ngrams). Rebuild: service/scripts/build_word_lists.py.
"""


def main() -> None:
    from importlib.metadata import version

    import wordfreq  # imported here: only this script needs it

    OUT.mkdir(exist_ok=True)
    for lang in LANGS:
        words = sorted({fold(w).lower() for w in wordfreq.top_n_list(lang, TOP_N) if w.isalpha()})
        text = HEADER.format(n=TOP_N, lang=lang, version=version("wordfreq")) + "\n".join(words) + "\n"
        (OUT / f"{lang}.txt").write_text(text, encoding="utf-8")
        print(f"{lang}: {len(words)} words")


if __name__ == "__main__":
    main()
