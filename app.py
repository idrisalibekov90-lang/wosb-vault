#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WOSB Vault — FastAPI сервер с адаптивным PWA-фронтендом.

Запуск:
    python app.py          (http://localhost:8788)
    uvicorn app:app        (для production)
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

try:
    from fastapi import FastAPI, Request, UploadFile, File, Form, HTTPException
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
    from fastapi.staticfiles import StaticFiles
except ImportError:  # pragma: no cover
    FastAPI = None  # type: ignore

try:
    from wosb_auth import (
        get_vault_token,
        save_vault_token,
        validate_vault_token,
        vault_login,
        is_authenticated,
        mask_token,
        CONFIG_PATH as AUTH_CONFIG_PATH,
    )
except ImportError:  # pragma: no cover
    # Auth functions will be available only with proper installation
    get_vault_token = None  # type: ignore
    save_vault_token = None  # type: ignore
    validate_vault_token = None  # type: ignore
    vault_login = None  # type: ignore
    is_authenticated = None  # type: ignore
    mask_token = None  # type: ignore
    AUTH_CONFIG_PATH = None  # type: ignore

try:
    from llm_providers import (
        list_providers,
        add_provider,
        remove_provider,
        set_active,
        get_active_llm,
        is_any_provider_configured,
        preset_names,
        get_preset,
        LLMProvider,
    )
except ImportError:  # pragma: no cover
    list_providers = None  # type: ignore
    add_provider = None  # type: ignore
    remove_provider = None  # type: ignore
    set_active = None  # type: ignore
    get_active_llm = None  # type: ignore
    is_any_provider_configured = None  # type: ignore
    preset_names = None  # type: ignore
    get_preset = None  # type: ignore
    LLMProvider = None  # type: ignore

try:
    from onnx_engine import (
        EMBEDDER,
        embed_text,
        semantic_rank,
        sort_files_by_folder,
        ONNX_AVAILABLE,
    )
except ImportError:  # pragma: no cover
    EMBEDDER = None  # type: ignore
    embed_text = None  # type: ignore
    semantic_rank = None  # type: ignore
    sort_files_by_folder = None  # type: ignore
    ONNX_AVAILABLE = False  # type: ignore

APP_NAME = "WOSB Vault"
APP_VERSION = "1.0.0"

VAULT_DIR = Path(__file__).resolve().parent / "vault_storage"
VAULT_DIR.mkdir(parents=True, exist_ok=True)

INDEX_PATH = VAULT_DIR / "index.json"

app = FastAPI(title=APP_NAME, version=APP_VERSION)

# Встроенный статический фронтенд (PWA) — раздаём из этой же папки.
STATIC_DIR = Path(__file__).resolve().parent
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ---------- Вспомогательные функции хранилища ----------

def _load_index() -> dict:
    try:
        if INDEX_PATH.is_file():
            return json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"files": {}, "folders": {}, "updated": 0}


def _save_index(index: dict) -> None:
    index["updated"] = int(time.time())
    try:
        INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _scan_vault_dir() -> list[dict]:
    """Сканировать VAULT_DIR и вернуть список файлов/папок."""
    items = []
    try:
        for entry in sorted(VAULT_DIR.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
            rel = entry.name
            if entry.is_dir():
                items.append({
                    "name": rel,
                    "path": rel,
                    "is_dir": True,
                    "size": 0,
                    "mtime": entry.stat().st_mtime,
                })
            else:
                items.append({
                    "name": rel,
                    "path": rel,
                    "is_dir": False,
                    "size": entry.stat().st_size,
                    "mtime": entry.stat().st_mtime,
                    "ext": entry.suffix.lower(),
                })
    except Exception:
        pass
    return items


def _read_file_safe(rel_path: str) -> Optional[str]:
    p = (VAULT_DIR / rel_path).resolve()
    if not str(p).startswith(str(VAULT_DIR.resolve())):
        return None
    if not p.is_file():
        return None
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None


# ---------- Публичные API ----------

@app.get("/")
async def root():
    index_html = STATIC_DIR / "index.html"
    if index_html.is_file():
        return FileResponse(index_html)
    return HTMLResponse("<h1>WOSB Vault</h1><p>Frontend не найден.</p>")


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "app": APP_NAME,
        "version": APP_VERSION,
        "authenticated": is_authenticated(),
        "onnx": ONNX_AVAILABLE and EMBEDDER.is_ready(),
        "llm_configured": is_any_provider_configured(),
    }


@app.get("/api/auth/status")
async def auth_status():
    return {
        "authenticated": is_authenticated(),
        "token": mask_token(get_vault_token()) if get_vault_token() else "",
    }


@app.post("/api/auth/login")
async def auth_login(request: Request):
    body = await request.json()
    token = str(body.get("token", "")).strip()
    site_url = str(body.get("site_url", "")).strip() or None
    if not token:
        return JSONResponse({"ok": False, "error": "Токен не указан"}, status_code=400)
    ok, info = validate_vault_token(token, site_url)
    if ok:
        save_vault_token(token, site_url)
        return {"ok": True, "token": mask_token(token)}
    return JSONResponse({"ok": False, "error": str(info)}, status_code=401)


@app.post("/api/auth/logout")
async def auth_logout():
    clear_vault_token()
    return {"ok": True}


@app.get("/api/files")
async def list_files():
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    items = _scan_vault_dir()
    items = sort_files_by_folder(items)
    return {"ok": True, "items": items}


