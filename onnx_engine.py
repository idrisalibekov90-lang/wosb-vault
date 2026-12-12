#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WOSB Vault — оффлайн ONNX-движок (rubert-tiny2) + семантический поиск.

Автозагрузка оптимизированной ONNX-модели rubert-tiny2 в models/ при первом запуске.
Модель скачивается с Hugging Face (уже оптимизирована автором) и используется
для оффлайн эмбеддингов без интернета после первого скачивания.

Если onnxruntime/tokenizers не установлены — работа с фолбэком на простой
текстовый поиск без векторов.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import threading
from pathlib import Path
from typing import Optional

try:
    import numpy as np  # type: ignore
except ImportError:  # pragma: no cover
    np = None  # type: ignore

ONNX_AVAILABLE = False
try:
    import onnxruntime as ort  # type: ignore
    ONNX_AVAILABLE = True
except ImportError:  # pragma: no cover
    ort = None  # type: ignore

TOKENIZERS_AVAILABLE = False
try:
    from tokenizers import Tokenizer  # type: ignore
    TOKENIZERS_AVAILABLE = True
except ImportError:  # pragma: no cover
    Tokenizer = None  # type: ignore


def _bundle_dir() -> Path:
    """Папка ресурсов: sys._MEIPASS в onefile-сборке PyInstaller, иначе папка скрипта."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


def _data_dir() -> Path:
    """Папка рядом с .exe (или скриптом) — сюда можно писать модели."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


MODEL_NAME = "rubert-tiny2"

# models/, вшитая в сборку (--add-data "models;models") — доступна через sys._MEIPASS.
BUNDLED_MODELS_DIR = _bundle_dir() / "models"
# models/, доступная для записи (рядом с .exe или в ~/.config/wosb-vault/models).
MODELS_DIR = BUNDLED_MODELS_DIR if BUNDLED_MODELS_DIR.is_dir() else _data_dir() / "models"


def _refresh_paths() -> None:
    global MODEL_FILE, TOKENIZER_FILE, CONFIG_FILE
    MODEL_FILE = _find_model_file(f"{MODEL_NAME}.onnx")
    TOKENIZER_FILE = _find_model_file(f"{MODEL_NAME}-tokenizer.json")
    CONFIG_FILE = _find_model_file(f"{MODEL_NAME}-config.json", prefer_existing=True)


def _find_model_file(name: str, prefer_existing: bool = True) -> Path:
    """Искать модель в вшитой папке (_MEIPASS), затем в папке для записи."""
    candidates = [BUNDLED_MODELS_DIR / name, MODELS_DIR / name]
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return candidates[-1]


# Финальная оптимизированная ONNX-модель (используется для инференса).
MODEL_FILE = _find_model_file(f"{MODEL_NAME}.onnx")
TOKENIZER_FILE = _find_model_file(f"{MODEL_NAME}-tokenizer.json")
CONFIG_FILE = _find_model_file(f"{MODEL_NAME}-config.json")

# rubert-tiny2: 312с эмбеддингов, 12 слоёв.
EMBEDDING_DIM = 312
MAX_SEQ_LEN = 128

# Источник ONNX-модели (rubert-tiny2, уже оптимизирована автором).
HF_BASE = "https://huggingface.co/Vuy/rubert-tiny2-onnx"
MODEL_URL = f"{HF_BASE}/resolve/main/model_optimized.onnx"
TOKENIZER_URL = f"{HF_BASE}/resolve/main/tokenizer.json"


