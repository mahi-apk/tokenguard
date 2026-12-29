"""How much the agent may see, and with which tools.

A strategy returns the allowed files and the tool names. The first three are
baselines. The others are plain plus a controller.
"""
import math
import re

BASE = ["list_files", "search", "read_file", "edit_file", "run_repro"]
STOP = set("the a an and or of to in is it i my we our that this with for on if when but be by "
           "from as at are not only one there while even though should must please".split())


def plain(ws, report):
    """All files, ordinary search. How most agents work today."""
    return set(ws.files()), BASE


def graph(ws, report):
    """All files, plus a lookup of definitions, callers and callees."""
    return set(ws.files()), BASE + ["lookup_symbol"]


def narrow(ws, report, keep=2):
    """Only the files that best match the report's words. Never widens."""
    return set(rank_files(ws, report)[:keep]), BASE


def rank_files(ws, report):
    """Rank files by how well they match the report's words."""
    files = ws.files()
    scores = dict(zip(files, bm25(words(report), [words(ws.text(f)) for f in files])))
    return sorted(files, key=lambda f: (-scores[f], f))


def words(text):
    """Lower-case words, with identifiers split at underscores."""
    return [w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 1 and w not in STOP]


def bm25(query, docs):
    """A standard relevance score for each document, each given as a list of words."""
    mean = sum(map(len, docs)) / max(1, len(docs)) or 1
    scores = [0.0] * len(docs)
    for w in sorted(set(query)):
        n = sum(w in d for d in docs)
        if not n:
            continue
        idf = math.log(1 + (len(docs) - n + 0.5) / (n + 0.5))
        for i, d in enumerate(docs):
            tf = d.count(w)
            scores[i] += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(d) / mean))
    return scores


STRATEGIES = {"plain": plain, "narrow": narrow, "graph": graph, "adaptive": plain, "adaptive2": plain,
              "direct": plain, "lean": plain, "final": plain}
# The others run only when asked for.
DEFAULT = ["plain", "narrow", "graph", "adaptive"]
