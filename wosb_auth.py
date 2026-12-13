#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WOSB Vault — авторизация через WOSB ID.

Переиспользует механизм WOSB Code: токен хранится в
~/.config/wosb-code/config.json, валидируется через /api/auth/token.

Поддерживаются два вида токенов:
  * ``wosb-api//<payload>`` — токен WOSB API (локальная структурная проверка,
    затем попытка проверки на шлюзе, если сеть доступна);
  * произвольный токен WOSB ID — проверяется через ``<site_url>/api/auth/token``.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

# Единый конфиг WOSB (как в WOSB Code).
CONFIG_DIR = Path.home() / ".config" / "wosb-code"
CONFIG_PATH = CONFIG_DIR / "config.json"
DEFAULT_SITE_URL = "https://ai.wosb-chat.us.ci"

WOSB_API_PREFIX = "wosb-api//"
_WOSB_API_RE = re.compile(r"^wosb-api//[A-Za-z0-9_\-./=:%+]{8,512}$")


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


def is_wosb_api_token(token: str) -> bool:
    """Токен формата ``wosb-api//...``."""
    return str(token or "").strip().startswith(WOSB_API_PREFIX)


def token_payload(token: str) -> str:
    token = str(token or "").strip()
    if is_wosb_api_token(token):
        return token[len(WOSB_API_PREFIX):]
    return token


def mask_token(token: str) -> str:
    token = str(token or "")
    if len(token) <= 12:
        return token[:4] + "…"
    return token[:10] + "…" + token[-4:]


def validate_token_format(token: str) -> tuple[bool, str]:
    """Структурная проверка токена без сети."""
    token = str(token or "").strip()
    if not token:
        return False, "Токен пуст"
    if len(token) < 12:
        return False, "Токен слишком короткий"
    if len(token) > 4096:
        return False, "Токен слишком длинный"
    if any(ch.isspace() for ch in token):
        return False, "Токен содержит пробелы"
    if token.startswith(WOSB_API_PREFIX):
        if not _WOSB_API_RE.match(token):
            return False, "Неверный формат токена wosb-api// (ожидается wosb-api//<ключ>)"
        if not token_payload(token):
            return False, "Пустой ключ в токене wosb-api//"
    return True, ""


def save_vault_token(token: str, site_url: str | None = None) -> None:
    """Сохранить токен WOSB ID в единый конфиг (~/.config/wosb-code/config.json)."""
    import time

    token = str(token or "").strip()
    cfg = _read_json(CONFIG_PATH)
    cfg["token"] = token
    cfg["token_type"] = "wosb-api" if is_wosb_api_token(token) else "wosb-id"
    cfg["saved_at"] = int(time.time())
    if site_url:
        cfg["site_url"] = str(site_url).rstrip("/")
    _write_json(CONFIG_PATH, cfg)


def clear_vault_token() -> None:
    cfg = _read_json(CONFIG_PATH)
    cfg.pop("token", None)
    cfg.pop("token_type", None)
    _write_json(CONFIG_PATH, cfg)


def validate_vault_token(token: str, site_url: str | None = None):
    """Валидировать токен напрямую через облачный шлюз WOSB ID.

    Возвращает (ok, info). Токен передаётся и в теле запроса, и в заголовке
    ``Authorization: Bearer <token>`` — как того требует облачный сайт.
    """
    token = str(token or "").strip()
    ok, err = validate_token_format(token)
    if not ok:
        return False, err

    is_api = is_wosb_api_token(token)
    url = (site_url or get_site_url()).rstrip("/") + "/api/auth/token"

    if requests is None:
        # Без requests офлайн-токен всё равно валиден по формату.
        if is_api:
            return True, {"ok": True, "offline": True, "type": "wosb-api"}
        return False, "Пакет requests не установлен"

    payload = {
        "token": token,
        "api_key": token_payload(token) if is_api else token,
    }
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        r = requests.post(url, json=payload, headers=headers, timeout=8)
        try:
            data = r.json()
        except Exception:
            data = {}
        if r.ok and isinstance(data, dict) and data.get("ok"):
            return True, data
        # 404/405/501 — шлюз не умеет проверять токены: для wosb-api// это нормально.
        if is_api and r.status_code in (404, 405, 501):
            return True, {"ok": True, "offline": True, "http": r.status_code, "type": "wosb-api"}
        if not is_api:
            return False, (data or {}).get("error") or f"HTTP {r.status_code}"
    except Exception as e:
        if is_api:
            return True, {"ok": True, "offline": True, "reason": str(e), "type": "wosb-api"}
        return False, f"Не удалось связаться с {url}: {e}"

    # wosb-api//: сервер ответил, но не подтвердил токен — отклоняем.
    return False, (data or {}).get("error") or f"HTTP {r.status_code}"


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
    """Есть ли сохранённый токен (проверка presence)."""
    return bool(get_vault_token())


if __name__ == "__main__":  # pragma: no cover
    vault_login()
