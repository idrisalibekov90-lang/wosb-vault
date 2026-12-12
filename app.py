#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WOSB Vault — FastAPI сервер с адаптивным PWA-фронтендом.

Запуск:
    python app.py          (http://127.0.0.1:8788)
    uvicorn app:app        (для production)

Сборка .exe:
    pyinstaller --onefile --windowed ^
        --add-data "www;www" --add-data "models;models" app.py
"""

from __future__ import annotations

import sys
import os

# Заглушки потоков нужны для --windowed (PyInstaller): в exe без консоли
# sys.stdout / sys.stderr == None, а uvicorn и print() к ним обращаются.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import asyncio  # noqa: E402
import json  # noqa: E402
import mimetypes  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Optional  # noqa: E402
from urllib.parse import quote  # noqa: E402

try:
    from fastapi import FastAPI, Request, UploadFile, File, HTTPException, Query  # noqa: E402
    from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse  # noqa: E402
    from fastapi.staticfiles import StaticFiles  # noqa: E402
except ImportError:  # pragma: no cover
    FastAPI = None  # type: ignore

# ---------- Пути (учитываем PyInstaller) ----------

def _bundle_dir() -> Path:
    """Папка с ресурсами: sys._MEIPASS в onefile-сборке, иначе папка скрипта."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


def _data_dir() -> Path:
    """Папка для изменяемых данных (vault_storage).

    - WOSB_VAULT_DIR — явный override (используется Electron-оболочкой);
    - в .exe-сборке — %USERPROFILE%\\WOSB Vault (папка resources только для чтения);
    - в dev-режиме — папка проекта.
    """
    env_dir = os.environ.get("WOSB_VAULT_DIR", "").strip()
    if env_dir:
        try:
            return Path(env_dir).expanduser().resolve()
        except Exception:
            pass
    if getattr(sys, "frozen", False):
        return Path.home() / "WOSB Vault"
    return Path(__file__).resolve().parent


BUNDLE_DIR = _bundle_dir()
APP_DIR = _data_dir()
WWW_DIR = BUNDLE_DIR / "www"

APP_NAME = "WOSB Vault"
APP_VERSION = "1.0.0"
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 8788

VAULT_DIR = APP_DIR / "vault_storage"
VAULT_DIR.mkdir(parents=True, exist_ok=True)
INDEX_PATH = VAULT_DIR / "index.json"

# Локальный режим: хранилище работает без токена. Токен нужен только для
# синхронизации с WOSB ID. Включить обязательную авторизацию:
#   set WOSB_VAULT_REQUIRE_AUTH=1
AUTH_REQUIRED = os.environ.get("WOSB_VAULT_REQUIRE_AUTH", "0").strip().lower() not in (
    "0", "false", "no", ""
)

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".csv", ".tsv",
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json", ".jsonl",
    ".html", ".htm", ".css", ".scss", ".xml", ".yml", ".yaml", ".toml",
    ".ini", ".cfg", ".conf", ".env", ".bat", ".cmd", ".ps1", ".sh", ".sql",
    ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".kt", ".go", ".rs", ".rb", ".php",
}
MAX_TEXT_BYTES = 4 * 1024 * 1024
MAX_SEARCH_FILES = 2000

try:
    from wosb_auth import (
        get_vault_token,
        save_vault_token,
        validate_vault_token,
        vault_login,
        is_authenticated,
        mask_token,
        clear_vault_token,
        CONFIG_PATH as AUTH_CONFIG_PATH,
    )
except ImportError:  # pragma: no cover
    get_vault_token = None  # type: ignore
    save_vault_token = None  # type: ignore
    validate_vault_token = None  # type: ignore
    vault_login = None  # type: ignore
    is_authenticated = None  # type: ignore
    mask_token = None  # type: ignore
    clear_vault_token = None  # type: ignore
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


app = FastAPI(title=APP_NAME, version=APP_VERSION)

# Мобильное приложение (Capacitor: https://localhost, capacitor://localhost)
# и LAN-браузеры обращаются к серверу кросс-доменно — разрешаем CORS.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

