"""Библиотека руководств: реестр документов, тексты страниц, эмбеддинги и рендер страниц PDF."""
from __future__ import annotations

import gzip
import io
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from app.config import settings
from app.knowledge.text import normalize


@dataclass(frozen=True)
class Manual:
    id: str
    file: str
    designation: str
    title: str
    kind: str
    year: int
    engines: tuple[str, ...]


@dataclass
class Page:
    doc_id: str
    page: int  # номер страницы PDF, с 1
    text: str
    ocr: bool = False
    lines: list[dict] = field(default_factory=list)  # для страниц после OCR: [{"t": текст, "b": [x0,y0,x1,y1]}]


def load_manuals(path: Path | None = None) -> dict[str, Manual]:
    path = path or settings.config_dir / "manuals.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    out = {}
    for m in data["manuals"]:
        out[m["id"]] = Manual(
            id=m["id"], file=m["file"], designation=m["designation"], title=m["title"],
            kind=m["kind"], year=int(m["year"]), engines=tuple(m["engines"]),
        )
    return out


class Library:
    """Всё, что агент знает о руководствах. Загружается один раз при старте приложения."""

    def __init__(self, index_dir: Path | None = None, manuals_dir: Path | None = None):
        self.index_dir = index_dir or settings.index_dir
        self.manuals_dir = manuals_dir or settings.manuals_dir
        self.manuals = load_manuals()
        self.pages: dict[tuple[str, int], Page] = {}
        self.page_count: dict[str, int] = {}
        self.embeddings: np.ndarray | None = None
        self.emb_keys: list[tuple[str, int]] = []
        self._pdf_lock = threading.Lock()
        self._cache: "OrderedDict[tuple, bytes]" = OrderedDict()
        self._cache_lock = threading.Lock()
        self._load()

    # ---------- загрузка ----------
    def _load(self) -> None:
        pages_path = self.index_dir / "pages.jsonl.gz"
        if not pages_path.is_file():
            return
        with gzip.open(pages_path, "rt", encoding="utf-8") as f:
            for line in f:
                rec = json.loads(line)
                if rec["doc_id"] not in self.manuals:
                    continue
                p = Page(rec["doc_id"], int(rec["page"]), rec["text"], bool(rec.get("ocr")), rec.get("lines") or [])
                self.pages[(p.doc_id, p.page)] = p
                self.page_count[p.doc_id] = max(self.page_count.get(p.doc_id, 0), p.page)
        emb_path = self.index_dir / "embeddings.npy"
        keys_path = self.index_dir / "embeddings_keys.json"
        if emb_path.is_file() and keys_path.is_file():
            keys = [tuple(k) for k in json.loads(keys_path.read_text(encoding="utf-8"))]
            emb = np.load(emb_path).astype(np.float32)
            norms = np.linalg.norm(emb, axis=1, keepdims=True)
            norms[norms == 0] = 1
            self.embeddings = emb / norms
            self.emb_keys = [(str(d), int(p)) for d, p in keys]

    @property
    def ready(self) -> bool:
        return bool(self.pages)

    # ---------- справочные функции ----------
    def docs_for_engine(self, engine_model: str) -> list[Manual]:
        return [m for m in self.manuals.values() if engine_model in m.engines]

    def engine_of_doc(self, doc_id: str) -> tuple[str, ...]:
        return self.manuals[doc_id].engines

    def page(self, doc_id: str, page: int) -> Page | None:
        return self.pages.get((doc_id, page))

    def pdf_path(self, doc_id: str) -> Path:
        return self.manuals_dir / self.manuals[doc_id].file

    # ---------- рендер страницы с подсветкой ----------
    @lru_cache(maxsize=64)
    def _pdf(self, doc_id: str):
        import pypdfium2 as pdfium

        return pdfium.PdfDocument(str(self.pdf_path(doc_id)))

    def render_page(self, doc_id: str, page: int, width: int = 1100) -> bytes:
        """WebP страницы PDF с кэшем: повторный показ страницы мгновенный."""
        key = (doc_id, page, width)
        with self._cache_lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        data = self._render(doc_id, page, width)
        with self._cache_lock:
            self._cache[key] = data
            while len(self._cache) > 400:
                self._cache.popitem(last=False)
        return data

    def _render(self, doc_id: str, page: int, width: int) -> bytes:
        """Рендер под блокировкой: PDFium не потокобезопасен."""
        with self._pdf_lock:
            pdf = self._pdf(doc_id)
            pg = pdf[page - 1]
            w_pt, _ = pg.get_size()
            scale = max(0.5, min(3.0, width / w_pt))
            img = pg.render(scale=scale).to_pil()
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="WEBP", quality=72, method=4)
        return buf.getvalue()

    def find_boxes(self, doc_id: str, page: int, terms: list[str]) -> list[list[float]]:
        """Прямоугольники вхождений терминов на странице в долях ширины и высоты (верхний левый угол 0,0)."""
        terms = [t.strip() for t in terms if t and t.strip()]
        if not terms:
            return []
        rec = self.page(doc_id, page)
        if rec and rec.ocr:
            return self._boxes_ocr(rec, terms)
        boxes: list[list[float]] = []
        with self._pdf_lock:
            pdf = self._pdf(doc_id)
            pg = pdf[page - 1]
            w, h = pg.get_size()
            tp = pg.get_textpage()
            for term in terms:
                for variant in _variants(term):
                    searcher = tp.search(variant, match_case=False, match_whole_word=False)
                    hits = 0
                    while hits < 12:
                        occ = searcher.get_next()
                        if not occ:
                            break
                        start, count = occ
                        xs, ys = [], []
                        for i in range(start, start + count):
                            l, b, r, t = tp.get_charbox(i)
                            xs += [l, r]
                            ys += [b, t]
                        if xs:
                            boxes.append([min(xs) / w, 1 - max(ys) / h, max(xs) / w, 1 - min(ys) / h])
                        hits += 1
                    searcher.close()
                    if hits:
                        break
        return _merge(boxes)

    @staticmethod
    def _boxes_ocr(rec: Page, terms: list[str]) -> list[list[float]]:
        boxes = []
        for line in rec.lines:
            low = normalize(line["t"]).lower()
            if any(v.lower() in low for t in terms for v in _variants(t)):
                boxes.append(line["b"])
        return boxes


def _variants(term: str) -> list[str]:
    t = term.strip()
    out = [t]
    if "," in t:
        out.append(t.replace(",", "."))
    if "." in t:
        out.append(t.replace(".", ","))
    if "-" in t:
        out += [t.replace("-", "–"), t.replace("-", "—"), t.replace("-", "...")]
    seen, res = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            res.append(v)
    return res


def _merge(boxes: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for b in sorted(boxes, key=lambda x: (round(x[1], 3), x[0])):
        if out and abs(out[-1][1] - b[1]) < 0.004 and b[0] - out[-1][2] < 0.01:
            out[-1][2] = max(out[-1][2], b[2])
            out[-1][3] = max(out[-1][3], b[3])
        else:
            out.append(list(b))
    return out[:40]


_library: Library | None = None
_lock = threading.Lock()


def get_library() -> Library:
    global _library
    with _lock:
        if _library is None:
            _library = Library()
        return _library
