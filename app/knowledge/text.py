"""Нормализация текста руководств, токенизация со стеммингом и извлечение чисел."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import snowballstemmer

_RU = snowballstemmer.stemmer("russian")
_EN = snowballstemmer.stemmer("english")

# Мягкий перенос в PDF приходит как U+FFFE или U+00AD, иногда с переводом строки после него.
_SOFT_HYPHEN = re.compile(r"[￾­]\s*\n?\s*")
_DASHES = str.maketrans({"–": "-", "—": "-", "−": "-", "‒": "-", "‑": "-"})
_SPACES = re.compile(r"[ \t   ]+")


def normalize(text: str) -> str:
    """Текст страницы для индекса и проверки: без мягких переносов, единые тире и пробелы."""
    text = unicodedata.normalize("NFC", text or "")
    text = _SOFT_HYPHEN.sub("", text)
    text = text.translate(_DASHES).replace("…", "...").replace("\r", "")
    text = _SPACES.sub(" ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


_WORD = re.compile(r"[a-zа-яё]+(?:-[a-zа-яё]+)*|\d+(?:[.,]\d+)?", re.IGNORECASE)

_STOP = set(
    """и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот
    от меня еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять уж
    вам ведь там потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб без будто
    чего раз тоже себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один почти мой
    тем чтобы нее сейчас были куда зачем всех никогда можно при наконец два об другой хоть после над больше
    тот через эти нас про всего них какая много разве три эту моя впрочем хорошо свою этой перед иногда лучше
    чуть том нельзя такой им более всегда конечно всю между это также который которые которая которых
    является являются стр рис см табл""".split()
)


@lru_cache(maxsize=200_000)
def stem(word: str) -> str:
    word = word.lower().replace("ё", "е")
    if word[0].isdigit():
        return word.replace(",", ".")
    if re.match(r"[a-z]", word):
        return _EN.stemWord(word)
    return _RU.stemWord(word)


def tokens(text: str) -> list[str]:
    out = []
    for m in _WORD.finditer(text.lower()):
        w = m.group(0)
        if w in _STOP or (len(w) < 2 and not w.isdigit()):
            continue
        for part in w.split("-") if "-" in w and not w[0].isdigit() else [w]:
            if part and part not in _STOP:
                out.append(stem(part))
    return out


_NUMBER = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)(?![\w])")


def canonical_number(raw: str) -> str:
    s = raw.replace(",", ".")
    if "." in s:
        s = s.rstrip("0").rstrip(".") if not s.endswith(".") else s[:-1]
    s = s.lstrip("0") or "0"
    if s.startswith("."):
        s = "0" + s
    return s


def numbers_in(text: str) -> set[str]:
    """Все числа страницы в каноническом виде: «0,25» и «0.25» совпадают, «25,0» равно «25»."""
    found = set()
    for m in re.finditer(r"\d+(?:[.,]\d+)?", text):
        found.add(canonical_number(m.group(0)))
    return found
