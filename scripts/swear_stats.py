"""
swear_stats.py — which common words of a language the lists in swear_lists.py catch. Read the output with your eyes: an
ordinary word in it means a pattern is too wide.

    uv pip install wordfreq            (only for this script, not a library of the studio)
    python scripts/swear_stats.py de   (or several: de fr it; nothing = all)
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

import profanity  # noqa: E402
import swear_lists  # noqa: E402

COMMON = 60000


def main(langs):
    import wordfreq
    for lang in langs or swear_lists.BY_LANGUAGE:
        hits = defaultdict(list)
        for word in wordfreq.top_n_list(lang, COMMON):
            hit = profanity.find(word, lang)
            if hit:
                hits[hit[1] or hit[0]].append(word)
        print(f"\n===== {lang}")
        for name, words in hits.items():
            print(f"[{name}] {len(words)}: {' '.join(words)}")


if __name__ == "__main__":
    main(sys.argv[1:])
