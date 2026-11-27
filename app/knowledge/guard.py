"""Проверка цифр. Каждое число в ответе агента должно стоять на странице руководства, на которую он ссылается.

Порядок проверки фрагмента ответа (строки или предложения):
1. Из фрагмента убираются ссылки [n], номера страниц, обозначения документов и двигателей,
   госномер, номер проверки, коды F01…F14 и числа из результата ML (они проверяются по JSON ML).
2. Оставшиеся числа ищутся на страницах, указанных во фрагменте.
3. Если числа нет на указанной странице, но оно есть на другой найденной странице того же двигателя,
   ссылка исправляется. Если числа нет нигде, фрагмент удаляется из ответа и попадает в отчёт проверки.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.knowledge.store import Library
from app.knowledge.text import canonical_number, normalize, numbers_in

_CITE = re.compile(r"\[(\d{1,2})\]")
_PAGE_REF = re.compile(r"(?:\bс\.|\bстр\.?|\bстраниц[аеыуи]?|\bp\.)\s*\d+(?:\s*[-–]\s*\d+)?", re.IGNORECASE)
_LIST_PREFIX = re.compile(r"^\s*(?:[-•*]\s*)?\d{1,2}[.)]\s+")
_DATE = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|\b\d{1,2}:\d{2}\b")
_NUM = re.compile(r"(?<![\w])\d+(?:[.,]\d+)?(?![\w])")
_UNIT_SPLIT = re.compile(r"(?<=[.!?;])\s+(?=[А-ЯЁA-Z«(\[])")


@dataclass
class Removed:
    text: str
    numbers: list[str]


@dataclass
class GuardResult:
    text: str
    sources: list[int]                      # номера источников в порядке появления
    numbers_checked: int = 0
    numbers_verified: int = 0
    removed: list[Removed] = field(default_factory=list)
    corrected: list[str] = field(default_factory=list)
    verified_terms: dict[int, list[str]] = field(default_factory=dict)  # источник -> подтверждённые числа

    @property
    def all_verified(self) -> bool:
        return self.numbers_checked == self.numbers_verified and not self.removed


def _mask(text: str, masks: list[str]) -> str:
    t = _CITE.sub(" ", text)
    t = _PAGE_REF.sub(" ", t)
    t = _DATE.sub(" ", t)
    for m in sorted((m for m in masks if m), key=len, reverse=True):
        t = re.sub(re.escape(m), " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\bF\d{2}\b", " ", t)
    t = re.sub(r"\bTKT-\d+\b|\bS-\d+\b", " ", t)
    t = _LIST_PREFIX.sub(" ", t)
    return t


def _numbers(text: str) -> list[str]:
    return [canonical_number(m.group(0)) for m in _NUM.finditer(text)]


def check_answer(
    answer: str,
    sources: dict[int, tuple[str, int]],
    lib: Library,
    allowed_docs: set[str],
    masks: list[str],
    ml_numbers: set[str] | None = None,
) -> GuardResult:
    ml_numbers = ml_numbers or set()
    page_numbers: dict[int, set[str]] = {}
    for n, (doc, page) in sources.items():
        rec = lib.page(doc, page)
        page_numbers[n] = numbers_in(normalize(rec.text)) if (rec and doc in allowed_docs) else set()

    out_lines: list[str] = []
    res = GuardResult(text="", sources=[])
    for line in answer.split("\n"):
        if not line.strip():
            out_lines.append(line)
            continue
        kept_units = []
        for unit in _UNIT_SPLIT.split(line):
            kept = _check_unit(unit, sources, allowed_docs, page_numbers, masks, ml_numbers, res)
            if kept is not None:
                kept_units.append(kept)
        if kept_units:
            out_lines.append(" ".join(kept_units))
        elif line.lstrip().startswith(("#", "**")):
            out_lines.append(line)
    text = "\n".join(out_lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    order: list[int] = []
    for m in _CITE.finditer(text):
        n = int(m.group(1))
        if n in sources and n not in order:
            order.append(n)
    res.text = text
    res.sources = order
    return res


def _check_unit(unit, sources, allowed_docs, page_numbers, masks, ml_numbers, res: GuardResult):
    cited = [int(c) for c in _CITE.findall(unit)]
    # ссылки на документы чужого двигателя снимаются сразу
    bad = [n for n in cited if n not in sources or sources[n][0] not in allowed_docs]
    for n in bad:
        unit = unit.replace(f"[{n}]", "")
    cited = [n for n in cited if n not in bad]
    nums = [x for x in _numbers(_mask(unit, masks)) if x not in ml_numbers]
    if not nums:
        return unit
    res.numbers_checked += len(nums)
    pool = cited or list(sources.keys())
    missing = [x for x in nums if not any(x in page_numbers.get(n, set()) for n in pool)]
    if not missing:
        res.numbers_verified += len(nums)
        if not cited:
            n = _best_source(nums, page_numbers)
            if n is not None:
                unit = unit.rstrip() + f" [{n}]"
                cited = [n]
        for n in cited:
            res.verified_terms.setdefault(n, [])
            res.verified_terms[n] += [x for x in nums if x in page_numbers.get(n, set())]
        return unit
    # число не нашлось на указанной странице: пробуем другие найденные страницы этого двигателя
    if cited:
        n = _best_source(nums, page_numbers)
        if n is not None:
            for c in cited:
                unit = unit.replace(f"[{c}]", "")
            unit = unit.rstrip() + f" [{n}]"
            res.corrected.append(f"ссылка исправлена на [{n}]")
            res.numbers_verified += len(nums)
            res.verified_terms.setdefault(n, []).extend(nums)
            return unit
    res.removed.append(Removed(text=_CITE.sub("", unit).strip(), numbers=missing))
    return None


def _best_source(nums: list[str], page_numbers: dict[int, set[str]]) -> int | None:
    for n, have in page_numbers.items():
        if all(x in have for x in nums):
            return n
    return None
