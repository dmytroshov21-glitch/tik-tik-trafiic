"""RAG (retrieval-augmented generation) — локальний пошук по базі знань Wiki.

Без зовнішніх залежностей і без ембеддінг-API: лексичне ранжування (TF-IDF із
бустом за збіг у заголовку/тегах). На запит дістаємо найрелевантніші статті Wiki
й формуємо контекст, який передаємо LLM разом із питанням — відповідь ґрунтується
на знаннях, а не вигадується.
"""
import math
import re
from collections import Counter

_WORD = re.compile(r"[0-9a-zA-Zа-яА-ЯіїєґІЇЄҐ]{2,}")


def tokenize(text):
    return [w.lower() for w in _WORD.findall(text or "")]


def _idf(docs_tokens):
    n = len(docs_tokens) or 1
    df = Counter()
    for toks in docs_tokens:
        for t in set(toks):
            df[t] += 1
    return {t: math.log(1 + n / (1 + c)) for t, c in df.items()}


def retrieve(articles, query, k=4):
    """articles: список WikiArticle. Повертає топ-k {article, score, snippet}."""
    if not articles:
        return []
    docs = [tokenize(f"{a.title} {a.tags or ''} {a.content or ''}") for a in articles]
    idf = _idf(docs)
    q = tokenize(query)
    qset = Counter(q)
    hits = []
    for a, toks in zip(articles, docs):
        if not toks:
            continue
        tf = Counter(toks)
        score = 0.0
        for term, qc in qset.items():
            if term in tf:
                score += qc * (tf[term] / len(toks)) * idf.get(term, 0.0)
        # буст за збіг у заголовку / тегах
        title_toks = set(tokenize(f"{a.title} {a.tags or ''}"))
        score += 0.5 * sum(1 for term in qset if term in title_toks)
        if score > 0:
            hits.append({"article": a, "score": round(score, 4),
                         "snippet": (a.content or "")[:280]})
    hits.sort(key=lambda h: h["score"], reverse=True)
    return hits[:k]


def build_context(hits, app_snapshot=None, max_chars=6000):
    """Сформувати текстовий контекст для LLM + список джерел."""
    parts = []
    if app_snapshot:
        parts.append("## Поточні дані платформи\n" + app_snapshot)
    for i, h in enumerate(hits, 1):
        a = h["article"]
        body = (a.content or "").strip()
        parts.append(f"## Джерело [{i}] — {a.title}\n{body}")
    ctx = "\n\n".join(parts)
    if len(ctx) > max_chars:
        ctx = ctx[:max_chars] + "\n…(обрізано)"
    sources = [{"n": i, "id": h["article"].id, "title": h["article"].title,
                "score": h["score"]} for i, h in enumerate(hits, 1)]
    return ctx, sources
