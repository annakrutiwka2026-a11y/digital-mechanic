"""Сборка поискового индекса по руководствам.

    python -m scripts.build_index            # тексты страниц, OCR сканов, векторы
    python -m scripts.build_index --no-embed # без векторов (поиск только BM25)

Шаги:
1. Текстовый слой каждой страницы PDF (pypdfium2). Страницы без текста распознаются:
   на macOS через Apple Vision (scripts/ocr_vision.swift), в Linux через tesseract, если он установлен.
2. data/index/pages.jsonl.gz: {doc_id, page, text, ocr, lines}. Номер страницы считается по PDF, с 1.
3. data/index/embeddings.npy: вектор каждой страницы (YandexGPT Embeddings, text-search-doc).
   Векторы кэшируются по хешу текста, повторная сборка пересчитывает только изменённые страницы.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.knowledge.embed import embed_text  # noqa: E402
from app.knowledge.store import load_manuals  # noqa: E402
from app.knowledge.text import normalize  # noqa: E402

MIN_TEXT = 60


def _ocr_tool() -> list[str] | None:
    if platform.system() == "Darwin":
        binary = ROOT / "var" / "ocr_vision"
        if not binary.exists():
            binary.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["swiftc", "-O", str(ROOT / "scripts" / "ocr_vision.swift"), "-o", str(binary)], check=True)
        return [str(binary)]
    if shutil.which("tesseract"):
        return ["tesseract"]
    return None


def ocr_pages(pdf_path: Path, page_numbers: list[int]) -> dict[int, dict]:
    tool = _ocr_tool()
    if not tool or not page_numbers:
        return {}
    out: dict[int, dict] = {}
    pdf = pdfium.PdfDocument(str(pdf_path))
    with tempfile.TemporaryDirectory() as tmp:
        paths = {}
        for p in page_numbers:
            img = pdf[p - 1].render(scale=2.4).to_pil().convert("L")
            fp = os.path.join(tmp, f"p{p:04d}.png")
            img.save(fp)
            paths[fp] = p
        if tool[0] == "tesseract":
            for fp, p in paths.items():
                txt = subprocess.run(["tesseract", fp, "-", "-l", "rus+eng"], capture_output=True, text=True).stdout
                out[p] = {"text": txt, "lines": []}
        else:
            items = sorted(paths)
            for i in range(0, len(items), 24):
                batch = items[i:i + 24]
                res = subprocess.run(tool + batch, capture_output=True, text=True, check=True)
                for line in res.stdout.splitlines():
                    rec = json.loads(line)
                    lines = rec.get("lines", [])
                    out[paths[rec["path"]]] = {"text": "\n".join(x["t"] for x in lines), "lines": lines}
                print(f"  OCR {pdf_path.name}: {min(i + 24, len(items))}/{len(items)}", flush=True)
    return out


def extract(only: set[str] | None = None) -> list[dict]:
    manuals = load_manuals()
    records = []
    for m in manuals.values():
        if only and m.id not in only:
            continue
        path = settings.manuals_dir / m.file
        if not path.is_file():
            print(f"НЕТ ФАЙЛА: {path}", flush=True)
            continue
        pdf = pdfium.PdfDocument(str(path))
        n = len(pdf)
        texts = {}
        for i in range(n):
            texts[i + 1] = normalize(pdf[i].get_textpage().get_text_range())
        need_ocr = [p for p, t in texts.items() if len(t) < MIN_TEXT]
        print(f"{m.id}: {n} стр., без текстового слоя {len(need_ocr)}", flush=True)
        ocr = ocr_pages(path, need_ocr)
        for p in range(1, n + 1):
            rec = {"doc_id": m.id, "page": p, "text": texts[p], "ocr": False}
            if p in ocr and len(normalize(ocr[p]["text"])) > len(texts[p]):
                rec.update(text=normalize(ocr[p]["text"]), ocr=True, lines=ocr[p]["lines"])
            records.append(rec)
    return records


def embed_all(records: list[dict], workers: int = 8) -> None:
    cache_path = settings.index_dir / "embeddings_cache.npz"
    cache: dict[str, np.ndarray] = {}
    if cache_path.is_file():
        z = np.load(cache_path)
        cache = {k: z[k] for k in z.files}
    todo = []
    for r in records:
        h = hashlib.sha1((r["doc_id"] + "\n" + r["text"][:5000]).encode()).hexdigest()
        r["_h"] = h
        if h not in cache and r["text"].strip():
            todo.append(r)
    print(f"векторы: всего {len(records)}, новых {len(todo)}", flush=True)

    def one(r):
        for attempt in range(6):
            try:
                text = f"{r['doc_id']} стр. {r['page']}\n{r['text'][:5000]}"
                return r["_h"], embed_text(text, settings.embed_doc_model)
            except Exception as e:  # noqa: BLE001
                time.sleep(1.5 * (attempt + 1))
                last = e
        print("  ошибка вектора", r["doc_id"], r["page"], last, flush=True)
        return r["_h"], None

    done = 0
    with ThreadPoolExecutor(workers) as ex:
        for h, vec in ex.map(one, todo):
            if vec is not None:
                cache[h] = vec
            done += 1
            if done % 100 == 0:
                print(f"  векторы {done}/{len(todo)}", flush=True)
                np.savez(cache_path, **cache)
    np.savez(cache_path, **cache)
    dim = len(next(iter(cache.values()))) if cache else 256
    keys, rows = [], []
    for r in records:
        keys.append([r["doc_id"], r["page"]])
        rows.append(cache.get(r["_h"], np.zeros(dim, dtype=np.float32)))
    np.save(settings.index_dir / "embeddings.npy", np.vstack(rows).astype(np.float32))
    (settings.index_dir / "embeddings_keys.json").write_text(json.dumps(keys), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-embed", action="store_true")
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    settings.index_dir.mkdir(parents=True, exist_ok=True)
    pages_path = settings.index_dir / "pages.jsonl.gz"
    records = extract(set(args.only) if args.only else None)
    if args.only and pages_path.is_file():
        keep = []
        with gzip.open(pages_path, "rt", encoding="utf-8") as f:
            for line in f:
                rec = json.loads(line)
                if rec["doc_id"] not in set(args.only):
                    keep.append(rec)
        records = keep + records
    records.sort(key=lambda r: (r["doc_id"], r["page"]))
    with gzip.open(pages_path, "wt", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps({k: v for k, v in r.items() if not k.startswith("_")}, ensure_ascii=False) + "\n")
    print(f"страниц в индексе: {len(records)}", flush=True)
    if not args.no_embed:
        embed_all(records)
    print("готово", flush=True)


if __name__ == "__main__":
    main()
