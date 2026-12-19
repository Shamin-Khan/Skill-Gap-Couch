"""Retrieval over the offline skills library: BM25, plus local embeddings if installed."""
import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import llm

KB = json.loads((Path(__file__).parent.parent / "data" / "skills.json").read_text(encoding="utf-8"))
BY_NAME = {s["name"]: s for s in KB}
STOP = set("a an and the of to in for with on is are be or as at by from then your you learn basics "
           "study understand practise skills skill".split())


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9+#.]+", text.lower()) if t not in STOP and len(t) > 1]


def _doc(s):
    return " ".join([s["name"], *s["aliases"], s["notes"]])


DOCS = [Counter(_tokens(_doc(s))) for s in KB]
AVG_LEN = sum(sum(d.values()) for d in DOCS) / len(DOCS)
DF = Counter(t for d in DOCS for t in d)


def _bm25(query):
    scores = []
    for d in DOCS:
        length = sum(d.values())
        score = 0.0
        for t in set(_tokens(query)):
            if t in d:
                idf = math.log(1 + (len(DOCS) - DF[t] + 0.5) / (DF[t] + 0.5))
                score += idf * d[t] * 2.5 / (d[t] + 1.5 * (0.25 + 0.75 * length / AVG_LEN))
        scores.append(score)
    return scores


@lru_cache(maxsize=1)
def _kb_vectors(model):
    return llm.embed(model, [f"search_document: {_doc(s)}" for s in KB])


def _cosine(a, b):
    norm = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0.0


def retrieve(query, k=2):
    """Return the k most relevant library entries (may be empty)."""
    if query in BY_NAME:
        return [BY_NAME[query]]
    lexical = _bm25(query)
    model = llm.embed_model()
    kb_vec = _kb_vectors(model) if model else None
    q_vec = llm.embed(model, [f"search_query: {query}"]) if kb_vec else None
    if q_vec:
        top = max(lexical) or 1
        sims = [_cosine(q_vec[0], v) for v in kb_vec]
        scores = [0.4 * l / top + 0.6 * s for l, s in zip(lexical, sims)]
        # A match needs shared words or clearly similar meaning.
        relevant = [l >= 2.0 or s >= 0.65 for l, s in zip(lexical, sims)]
    else:
        scores = lexical
        relevant = [l >= 2.0 for l in lexical]
    ranked = sorted((i for i in range(len(KB)) if relevant[i]), key=lambda i: scores[i], reverse=True)
    return [KB[i] for i in ranked[:k]]
