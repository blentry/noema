"""Tokenize display text for the local component index and its queries."""

import re
import unicodedata


def tokens(text):
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        words.extend(run[i : i + 2] for i in range(len(run) - 1))
    return list(dict.fromkeys(words))
