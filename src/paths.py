"""AppArmor-confined XDG directory resolution for DeckRepeat."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_APP_PKG = "deckrepeat.plm"


def get_app_pkg() -> str:
    """Return unversioned click package identifier for XDG subdirectories."""
    raw = os.environ.get("APP_ID", DEFAULT_APP_PKG).strip()
    if not raw:
        return DEFAULT_APP_PKG
    return raw.split("_")[0]


def _xdg_base(env_name: str, fallback_rel: str) -> Path:
    override_root = os.environ.get("DECKREPEAT_HOME", "").strip()
    if override_root:
        root = Path(override_root)
        mapping = {
            "XDG_DATA_HOME": root / "data",
            "XDG_CACHE_HOME": root / "cache",
            "XDG_CONFIG_HOME": root / "config",
        }
        return mapping[env_name]
    val = os.environ.get(env_name, "").strip()
    if val:
        return Path(val)
    return Path.home() / fallback_rel


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_data_dir() -> Path:
    return _ensure_dir(_xdg_base("XDG_DATA_HOME", ".local/share") / get_app_pkg())


def get_cache_dir() -> Path:
    return _ensure_dir(_xdg_base("XDG_CACHE_HOME", ".cache") / get_app_pkg())


def get_config_dir() -> Path:
    return _ensure_dir(_xdg_base("XDG_CONFIG_HOME", ".config") / get_app_pkg())


def get_media_dir() -> Path:
    return _ensure_dir(get_data_dir() / "media")


def get_exports_dir() -> Path:
    return _ensure_dir(get_cache_dir() / "exports")


def get_tmp_dir() -> Path:
    return _ensure_dir(get_cache_dir() / "tmp")


def get_db_path() -> Path:
    return get_data_dir() / "deckrepeat.db"