# ---------- Авторизация (локальный режим по умолчанию) ----------

def _token() -> str:
    try:
        return get_vault_token() if get_vault_token else ""
    except Exception:
        return ""


def is_local_mode() -> bool:
    return not AUTH_REQUIRED


def auth_ok() -> bool:
    """Доступ разрешён: локальный режим или сохранённый токен."""
    if not AUTH_REQUIRED:
        return True
    try:
        return bool(is_authenticated and is_authenticated())
    except Exception:
        return False


def _unauthorized() -> JSONResponse:
    return JSONResponse({"ok": False, "error": "Не авторизован"}, status_code=401)


def _mask(token: str) -> str:
    try:
        return mask_token(token) if mask_token else token[:6] + "…"
    except Exception:
        return ""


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


def _safe_path(rel_path: str) -> Optional[Path]:
    """Безопасно разрешить путь внутри VAULT_DIR (защита от ../)."""
    rel_path = (rel_path or "").replace("\\", "/").strip("/")
    root = VAULT_DIR.resolve()
    p = (root / rel_path).resolve()
    try:
        p.relative_to(root)
    except ValueError:
        return None
    return p


def _rel(p: Path) -> str:
    return p.relative_to(VAULT_DIR.resolve()).as_posix()


def _attachment_header(name: str) -> str:
    """Content-Disposition с поддержкой не-ASCII имён файлов (RFC 5987)."""
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "'")
    return 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % (ascii_name, quote(name))


def _is_text_file(p: Path) -> bool:
    if p.suffix.lower() in TEXT_EXTS:
        return True
    try:
        if p.stat().st_size > MAX_TEXT_BYTES:
            return False
        chunk = p.open("rb").read(2048)
        if b"\x00" in chunk:
            return False
        chunk.decode("utf-8")
        return True
    except Exception:
        return False


def _scan_vault_dir(subdir: str = "") -> list[dict]:
    """Список файлов/папок в подпапке хранилища (пути через '/')."""
    base = _safe_path(subdir) if subdir else VAULT_DIR.resolve()
    if base is None or not base.is_dir():
        return []
    items = []
    try:
        for entry in sorted(base.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
            if entry.name in ("index.json", "__pycache__", ".git") or entry.name.startswith("."):
                continue
            try:
                st = entry.stat()
            except Exception:
                continue
            rel = _rel(entry)
            item = {
                "name": entry.name,
                "path": rel,
                "is_dir": entry.is_dir(),
                "size": 0 if entry.is_dir() else st.st_size,
                "mtime": st.st_mtime,
            }
            if entry.is_dir():
                item["ext"] = "/"
            else:
                item["ext"] = entry.suffix.lower()
                item["is_text"] = entry.suffix.lower() in TEXT_EXTS
            items.append(item)
    except Exception:
        pass
    return items


def _read_file_safe(rel_path: str, limit: int = MAX_TEXT_BYTES) -> Optional[str]:
    p = _safe_path(rel_path)
    if p is None or not p.is_file():
        return None
    try:
        data = p.open("rb").read(limit)
        return data.decode("utf-8", errors="replace")
    except Exception:
        return None


def _iter_text_files(root: Optional[Path] = None):
    """Рекурсивно перебрать текстовые файлы хранилища."""
    root = root or VAULT_DIR.resolve()
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "__pycache__"]
        for fn in filenames:
            if count >= MAX_SEARCH_FILES:
                return
            p = Path(dirpath) / fn
            if p.name == "index.json":
                continue
            if not _is_text_file(p):
                continue
            count += 1
            yield p


