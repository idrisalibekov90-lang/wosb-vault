#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WOSB Vault — BYOK провайдеры LLM (WOSB AI, Groq, OpenRouter, DeepSeek, Gemini, Ollama, кастомный base_url).

Поддерживает любые OpenAI-совместимые API. Ключи хранятся в ~/.config/wosb-vault/providers.json
с правами 0600 и никогда не попадают в логи.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

CONFIG_DIR = Path.home() / ".config" / "wosb-vault"
PROVIDERS_PATH = CONFIG_DIR / "providers.json"
DEFAULT_PROVIDER = "wosb-ai"

# Предустановленные провайдеры (базовый URL + модель по умолчанию).
PRESET_PROVIDERS = {
    "wosb-ai": {
        "name": "WOSB AI",
        "base_url": "https://ai.wosb-chat.us.ci/api/v1",
        "default_model": "groq_gpt_120",
    },
    "groq": {
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
    },
    "openrouter": {
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "qwen/qwen-2.5-coder-32b-instruct:free",
    },
    "deepseek": {
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
    },
    "gemini": {
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
    },
    "ollama": {
        "name": "Ollama (локально)",
        "base_url": "http://localhost:11434/v1",
        "default_model": "llama3.1",
    },
}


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


def mask_key(key: str) -> str:
    key = str(key or "")
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return key[:4] + "…" + "*" * (len(key) - 8) + key[-4:]


def list_providers() -> dict:
    """Вернуть все сохранённые провайдеры (с замаскированными ключами)."""
    data = _read_json(PROVIDERS_PATH, {"providers": {}, "active": DEFAULT_PROVIDER})
    providers = data.get("providers", {})
    result = {}
    for key, val in providers.items():
        if not isinstance(val, dict):
            continue
        result[key] = {
            "name": val.get("name", key),
            "base_url": val.get("base_url", ""),
            "model": val.get("model", ""),
            "active": val.get("active", False),
            "api_key": mask_key(val.get("api_key", "")),
        }
    return result, data.get("active", DEFAULT_PROVIDER)


def get_provider(key: str) -> Optional[dict]:
    data = _read_json(PROVIDERS_PATH, {"providers": {}})
    return data.get("providers", {}).get(key)


def get_active_provider() -> Optional[dict]:
    data = _read_json(PROVIDERS_PATH, {"providers": {}, "active": DEFAULT_PROVIDER})
    active = data.get("active", DEFAULT_PROVIDER)
    return data.get("providers", {}).get(active)


def add_provider(
    key: str,
    name: str,
    base_url: str,
    model: str,
    api_key: str,
    active: bool = False,
) -> None:
    """Добавить или обновить провайдера. Ключ шифруется только правами файла 0600."""
    data = _read_json(PROVIDERS_PATH, {"providers": {}, "active": DEFAULT_PROVIDER})
    if active:
        for p in data.get("providers", {}).values():
            if isinstance(p, dict):
                p["active"] = False
    data.setdefault("providers", {})[key] = {
        "name": name,
        "base_url": base_url.rstrip("/"),
        "model": model,
        "api_key": api_key,
        "active": active,
    }
    if active or not data.get("active"):
        data["active"] = key
    _write_json(PROVIDERS_PATH, data)


def remove_provider(key: str) -> None:
    data = _read_json(PROVIDERS_PATH, {"providers": {}, "active": DEFAULT_PROVIDER})
    data.get("providers", {}).pop(key, None)
    if data.get("active") == key:
        data["active"] = DEFAULT_PROVIDER
    _write_json(PROVIDERS_PATH, data)


def set_active(key: str) -> None:
    data = _read_json(PROVIDERS_PATH, {"providers": {}, "active": DEFAULT_PROVIDER})
    if key in data.get("providers", {}):
        data["active"] = key
        _write_json(PROVIDERS_PATH, data)


def preset_names() -> list[str]:
    return sorted(PRESET_PROVIDERS.keys())


def get_preset(key: str) -> Optional[dict]:
    return PRESET_PROVIDERS.get(key)


class LLMProvider:
    """Один провайдер LLM с методом чата."""

    def __init__(self, key: str, cfg: dict) -> None:
        self.key = key
        self.cfg = cfg
        self.base_url = cfg.get("base_url", "").rstrip("/")
        self.model = cfg.get("model", "")
        self.api_key = cfg.get("api_key", "")

    def chat(self, messages: list[dict], temperature: float = 0.7, timeout: int = 120) -> str:
        """Отправить чат-запрос. Возвращает текст ответа или строку с ошибкой."""
        if requests is None:
            return "Ошибка: пакет requests не установлен."
        if not self.base_url or not self.model:
            return "Ошибка: провайдер не настроен (base_url или модель)."

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if r.status_code == 401:
                return "Ошибка: неверный API-ключ провайдера."
            if r.status_code == 429:
                return "Ошибка: превышен лимит запросов провайдера."
            if r.status_code >= 500:
                return f"Ошибка провайдера: HTTP {r.status_code}."
            r.raise_for_status()
            data = r.json()
            choice = data.get("choices", [{}])[0]
            msg = choice.get("message", {})
            return str(msg.get("content", "") or "")
        except requests.exceptions.Timeout:
            return "Ошибка: таймаут запроса к провайдеру."
        except requests.exceptions.ConnectionError:
            return f"Ошибка: нет соединения с {self.base_url}."
        except Exception as e:
            return f"Ошибка провайдера {self.key}: {e}"

    def summarize(self, text: str, max_chars: int = 2000) -> str:
        """Пересказать текст (для документов и файлов)."""
        prompt = [
            {"role": "system", "content": "Ты助手 для краткого пересказа текста на русском."},
            {
                "role": "user",
                "content": f"Перескажи следующий текст кратко (до {max_chars} символов), сохранив ключевые мысли:\n\n{text[:4000]}",
            },
        ]
        return self.chat(prompt, temperature=0.3, timeout=60)

    def answer_about_document(self, question: str, context: str) -> str:
        """Ответить на вопрос по контексту документа."""
        prompt = [
            {
                "role": "system",
                "content": "Ты ассистент для ответа на вопросы по документу. Отвечай только на основе предоставленного контекста. Если ответа нет в контексте — скажи, что информации недостаточно.",
            },
            {
                "role": "user",
                "content": f"Контекст документа:\n{context[:6000]}\n\nВопрос: {question}",
            },
        ]
        return self.chat(prompt, temperature=0.3, timeout=120)


def get_provider_for_key(key: str) -> Optional[LLMProvider]:
    cfg = get_provider(key)
    if not cfg:
        return None
    return LLMProvider(key, cfg)


def get_active_llm() -> Optional[LLMProvider]:
    cfg = get_active_provider()
    if not cfg:
        return None
    return LLMProvider(cfg.get("name", "").lower().replace(" ", "-"), cfg)


def is_any_provider_configured() -> bool:
    data = _read_json(PROVIDERS_PATH, {"providers": {}})
    for p in data.get("providers", {}).values():
        if isinstance(p, dict) and p.get("api_key"):
            return True
    return False


if __name__ == "__main__":  # pragma: no cover
    provs, active = list_providers()
    print("Активный провайдер:", active)
    for k, v in provs.items():
        print(f"  {k}: {v['name']} — {mask_key(v['api_key'])}")
