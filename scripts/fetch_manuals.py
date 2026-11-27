"""Загрузка руководств заказчика с его Яндекс Диска в data/manuals.

    MATERIALS_URL=<ссылка на материалы заказчика> python -m scripts.fetch_manuals

Ссылку на Яндекс Диск с материалами заказчик выдаёт командам на брифинге. PDF в репозиторий не входят: индекс для поиска уже лежит в data/index, а сами страницы нужны
только для показа страницы с подсветкой. Загрузка идёт частями в несколько потоков.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANUALS_DIR = ROOT / "data" / "manuals"

PUBLIC_KEY = os.environ.get("MATERIALS_URL", "").strip()
API = "https://cloud-api.yandex.net/v1/disk/public/resources"
CHUNK = 1 << 19


def _json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def fetch(name: str, dst: Path, workers: int = 32) -> None:
    q = urllib.parse.urlencode({"public_key": PUBLIC_KEY, "path": "/" + name})
    meta = _json(f"{API}?{q}")
    size = int(meta["size"])
    if dst.is_file() and dst.stat().st_size == size:
        print(f"есть: {name}")
        return
    href = _json(f"{API}/download?{q}")["href"]
    buf = bytearray(size)
    lock, done = threading.Lock(), [0]

    def part(a: int) -> None:
        b = min(size, a + CHUNK) - 1
        for attempt in range(20):
            try:
                req = urllib.request.Request(href, headers={"Range": f"bytes={a}-{b}"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = r.read()
                if len(data) == b - a + 1:
                    buf[a:b + 1] = data
                    with lock:
                        done[0] += len(data)
                    return
            except OSError:
                pass
            time.sleep(1 + attempt)
        raise RuntimeError(f"{name}: не загружен диапазон {a}-{b}")

    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(part, range(0, size, CHUNK)))
    dst.write_bytes(bytes(buf))
    print(f"загружен: {name}, {size / 1e6:.1f} МБ за {time.time() - t0:.0f} с")


def manual_files() -> list[str]:
    """Имена PDF из config/manuals.yaml без сторонних библиотек: скрипт запускается до установки зависимостей."""
    text = (ROOT / "config" / "manuals.yaml").read_text(encoding="utf-8")
    return [m.strip().strip('"') for m in re.findall(r"^\s*file:\s*(.+)$", text, flags=re.MULTILINE)]


def main() -> None:
    if not PUBLIC_KEY:
        raise SystemExit("Задайте MATERIALS_URL — ссылку на Яндекс Диск с материалами заказчика")
    MANUALS_DIR.mkdir(parents=True, exist_ok=True)
    for name in manual_files():
        fetch(name, MANUALS_DIR / name)


if __name__ == "__main__":
    main()
