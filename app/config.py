"""Настройки приложения. Все внешние адреса и ключи задаются переменными окружения (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Читает .env без сторонних библиотек. Уже заданные переменные окружения не перезаписываются."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv(ROOT / ".env")


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _flag(name: str, default: bool = False) -> bool:
    value = _get(name, "1" if default else "0").lower()
    return value in {"1", "true", "yes", "on", "да"}


@dataclass(frozen=True)
class Settings:
    mock_ml_url: str
    mock_toir_url: str
    llm_base_url: str
    llm_api_key: str
    llm_auth: str
    llm_model: str
    llm_folder_id: str
    embed_url: str
    embed_doc_model: str
    embed_query_model: str
    price_in_per_1k_rub: float
    price_out_per_1k_rub: float
    price_embed_per_1k_rub: float
    data_dir: Path
    index_dir: Path
    manuals_dir: Path
    config_dir: Path
    db_path: Path
    http_timeout: float
    public_demo: bool
    daily_token_limit: int

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_model) and (bool(self.llm_api_key) or self.llm_auth == "metadata")


def load_settings() -> Settings:
    folder = _get("LLM_FOLDER_ID")
    model = _get("LLM_MODEL", f"gpt://{folder}/aliceai-llm-flash/latest" if folder else "")
    return Settings(
        mock_ml_url=_get("MOCK_ML_URL", "http://127.0.0.1:8001").rstrip("/"),
        mock_toir_url=_get("MOCK_TOIR_URL", "http://127.0.0.1:8002").rstrip("/"),
        llm_base_url=_get("LLM_BASE_URL", "https://llm.api.cloud.yandex.net/v1").rstrip("/"),
        llm_api_key=_get("LLM_API_KEY"),
        llm_auth=_get("LLM_AUTH", "key").lower(),
        llm_model=model,
        llm_folder_id=folder,
        embed_url=_get("EMBED_URL", "https://llm.api.cloud.yandex.net/foundationModels/v1/textEmbedding"),
        embed_doc_model=_get("EMBED_DOC_MODEL", f"emb://{folder}/text-search-doc/latest" if folder else ""),
        embed_query_model=_get("EMBED_QUERY_MODEL", f"emb://{folder}/text-search-query/latest" if folder else ""),
        # цены Yandex AI Studio с НДС на 27.11.2026, синхронный режим Alice AI LLM Flash
        price_in_per_1k_rub=float(_get("LLM_PRICE_IN_PER_1K_RUB", "0.1") or 0.1),
        price_out_per_1k_rub=float(_get("LLM_PRICE_OUT_PER_1K_RUB", "0.2") or 0.2),
        price_embed_per_1k_rub=float(_get("EMBED_PRICE_PER_1K_RUB", "0.0101") or 0.0101),
        data_dir=Path(_get("DATA_DIR", str(ROOT / "data"))),
        index_dir=Path(_get("INDEX_DIR", str(ROOT / "data" / "index"))),
        manuals_dir=Path(_get("MANUALS_DIR", str(ROOT / "data" / "manuals"))),
        config_dir=Path(_get("CONFIG_DIR", str(ROOT / "config"))),
        db_path=Path(_get("DB_PATH", str(ROOT / "var" / "mechanic.sqlite3"))),
        http_timeout=float(_get("HTTP_TIMEOUT", "15") or 15),
        public_demo=_flag("PUBLIC_DEMO"),
        daily_token_limit=int(_get("DAILY_TOKEN_LIMIT", "1000000") or 1000000),
    )


settings = load_settings()
