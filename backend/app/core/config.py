from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
PLACEHOLDER_HINTS = ("填写", "你的", "change-me")


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ[key] = value


@dataclass(frozen=True)
class MaterialSource:
    key: str
    label: str
    source_type: str
    path: Path
    priority: int
    configured: bool

    @property
    def exists(self) -> bool:
        return self.configured and self.path.exists()


@dataclass(frozen=True)
class Settings:
    project_root: Path
    openai_api_key: str
    openai_base_url: str
    openai_model: str
    geo_article_model: str
    geo_article_web_search_enabled: bool
    obsidian_vault_path: Path
    material_sources: tuple[MaterialSource, ...]
    local_data_dir: Path
    log_level: str
    max_context_chars: int
    temperature: float
    database_url: str

    @property
    def openai_configured(self) -> bool:
        return all(
            _is_real_value(value)
            for value in (self.openai_api_key, self.openai_base_url, self.openai_model)
        )


def _resolve_path(value: str, fallback: str) -> Path:
    raw = value or fallback
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def _is_real_value(value: str) -> bool:
    stripped = value.strip()
    return bool(stripped) and not any(hint in stripped for hint in PLACEHOLDER_HINTS)


def _first_env(keys: tuple[str, ...]) -> str:
    for key in keys:
        value = os.getenv(key, "")
        if value:
            return value
    return ""


def _source_from_env(
    *,
    key: str,
    label: str,
    source_type: str,
    env_keys: tuple[str, ...],
    fallback: Path,
    priority: int,
    fallback_configured: bool = False,
) -> MaterialSource:
    raw = _first_env(env_keys)
    configured_from_env = _is_real_value(raw)
    configured = configured_from_env or fallback_configured
    path = _resolve_path(raw if configured_from_env else "", fallback.as_posix())
    return MaterialSource(
        key=key,
        label=label,
        source_type=source_type,
        path=path,
        priority=priority,
        configured=configured,
    )


def _build_material_sources(obsidian_vault_path: Path, vault_configured: bool) -> tuple[MaterialSource, ...]:
    return (
        _source_from_env(
            key="frameworks",
            label="细分领域爆款文案框架",
            source_type="framework",
            env_keys=("COPY_FRAMEWORKS_PATH", "FRAMEWORK_LIBRARY_PATH"),
            fallback=PROJECT_ROOT / "backend" / "local_materials" / "frameworks",
            priority=100,
            fallback_configured=True,
        ),
        _source_from_env(
            key="hot_copy_references",
            label="爆款文案参考",
            source_type="hot_reference",
            env_keys=("HOT_COPY_REFERENCE_PATH", "COPY_REFERENCE_PATH"),
            fallback=obsidian_vault_path / "raw" / "videos" / "爆款文案参考",
            priority=96,
            fallback_configured=vault_configured,
        ),
        _source_from_env(
            key="domain_knowledge",
            label="细分领域爆款文案知识库",
            source_type="domain_knowledge",
            env_keys=("NICHE_COPY_KNOWLEDGE_PATH", "VIDEO_KNOWLEDGE_PATH"),
            fallback=obsidian_vault_path / "Wiki" / "爆款视频文案知识库",
            priority=90,
            fallback_configured=vault_configured,
        ),
        _source_from_env(
            key="cross_domain",
            label="跨领域知识库",
            source_type="cross_domain",
            env_keys=("CROSS_DOMAIN_KNOWLEDGE_PATH",),
            fallback=obsidian_vault_path / "Wiki" / "跨领域知识库",
            priority=70,
            fallback_configured=vault_configured,
        ),
        _source_from_env(
            key="obsidian_sources",
            label="Obsidian 引用资料",
            source_type="reference",
            env_keys=("OBSIDIAN_SOURCES_PATH",),
            fallback=obsidian_vault_path / "Wiki" / "sources",
            priority=60,
            fallback_configured=vault_configured,
        ),
        _source_from_env(
            key="obsidian_raw",
            label="Obsidian raw 原素材",
            source_type="raw",
            env_keys=("OBSIDIAN_RAW_PATH",),
            fallback=obsidian_vault_path / "raw",
            priority=40,
            fallback_configured=vault_configured,
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_dotenv(PROJECT_ROOT / ".env")

    local_data_dir = _resolve_path(os.getenv("LOCAL_DATA_DIR", ""), "./data")
    local_data_dir.mkdir(parents=True, exist_ok=True)

    obsidian_vault_raw = os.getenv("OBSIDIAN_VAULT_PATH", "")
    obsidian_vault_path = _resolve_path(
        obsidian_vault_raw,
        "./materials",
    )
    vault_configured = _is_real_value(obsidian_vault_raw)
    material_sources = _build_material_sources(obsidian_vault_path, vault_configured)

    database_path = local_data_dir / "baokuanwenan.sqlite3"

    return Settings(
        project_root=PROJECT_ROOT,
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-5.5"),
        geo_article_model=os.getenv("GEO_ARTICLE_MODEL", "gpt-5.6").strip() or "gpt-5.6",
        geo_article_web_search_enabled=os.getenv("GEO_ARTICLE_WEB_SEARCH_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"},
        obsidian_vault_path=obsidian_vault_path,
        material_sources=material_sources,
        local_data_dir=local_data_dir,
        log_level=os.getenv("LOG_LEVEL", "info"),
        max_context_chars=int(os.getenv("MAX_CONTEXT_CHARS", "12000")),
        temperature=float(os.getenv("TEMPERATURE", "0.7")),
        database_url=f"sqlite:///{database_path.as_posix()}",
    )
