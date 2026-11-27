"""Гибридный поиск по руководствам одного двигателя: BM25 со стеммингом и векторы YandexGPT Embeddings.

Поиск всегда ограничен документами двигателя выбранной машины: норматив другого двигателя
в выдачу не попадает по построению.
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass

import numpy as np

from app.knowledge.embed import embed_query
from app.knowledge.store import Library, get_library
from app.knowledge.text import tokens


@dataclass
class Hit:
    doc_id: str
    page: int
    score: float
    excerpt: str
    designation: str
    title: str


_ENGINE_CODE = re.compile(r"(ЯМЗ|ЗМЗ)\s?-\s?(\d{3,5}(?:\.\d{2})?[А-ЯЁA-Z0-9-]*)")


def engine_codes(text: str) -> list[str]:
    """Модели двигателей, упомянутые на странице, в порядке появления (порядок столбцов в таблицах)."""
    out: list[str] = []
    for brand, code in _ENGINE_CODE.findall(text or ""):
        name = f"{brand}-{code.rstrip('-')}"
        if name not in out:
            out.append(name)
    return out[:12]


def _own_code(engine: str, code: str) -> bool:
    e = engine.split("-", 1)[-1].lower()
    c = code.split("-", 1)[-1].lower()
    base = re.match(r"\d+", e).group(0) if re.match(r"\d+", e) else e
    if base.startswith("409"):
        return c.startswith("409")
    return c.startswith(base)


class _BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.3, b: float = 0.72):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 1.0
        df: Counter = Counter()
        for c in self.tf:
            df.update(c.keys())
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> np.ndarray:
        out = np.zeros(len(self.tf), dtype=np.float32)
        q = Counter(query)
        for i, tf in enumerate(self.tf):
            s = 0.0
            dl = self.len[i] or 1
            for t, qn in q.items():
                f = tf.get(t)
                if not f:
                    continue
                s += self.idf.get(t, 0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg))
            out[i] = s
        return out


class EngineIndex:
    def __init__(self, lib: Library, engine: str):
        self.engine = engine
        self.lib = lib
        self.docs = {m.id for m in lib.docs_for_engine(engine)}
        self.keys = sorted(k for k in lib.pages if k[0] in self.docs)
        self.bm25 = _BM25([tokens(lib.pages[k].text) for k in self.keys])
        self.emb_rows: np.ndarray | None = None
        if lib.embeddings is not None:
            pos = {k: i for i, k in enumerate(lib.emb_keys)}
            rows = [pos.get(k, -1) for k in self.keys]
            if all(r >= 0 for r in rows) and rows:
                self.emb_rows = lib.embeddings[rows]

    def search(self, query: str, k: int = 6, use_dense: bool = True) -> list[Hit]:
        if not self.keys:
            return []
        q_tokens = tokens(query)
        bm = self.bm25.scores(q_tokens) if q_tokens else np.zeros(len(self.keys), dtype=np.float32)
        ranks: dict[int, float] = {}
        order_bm = np.argsort(-bm)[:40]
        for r, i in enumerate(order_bm):
            if bm[i] > 0:
                ranks[int(i)] = ranks.get(int(i), 0) + 1.0 / (60 + r)
        if use_dense and self.emb_rows is not None:
            vec = embed_query(query)
            if vec is not None:
                sims = self.emb_rows @ vec
                for r, i in enumerate(np.argsort(-sims)[:40]):
                    ranks[int(i)] = ranks.get(int(i), 0) + 1.0 / (60 + r)
        # страницы, где упомянуты только другие модификации (ЯМЗ-238 в руководстве ЯМЗ-236), идут ниже
        for i in list(ranks):
            doc_id, page = self.keys[i]
            codes = engine_codes(self.lib.pages[(doc_id, page)].text)
            if codes and not any(_own_code(self.engine, c) for c in codes):
                ranks[i] *= 0.6
        best = sorted(ranks.items(), key=lambda x: -x[1])[:k]
        hits = []
        for i, sc in best:
            doc_id, page = self.keys[i]
            m = self.lib.manuals[doc_id]
            text = self.lib.pages[(doc_id, page)].text
            hits.append(Hit(doc_id, page, round(sc, 5), excerpt(text, q_tokens), m.designation, m.title))
        return hits


def excerpt(text: str, q_tokens: list[str], size: int = 1800) -> str:
    """Самое насыщенное словами запроса окно страницы. Короткая страница отдаётся целиком."""
    if len(text) <= size:
        return text
    qs = set(q_tokens)
    lines = text.split("\n")
    weights = [sum(1 for t in tokens(line) if t in qs) for line in lines]
    best, best_w = 0, -1
    for start in range(len(lines)):
        total, w = 0, 0
        for j in range(start, len(lines)):
            total += len(lines[j]) + 1
            if total > size:
                break
            w += weights[j]
        if w > best_w:
            best, best_w = start, w
    out, total = [], 0
    for line in lines[best:]:
        if total + len(line) + 1 > size:
            break
        out.append(line)
        total += len(line) + 1
    return "\n".join(out)


_indexes: dict[str, EngineIndex] = {}
_lock = threading.Lock()


def engine_index(engine: str) -> EngineIndex:
    with _lock:
        if engine not in _indexes:
            _indexes[engine] = EngineIndex(get_library(), engine)
        return _indexes[engine]


def search_manuals(engine: str, query: str, k: int = 6, use_dense: bool = True) -> list[Hit]:
    return engine_index(engine).search(query, k=k, use_dense=use_dense)


def term_variants_for_highlight(text: str) -> list[str]:
    """Числа и короткие фразы для подсветки на странице: берём числа с единицами и сами числа."""
    terms = re.findall(r"\d+(?:[.,]\d+)?(?:\s?[-…]\s?\d+(?:[.,]\d+)?)?", text)
    return list(dict.fromkeys(t.strip() for t in terms if t.strip()))[:12]