class OfflineEmbedder:
    """Оффлайн эмбеддинги через ONNX (rubert-tiny2)."""

    def __init__(self) -> None:
        self.session: Optional[object] = None
        self.tokenizer: Optional[object] = None
        self._lock = threading.Lock()
        self._initialized = False
        self._init_error: Optional[str] = None

    def _ensure_models_dir(self) -> None:
        global MODELS_DIR
        try:
            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            probe = MODELS_DIR / ".wtest"
            probe.write_text("1", encoding="utf-8")
            probe.unlink()
        except Exception:
            # Папка .exe только для чтения (Program Files) — пишем в профиль.
            MODELS_DIR = Path.home() / ".config" / "wosb-vault" / "models"
            try:
                MODELS_DIR.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
        _refresh_paths()

    def _download_file(self, url: str, dest: Path) -> bool:
        """Скачать файл с прогрессом (без зависимостей кроме urllib)."""
        try:
            import urllib.request

            dest.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(url, timeout=60) as resp:
                total = int(resp.headers.get("Content-Length", 0) or 0)
                done = 0
                with open(dest, "wb") as out:
                    while True:
                        chunk = resp.read(8192)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if total:
                            pct = done * 100 // total
                            if pct % 10 == 0:
                                print("  Загрузка " + dest.name + ": " + str(pct) + "%")
            return True
        except Exception as e:
            print("  Ошибка загрузки " + dest.name + ": " + str(e))
            return False

    def _ensure_model(self) -> bool:
        """Скачать оптимизированную ONNX-модель и токенизатор."""
        self._ensure_models_dir()
        ok = True

        if MODEL_FILE.is_file() and TOKENIZER_FILE.is_file():
            return True

        if not MODEL_FILE.is_file():
            print("[ONNX] Скачивание модели rubert-tiny2…")
            ok = ok and self._download_file(MODEL_URL, MODELS_DIR / MODEL_FILE.name)

        if not TOKENIZER_FILE.is_file():
            print("[ONNX] Скачивание токенизатора…")
            ok = ok and self._download_file(TOKENIZER_URL, MODELS_DIR / TOKENIZER_FILE.name)

        # Конфиг модели.
        if not CONFIG_FILE.is_file():
            cfg_dest = MODELS_DIR / CONFIG_FILE.name
            try:
                import urllib.request
                urllib.request.urlretrieve(f"{HF_BASE}/resolve/main/config.json", cfg_dest)
            except Exception:
                try:
                    cfg_dest.write_text("{}", encoding="utf-8")
                except Exception:
                    pass

        _refresh_paths()
        return ok

    def initialize(self) -> bool:
        """Инициализировать ONNX-сессию и токенизатор."""
        with self._lock:
            if self._initialized:
                return self.session is not None
            if self._init_error:
                return False
            if not ONNX_AVAILABLE or not TOKENIZERS_AVAILABLE or np is None:
                self._init_error = (
                    "onnxruntime / tokenizers / numpy не установлены"
                )
                return False
            try:
                self._ensure_model()
                if not MODEL_FILE.is_file() or not TOKENIZER_FILE.is_file():
                    self._init_error = (
                        "Модель ONNX не найдена и не скачана"
                    )
                    return False
                size_mb = round(MODEL_FILE.stat().st_size / 1024 / 1024, 1)
                print("[ONNX] Размер модели: " + str(size_mb) + " МБ")
                self.session = ort.InferenceSession(
                    str(MODEL_FILE),
                    providers=["CPUExecutionProvider"],
                )
                self.tokenizer = Tokenizer.from_file(str(TOKENIZER_FILE))
                self.tokenizer.enable_truncation(max_length=MAX_SEQ_LEN)
                self._initialized = True
                print("[ONNX] Движок инициализирован (оффлайн эмбеддинги готовы).")
                return True
            except Exception as e:
                self._init_error = str(e)
                return False

    def is_ready(self) -> bool:
        return self.session is not None and self.tokenizer is not None

    def _mean_pooling(self, last_hidden_state, attention_mask):
        if np is None:
            return last_hidden_state
        input_mask_expanded = np.broadcast_to(
            np.expand_dims(attention_mask, -1), last_hidden_state.shape
        )
        sum_embeddings = np.sum(last_hidden_state * input_mask_expanded, 1)
        sum_mask = np.clip(input_mask_expanded.sum(1), a_min=1e-9, a_max=None)
        return sum_embeddings / sum_mask

    def embed(self, text: str) -> Optional[list]:
        """Вернуть эмбеддинг текста (список float) или None."""
        if not self.is_ready():
            if not self.initialize():
                return None
        try:
            assert self.tokenizer is not None and self.session is not None
            encoded = self.tokenizer.encode(
                text, add_special_tokens=True
            )
            input_ids = np.array([encoded.ids], dtype=np.int64)
            attention_mask = np.array([encoded.attention_mask], dtype=np.int64)
            outputs = self.session.run(
                None,
                {
                    "input_ids": input_ids,
                    "attention_mask": attention_mask,
                    "token_type_ids": np.zeros_like(input_ids),
                },
            )
            last_hidden = outputs[0]
            pooled = self._mean_pooling(last_hidden, attention_mask)
            # L2-нормализация.
            norm = np.linalg.norm(pooled, axis=1, keepdims=True)
            norm = np.clip(norm, a_min=1e-9, a_max=None)
            pooled = pooled / norm
            return [float(x) for x in pooled[0]]
        except Exception as e:
            print("[ONNX] Ошибка эмбеддинга: " + str(e))
            return None

    def similarity(self, a: list, b: list) -> float:
        """Косинусное сходство двух векторов."""
        if np is None:
            return 0.0
        va = np.array(a, dtype=np.float64)
        vb = np.array(b, dtype=np.float64)
        dot = float(np.dot(va, vb))
        na = float(np.linalg.norm(va))
        nb = float(np.linalg.norm(vb))
        if na == 0 or nb == 0:
            return 0.0
        return float(dot / (na * nb))


# Глобальный экземпляр эмбеддера.
EMBEDDER = OfflineEmbedder()


def embed_text(text: str) -> Optional[list]:
    return EMBEDDER.embed(text)


def cosine_sim(a: list, b: list) -> float:
    return EMBEDDER.similarity(a, b)


def semantic_rank(query: str, items: list[dict], key: str = "content", top_k: int = 10):
    """Серанжировать items по семантической близости к запросу.

    items — список dict с полем key (текст). Добавляет поле 'score'.
    Если ONNX недоступен — фолбэкт на простой текстовый overlap.
    """
    q_vec = embed_text(query)
    for item in items:
        text = str(item.get(key, ""))
        if q_vec is not None:
            v = embed_text(text)
            item["score"] = cosine_sim(q_vec, v) if v else 0.0
        else:
            # Фолбэкт: совпадение слов.
            q_words = set(re.findall(r"\w+", query.lower()))
            t_words = set(re.findall(r"\w+", text.lower()))
            item["score"] = len(q_words & t_words) / max(1, len(q_words))
    items.sort(key=lambda x: x.get("score", 0), reverse=True)
    return items[:top_k]


def sort_files_by_folder(files: list[dict]) -> list[dict]:
    """Умная сортировка файлов по папкам (простая эвристика без ONNX)."""

    def sort_key(item):
        path = str(item.get("path", ""))
        name = str(item.get("name", ""))
        depth = path.count(os.sep)
        is_dir = item.get("is_dir", False)
        return (not is_dir, depth, name.lower())

    return sorted(files, key=sort_key)


if __name__ == "__main__":  # pragma: no cover
    print("ONNX доступен:", ONNX_AVAILABLE)
    print("Токенизаторы:", TOKENIZERS_AVAILABLE)
    print("NumPy:", np is not None)