@app.post("/api/files/upload")
async def upload_file(file: UploadFile = File(...)):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    dest = VAULT_DIR / file.filename
    try:
        with open(dest, "wb") as out:
            shutil.copyfileobj(file.file, out)
    finally:
        file.file.close()
    return {"ok": True, "name": file.filename, "size": dest.stat().st_size}


@app.get("/api/files/{rel_path:path}")
async def read_file(rel_path: str):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    content = _read_file_safe(rel_path)
    if content is None:
        raise HTTPException(status_code=404, detail="Файл не найден")
    return {"ok": True, "path": rel_path, "content": content}


@app.delete("/api/files/{rel_path:path}")
async def delete_file(rel_path: str):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    p = (VAULT_DIR / rel_path).resolve()
    if not str(p).startswith(str(VAULT_DIR.resolve())):
        raise HTTPException(status_code=403, detail="Недопустимый путь")
    if not p.exists():
        raise HTTPException(status_code=404, detail="Файл не найден")
    if p.is_dir():
        shutil.rmtree(str(p))
    else:
        p.unlink()
    return {"ok": True}


@app.post("/api/search")
async def search_files(request: Request):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    body = await request.json()
    query = str(body.get("query", "")).strip()
    if not query:
        return {"ok": True, "results": []}
    items = _scan_vault_dir()
    # Загружаем содержимое текстовых файлов для семантического поиска.
    for item in items:
        if not item["is_dir"] and item.get("ext") in (".txt", ".md", ".py", ".json", ".csv", ".log"):
            content = _read_file_safe(item["path"]) or ""
            item["content"] = content
    results = semantic_rank(query, items, key="content", top_k=20)
    return {"ok": True, "results": results, "query": query}


@app.get("/api/llm/providers")
async def llm_providers_list():
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    providers, active = list_providers()
    return {"ok": True, "providers": providers, "active": active, "presets": preset_names()}


@app.post("/api/llm/providers")
async def llm_providers_add(request: Request):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    body = await request.json()
    key = str(body.get("key", "")).strip()
    name = str(body.get("name", key)).strip()
    base_url = str(body.get("base_url", "")).strip()
    model = str(body.get("model", "")).strip()
    api_key = str(body.get("api_key", "")).strip()
    active = bool(body.get("active", False))
    preset = get_preset(key)
    if preset and not base_url:
        base_url = preset["base_url"]
    if preset and not model:
        model = preset["default_model"]
    if not key or not base_url or not model or not api_key:
        return JSONResponse({"ok": False, "error": "Все поля обязательны"}, status_code=400)
    add_provider(key, name, base_url, model, api_key, active=active)
    return {"ok": True}


@app.delete("/api/llm/providers/{key}")
async def llm_providers_remove(key: str):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    remove_provider(key)
    return {"ok": True}


@app.post("/api/llm/providers/{key}/active")
async def llm_providers_set_active(key: str):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    set_active(key)
    return {"ok": True}


@app.post("/api/llm/chat")
async def llm_chat(request: Request):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    llm = get_active_llm()
    if not llm:
        return JSONResponse({"ok": False, "error": "Нет настроенных провайдеров LLM"}, status_code=400)
    body = await request.json()
    messages = body.get("messages", [])
    temperature = float(body.get("temperature", 0.7))
    result = llm.chat(messages, temperature=temperature)
    return {"ok": True, "response": result, "provider": llm.key}


@app.post("/api/llm/summarize")
async def llm_summarize(request: Request):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    llm = get_active_llm()
    if not llm:
        return JSONResponse({"ok": False, "error": "Нет настроенных провайдеров LLM"}, status_code=400)
    body = await request.json()
    text = str(body.get("text", ""))
    if not text:
        return JSONResponse({"ok": False, "error": "Текст пуст"}, status_code=400)
    result = llm.summarize(text)
    return {"ok": True, "summary": result, "provider": llm.key}


@app.post("/api/llm/ask-document")
async def llm_ask_document(request: Request):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    llm = get_active_llm()
    if not llm:
        return JSONResponse({"ok": False, "error": "Нет настроенных провайдеров LLM"}, status_code=400)
    body = await request.json()
    question = str(body.get("question", ""))
    rel_path = str(body.get("path", ""))
    if not question or not rel_path:
        return JSONResponse({"ok": False, "error": "Нужен вопрос и путь к файлу"}, status_code=400)
    content = _read_file_safe(rel_path)
    if content is None:
        return JSONResponse({"ok": False, "error": "Файл не найден"}, status_code=404)
    result = llm.answer_about_document(question, content)
    return {"ok": True, "answer": result, "provider": llm.key}


@app.get("/api/onnx/status")
async def onnx_status():
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    return {
        "ok": True,
        "available": ONNX_AVAILABLE,
        "ready": EMBEDDER.is_ready(),
        "model": "rubert-tiny2",
        "embedding_dim": 312,
    }


@app.post("/api/onnx/embed")
async def onnx_embed(request: Request):
    if not is_authenticated():
        return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)
    body = await request.json()
    text = str(body.get("text", ""))
    if not text:
        return JSONResponse({"ok": False, "error": "Текст пуст"}, status_code=400)
    vec = embed_text(text)
    if vec is None:
        return JSONResponse({"ok": False, "error": "ONNX движок не готов"}, status_code=503)
    return {"ok": True, "embedding": vec, "dim": len(vec)}


if __name__ == "__main__":  # pragma: no cover
    try:
        import uvicorn
    except ImportError:
        uvicorn = None  # type: ignore

    if uvicorn is not None:
        uvicorn.run(app, host="0.0.0.0", port=8788)
    else:
        print("Uvicorn not available")
