#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WOSB Vault — авторизация через WOSB ID.

Переиспользует механизм WOSB Code: токен хранится в
~/.config/wosb-code/config.json, валидируется через /api/auth/token.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

# Единый конфиг WOSB (как в WOSB Code).
CONFIG_DIR = Path.home() / ".config" / "wosb-code"
CONFIG_PATH = CONFIG_DIR / "config.json"
DEFAULT_SITE_URL = "https://ai.wosb-chat.us.ci"


def _read_json(path: Path, default=None) -> dict:
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return dict(default or {})


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def get_site_url() -> str:
    return str(_read_json(CONFIG_PATH).get("site_url") or DEFAULT_SITE_URL).rstrip("/")


def get_vault_token() -> str:
    """Вернуть сохранённый токен WOSB ID (или пустую строку)."""
    return str(_read_json(CONFIG_PATH).get("token") or "").strip()


def save_vault_token(token: str, site_url: str | None = None) -> None:
    """Сохранить токен WOSB ID в единый конфиг."""
    cfg = _read_json(CONFIG_PATH)
    cfg["token"] = str(token or "").strip()
    if site_url:
        cfg["site_url"] = site_url
    _write_json(CONFIG_PATH, cfg)


def clear_vault_token() -> None:
    cfg = _read_json(CONFIG_PATH)
    cfg.pop("token", None)
    _write_json(CONFIG_PATH, cfg)


def mask_token(token: str) -> str:
    token = str(token or "")
    if len(token) <= 12:
        return token[:4] + "…"
    return token[:10] + "…" + token[-4:]


def validate_vault_token(token: str, site_url: str | None = None):
    """Валидировать токен через WOSB ID шлюз. Возвращает (ok, info)."""
    if requests is None:
        return False, "Пакет requests не установлен"
    url = (site_url or get_site_url()).rstrip("/") + "/api/auth/token"
    try:
        r = requests.post(url, json={"token": str(token or "").strip()}, timeout=20)
        try:
            data = r.json()
        except Exception:
            data = {}
        if r.ok and isinstance(data, dict) and data.get("ok"):
            return True, data
        return False, (data or {}).get("error") or f"HTTP {r.status_code}"
    except Exception as e:
        return False, f"Не удалось связаться с {url}: {e}"


def vault_login(force: bool = False, non_interactive: bool = False) -> str:
    """Войти через WOSB ID. Возвращает токен (или '' если пропущен).

    В неинтерактивном режиме не запрашивает ввод — возвращает текущий токен или ''.
    """
    current = get_vault_token()
    if current and not force:
        return current

    if non_interactive:
        return ""

    print(f"Токен авторизации берётся в личном кабинете: {get_site_url()}")
    token = input("Токен WOSB ID (Enter — пропустить, локальная работа): ").strip()
    if not token:
        if current:
            return current
        print("Токен не введён: локальная работа без синхронизации.")
        return ""
    ok, info = validate_vault_token(token)
    if not ok:
        print(f"Токен не принят: {info}")
        return current or ""
    save_vault_token(token)
    print(f"Токен принят и сохранён: {mask_token(token)}")
    return token


def is_authenticated() -> bool:
    """Есть ли валидный токен (простая проверка presence)."""
    return bool(get_vault_token())


if __name__ == "__main__":  # pragma: no cover
    vault_login()