def _lan_ip() -> str:
    """Первый не-loopback IPv4 адрес машины (для QR с телефона)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                return ip
    except Exception:
        pass
    return "127.0.0.1"


# ---------- Публичные API ----------

@app.get("/", include_in_schema=False)
async def root():
    index_html = WWW_DIR / "index.html"
    if index_html.is_file():
        return FileResponse(index_html, media_type="text/html; charset=utf-8")
    return HTMLResponse(
        "<h1>WOSB Vault</h1><p>Frontend не найден: ожидался файл "
        f"{index_html}.</p>",
        status_code=404,
    )


@app.get("/api/health")
async def health():
    try:
        onnx_ready = bool(EMBEDDER and EMBEDDER.is_ready())
    except Exception:
        onnx_ready = False
    return {
        "ok": True,
        "app": APP_NAME,
        "version": APP_VERSION,
        "authenticated": auth_ok(),
        "local_mode": is_local_mode(),
        "onnx": onnx_ready,
        "onnx_available": bool(ONNX_AVAILABLE),
        "llm_configured": bool(is_any_provider_configured and is_any_provider_configured()),
    }


@app.get("/api/info")
async def info():
    """Информация о сервере: адреса для ПК и телефона (QR)."""
    ip = _lan_ip()
    return {
        "ok": True,
        "app": APP_NAME,
        "version": APP_VERSION,
        "port": SERVER_PORT,
        "local_mode": is_local_mode(),
        "url_local": f"http://127.0.0.1:{SERVER_PORT}",
        "url_lan": f"http://{ip}:{SERVER_PORT}",
        "lan_ip": ip,
        "vault_dir": str(VAULT_DIR),
        "index_path": str(INDEX_PATH),
        "auth_required": AUTH_REQUIRED,
        "config_path": str(AUTH_CONFIG_PATH) if AUTH_CONFIG_PATH else "",
    }


@app.get("/api/auth/status")
async def auth_status():
    token = _token()
    return {
        "authenticated": auth_ok(),
        "local_mode": is_local_mode(),
        "token": _mask(token) if token else "",
        "has_token": bool(token),
    }


@app.post("/api/auth/login")
async def auth_login(request: Request):
    if validate_vault_token is None or save_vault_token is None:
        return JSONResponse({"ok": False, "error": "Модуль авторизации недоступен"}, status_code=500)
    try:
        body = await request.json()
    except Exception:
        body = {}
    token = str(body.get("token", "")).strip()
    site_url = str(body.get("site_url", "")).strip() or None
    if not token:
        return JSONResponse({"ok": False, "error": "Токен не указан"}, status_code=400)
    ok, payload = validate_vault_token(token, site_url)
    if ok:
        save_vault_token(token, site_url)
        return {"ok": True, "token": _mask(token), "details": payload}
    return JSONResponse({"ok": False, "error": str(payload)}, status_code=401)


@app.post("/api/auth/logout")
async def auth_logout():
    if clear_vault_token is not None:
        try:
            clear_vault_token()
        except Exception as exc:  # pragma: no cover
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)
    return {"ok": True}


@app.get("/api/files")
async def list_files(dir: str = Query("", alias="dir")):
    if not auth_ok():
        return _unauthorized()
    sub = (dir or "").replace("\\", "/").strip("/")
    if sub and _safe_path(sub) is None:
        return JSONResponse({"ok": False, "error": "Недопустимый путь"}, status_code=403)
    items = _scan_vault_dir(sub)
    if sort_files_by_folder:
        items = sort_files_by_folder(items)
    parent = ""
    if sub:
        parent = sub.rsplit("/", 1)[0] if "/" in sub else ""
    return {"ok": True, "dir": sub, "parent": parent, "items": items}


@app.post("/api/files/upload")
async def upload_file(file: UploadFile = File(...), dir: str = Query("", alias="dir")):
    if not auth_ok():
        return _unauthorized()
    sub = (dir or "").replace("\\", "/").strip("/")
    base = _safe_path(sub) if sub else VAULT_DIR.resolve()
    if base is None or not base.is_dir():
        return JSONResponse({"ok": False, "error": "Недопустимая папка"}, status_code=403)
    name = Path(file.filename or "file").name
    dest = base / name
    try:
        with open(dest, "wb") as out:
            shutil.copyfileobj(file.file, out)
    finally:
        file.file.close()
    return {"ok": True, "name": name, "size": dest.stat().st_size}


@app.get("/api/files/{rel_path:path}")
async def read_file(rel_path: str, download: int = 0):
    """Текст → JSON {content}, бинарник или ?download=1 → файл (Blob/скачивание)."""
    if not auth_ok():
        return _unauthorized()
    p = _safe_path(rel_path)
    if p is None:
        return JSONResponse({"ok": False, "error": "Недопустимый путь"}, status_code=403)
    if not p.exists():
        return JSONResponse({"ok": False, "error": "Файл не найден"}, status_code=404)
    if p.is_dir():
        return {"ok": True, "path": _rel(p), "is_dir": True, "items": _scan_vault_dir(_rel(p))}

    size = p.stat().st_size
    media_type = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    is_text = _is_text_file(p)

    if download or not is_text or size > MAX_TEXT_BYTES:
        headers = {"Cache-Control": "no-store"}
        if download or not is_text:
            # Отдаём вложением, чтобы страница не «уходила» на сырые байты/JSON.
            headers["Content-Disposition"] = _attachment_header(p.name)
        return FileResponse(
            p,
            media_type="application/octet-stream" if download else media_type,
            headers=headers,
        )

    content = p.open("rb").read(MAX_TEXT_BYTES).decode("utf-8", errors="replace")
    truncated = size > MAX_TEXT_BYTES
    return {
        "ok": True,
        "path": _rel(p),
        "name": p.name,
        "size": size,
        "is_text": True,
        "truncated": truncated,
        "content": content,
    }


@app.delete("/api/files/{rel_path:path}")
async def delete_file(rel_path: str):
    if not auth_ok():
        return _unauthorized()
    p = _safe_path(rel_path)
    if p is None or p == VAULT_DIR.resolve():
        return JSONResponse({"ok": False, "error": "Недопустимый путь"}, status_code=403)
    if not p.exists():
        return JSONResponse({"ok": False, "error": "Файл не найден"}, status_code=404)
    try:
        if p.is_dir():
            shutil.rmtree(str(p))
        else:
            p.unlink()
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)
    return {"ok": True}


@app.post("/api/search")
async def search_files(request: Request):
    if not auth_ok():
        return _unauthorized()
    try:
        body = await request.json()
    except Exception:
        body = {}
    query = str(body.get("query", "")).strip()
    if not query:
        return {"ok": True, "results": [], "query": ""}

    items = []
    for p in _iter_text_files():
        try:
            text = p.open("rb").read(256 * 1024).decode("utf-8", errors="replace")
            st = p.stat()
        except Exception:
            continue
        items.append({
            "name": p.name,
            "path": _rel(p),
            "is_dir": False,
            "size": st.st_size,
            "mtime": st.st_mtime,
            "ext": p.suffix.lower(),
            "is_text": True,
            "content": text,
        })
    if semantic_rank:
        results = semantic_rank(query, items, key="content", top_k=30)
    else:
        results = items[:30]
    for r in results:
        r.pop("content", None)
    return {"ok": True, "results": results, "query": query}


@app.get("/api/llm/providers")
async def llm_providers_list():
    if not auth_ok():
        return _unauthorized()
    if list_providers is None:
        return JSONResponse({"ok": False, "error": "Модуль LLM недоступен"}, status_code=500)
    providers, active = list_providers()
    return {
        "ok": True,
        "providers": providers,
        "active": active,
        "presets": preset_names() if preset_names else [],
    }


@app.post("/api/llm/providers")
async def llm_providers_add(request: Request):
    if not auth_ok():
        return _unauthorized()
    if add_provider is None:
        return JSONResponse({"ok": False, "error": "Модуль LLM недоступен"}, status_code=500)
    body = await request.json()
    key = str(body.get("key", "")).strip()
    name = str(body.get("name", key)).strip() or key
    base_url = str(body.get("base_url", "")).strip()
    model = str(body.get("model", "")).strip()
    api_key = str(body.get("api_key", "")).strip()
    active = bool(body.get("active", False))
    preset = get_preset(key) if get_preset else None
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
    if not auth_ok():
        return _unauthorized()
    if remove_provider:
        remove_provider(key)
    return {"ok": True}


@app.post("/api/llm/providers/{key}/active")
async def llm_providers_set_active(key: str):
    if not auth_ok():
        return _unauthorized()
    if set_active:
        set_active(key)
    return {"ok": True}


@app.post("/api/llm/chat")
async def llm_chat(request: Request):
    if not auth_ok():
        return _unauthorized()
    llm = get_active_llm() if get_active_llm else None
    if not llm:
        return JSONResponse({"ok": False, "error": "Нет настроенных провайдеров LLM"}, status_code=400)
    body = await request.json()
    messages = body.get("messages", [])
    if not isinstance(messages, list) or not messages:
        return JSONResponse({"ok": False, "error": "Пустой список сообщений"}, status_code=400)
    temperature = float(body.get("temperature", 0.7))
    result = await asyncio.to_thread(llm.chat, messages, temperature)
    return {"ok": True, "response": result, "provider": llm.key}


@app.post("/api/llm/summarize")
async def llm_summarize(request: Request):
    if not auth_ok():
        return _unauthorized()
    llm = get_active_llm() if get_active_llm else None
    if not llm:
        return JSONResponse({"ok": False, "error": "Нет настроенных провайдеров LLM"}, status_code=400)
    body = await request.json()
    text = str(body.get("text", ""))
    if not text:
        return JSONResponse({"ok": False, "error": "Текст пуст"}, status_code=400)
    result = await asyncio.to_thread(llm.summarize, text)
    return {"ok": True, "summary": result, "provider": llm.key}


@app.post("/api/llm/ask-document")
async def llm_ask_document(request: Request):
    if not auth_ok():
        return _unauthorized()
    llm = get_active_llm() if get_active_llm else None
    if not llm:
        return JSONResponse({"ok": False, "error": "Нет настроенных провайдеров LLM"}, status_code=400)
    body = await request.json()
    question = str(body.get("question", "")).strip()
    rel_path = str(body.get("path", "")).strip()
    if not question or not rel_path:
        return JSONResponse({"ok": False, "error": "Нужен вопрос и путь к файлу"}, status_code=400)
    content = _read_file_safe(rel_path, limit=256 * 1024)
    if content is None:
        return JSONResponse({"ok": False, "error": "Файл не найден"}, status_code=404)
    result = await asyncio.to_thread(llm.answer_about_document, question, content)
    return {"ok": True, "answer": result, "provider": llm.key}


@app.get("/api/onnx/status")
async def onnx_status():
    if not auth_ok():
        return _unauthorized()
    try:
        ready = bool(EMBEDDER and EMBEDDER.is_ready())
        error = getattr(EMBEDDER, "_init_error", None) if EMBEDDER else None
    except Exception:
        ready, error = False, None
    return {
        "ok": True,
        "available": bool(ONNX_AVAILABLE),
        "ready": ready,
        "model": "rubert-tiny2",
        "embedding_dim": 312,
        "error": error or "",
    }


@app.post("/api/onnx/embed")
async def onnx_embed(request: Request):
    if not auth_ok():
        return _unauthorized()
    body = await request.json()
    text = str(body.get("text", ""))
    if not text:
        return JSONResponse({"ok": False, "error": "Текст пуст"}, status_code=400)
    vec = await asyncio.to_thread(embed_text, text) if embed_text else None
    if vec is None:
        return JSONResponse({"ok": False, "error": "ONNX движок не готов"}, status_code=503)
    return {"ok": True, "embedding": vec, "dim": len(vec)}


# ---------- Статика фронтенда ----------

if (WWW_DIR / "index.html").is_file():
    # Монтируется последним, чтобы не перехватывать /api/*.
    app.mount("/", StaticFiles(directory=str(WWW_DIR), html=True), name="frontend")
elif APP_DIR.is_dir():  # fallback для старых сборок без www/
    app.mount("/static", StaticFiles(directory=str(APP_DIR)), name="static")


if __name__ == "__main__":  # pragma: no cover
    try:
        import uvicorn
    except ImportError:
        uvicorn = None  # type: ignore

    if uvicorn is not None:
        uvicorn.run(
            app,
            host=SERVER_HOST,
            port=SERVER_PORT,
            log_config=None,
            access_log=False,
        )
    else:
        print("Uvicorn not available")
