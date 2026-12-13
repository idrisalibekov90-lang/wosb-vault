import os, sys, threading, time, socket

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE_DIR)

import uvicorn, webview
import app as backend

# app.py сам монтирует www/ на "/" (с учётом sys._MEIPASS).
# Здесь только проверяем, что фронтенд найден.
www_dir = os.path.join(BASE_DIR, "www")
if not os.path.isfile(os.path.join(www_dir, "index.html")):
    print("ВНИМАНИЕ: www/index.html не найден рядом с приложением:", www_dir)


def wait_port(port, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def start_server():
    uvicorn.run(backend.app, host="127.0.0.1", port=8788, log_config=None, access_log=False)


if __name__ == "__main__":
    threading.Thread(target=start_server, daemon=True).start()
    wait_port(8788)
    webview.create_window("WOSB Хранилище", "http://127.0.0.1:8788",
                          width=1150, height=780, background_color="#0f1117")
    webview.start()
