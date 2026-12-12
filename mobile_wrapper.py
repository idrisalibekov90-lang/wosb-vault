#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WOSB Vault — мобильная обёртка (WebView) для Android / iOS.

Запускает FastAPI-сервер (app.py) в фоновом потоке и открывает WebView на
http://127.0.0.1:8788. Может быть упакован в:
  * Android .apk  — через Buildozer / Python-for-Android
  * iOS .ipa      — через Kivy-ios / Python-for-iOS (неподписанный, для Sideloadly/AltStore)

Если пакет webview не установлен — открывает URL в системном браузере.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

APP_PORT = 8788
APP_URL = f"http://127.0.0.1:{APP_PORT}/"

_SERVER_PROC = None


def _start_server() -> None:
    """Запускает uvicorn с app:app в отдельном процессе."""
    global _SERVER_PROC
    app_path = str(Path(__file__).resolve().parent / "app.py")
    cmd = [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(APP_PORT)]
    _SERVER_PROC = subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parent))
    # Ждём пока сервер поднимется
    import urllib.request
    for _ in range(50):
        try:
            urllib.request.urlopen(APP_URL, timeout=1)
            return
        except Exception:
            time.sleep(0.2)
    print("ВНИМАНИЕ: сервер не поднялся за 10 секунд")


def _open_webview() -> None:
    """Открыть WebView, если доступен пакет webview; иначе — системный браузер."""
    try:
        import webview  # type: ignore
        webview.create_window("WOSB Vault", APP_URL, width=900, height=700, resizable=True)
        webview.start()
        return
    except ImportError:
        pass
    # Fallback: системный браузер
    webbrowser.open(APP_URL)
    print("WOSB Vault открыт в браузере:", APP_URL)
    # Держим процесс живым (сервер в фоне)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


def main() -> None:
    # Сервер в фоновом потоке
    t = threading.Thread(target=_start_server, daemon=True)
    t.start()
    _open_webview()


if __name__ == "__main__":
    main()
