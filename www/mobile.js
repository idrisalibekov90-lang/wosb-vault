/*
 * WOSB Vault — мобильный/локальный слой клиента.
 *
 * Работает без локального ПК и без P2P:
 *   • единый облачный шлюз https://ai.wosb-chat.us.ci (авторизация и чат);
 *   • файлы хранятся локально на устройстве:
 *       - Android/iOS — @capacitor/filesystem + @capacitor/preferences;
 *       - ПК/веб — локальный сервер приложения (диск ПК) либо хранилище браузера;
 *   • быстрый локальный поиск по именам и тексту документов;
 *   • прямой чат с документами (RAG) через облако WOSB AI или BYOK-провайдера.
 *
 * В браузере/Electron модуль работает в облегчённом режиме (localStorage).
 */
(function () {
  "use strict";

  const Cap = window.Capacitor;
  const IS_NATIVE = !!(Cap && typeof Cap.isNativePlatform === "function" && Cap.isNativePlatform());
  const P = (Cap && Cap.Plugins) || {};
  const WOSB_SITE = "https://ai.wosb-chat.us.ci";
  const WOSB_MODEL = "groq_gpt_20";
  const WOSB_API_PREFIX = "wosb-api//";

  const KEYS = {
    gateway: "wosb_gateway_url",
    apiBase: "wosb_gateway_url", // обратная совместимость со старыми сборками
    token: "wosb_token",
    site: "wosb_gateway_url",
    cache: "wosb_offline_cache",
    files: "wosb_local_files",
    providers: "wosb_local_providers",
    chat: "wosb_chat_history",
    account: "wosb_account",
  };

  const MAX_LOCAL_TEXT = 512 * 1024; // текст в индексе для поиска/предпросмотра
  const MAX_PREVIEW = 4 * 1024 * 1024;

  const TEXT_EXTS = ["txt","md","markdown","rst","log","csv","tsv","json","jsonl","py","js","mjs","cjs",
    "ts","tsx","jsx","html","htm","css","scss","xml","yml","yaml","toml","ini","cfg","conf","env",
    "bat","cmd","ps1","sh","sql","c","h","cpp","hpp","cs","java","kt","go","rs","rb","php"];

  function extOf(name) {
    const i = String(name || "").lastIndexOf(".");
    return i < 0 ? "" : String(name).slice(i + 1).toLowerCase();
  }

  function looksLikeText(name) {
    return TEXT_EXTS.indexOf(extOf(name)) >= 0;
  }

  // ==================== preferences ====================

  async function prefGet(key) {
    try {
      if (P.Preferences) {
        const r = await P.Preferences.get({ key: key });
        return r && r.value != null ? r.value : null;
      }
    } catch (e) { /* fall through */ }
    return localStorage.getItem(key);
  }

  async function prefSet(key, value) {
    const str = String(value == null ? "" : value);
    try { localStorage.setItem(key, str); } catch (e) {}
    try {
      if (P.Preferences) await P.Preferences.set({ key: key, value: str });
    } catch (e) {}
  }

  async function prefRemove(key) {
    try { localStorage.removeItem(key); } catch (e) {}
    try {
      if (P.Preferences) await P.Preferences.remove({ key: key });
    } catch (e) {}
  }

  /**
   * Перенести настройки из Preferences в localStorage.
   * Вызывается на старте до computeGateway(), чтобы интерфейс сразу видел
   * сохранённый шлюз, токен и локальный индекс файлов.
   */
  async function hydrate() {
    if (P.Preferences) {
      const keys = [KEYS.gateway, KEYS.token, KEYS.cache, KEYS.files, KEYS.providers, KEYS.chat, KEYS.account];
      for (const key of keys) {
        try {
          const r = await P.Preferences.get({ key: key });
          if (r && r.value != null && localStorage.getItem(key) !== r.value) {
            localStorage.setItem(key, r.value);
          }
        } catch (e) {}
      }
    }
    // Миграция старого оффлайн-кэша (wosb_offline_cache) в локальный индекс файлов.
    try {
      if (!localStorage.getItem(KEYS.files) && localStorage.getItem(KEYS.cache)) {
        const old = JSON.parse(localStorage.getItem(KEYS.cache) || "{}");
        const migrated = {};
        Object.keys(old || {}).forEach((k) => {
          const e = old[k] || {};
          if (!k) return;
          migrated[k] = {
            path: k,
            name: e.name || k.split("/").pop(),
            size: e.size || (e.content ? e.content.length : 0),
            mtime: e.ts ? e.ts / 1000 : Date.now() / 1000,
            is_text: true,
            truncated: !!e.truncated,
            text: String(e.content || "").slice(0, MAX_LOCAL_TEXT),
          };
        });
        writeJson(KEYS.files, migrated);
      }
    } catch (e) {}
  }

  // ==================== шлюз ====================

  function isLocalAddress(url) {
    const u = String(url || "").trim();
    if (!u) return false;
    if (/:8788\/?$/i.test(u)) return true;
    try {
      const host = new URL(u).hostname.toLowerCase();
      if (host === "localhost" || host === "127.0.0.1" || host === "0.0.0.0" || host === "::1") return true;
      if (/^192\.168\./.test(host) || /^10\./.test(host)) return true;
      if (/^172\.(1[6-9]|2\d|3[01])\./.test(host)) return true;
    } catch (e) {
      return false;
    }
    return false;
  }

  function normalizeGateway(raw) {
    let u = String(raw || "").trim().replace(/\/+$/, "");
    if (!u) return WOSB_SITE;
    if (!/^https?:\/\//i.test(u)) u = "https://" + u;
    // Локальные адреса ПК и P2P больше не используются.
    if (isLocalAddress(u)) return WOSB_SITE;
    return u.replace(/\/+$/, "");
  }

  function getGateway() {
    let saved = null;
    try { saved = localStorage.getItem(KEYS.gateway); } catch (e) {}
    return normalizeGateway(saved || WOSB_SITE);
  }

  async function setGateway(url) {
    const value = normalizeGateway(url);
    await prefSet(KEYS.gateway, value);
    return value;
  }

  /** Совместимость: раньше это был адрес сервера ПК, теперь — облачный шлюз. */
  function getApiBase() {
    return getGateway();
  }

  /**
   * Базовый адрес локального файлового хранилища.
   *  • Android/iOS — "" (файлы в памяти устройства через Filesystem);
   *  • ПК/Electron/браузер — тот же origin (локальный сервер приложения).
   */
  function getLocalBackendBase() {
    if (IS_NATIVE) return "";
    try {
      if (typeof location !== "undefined" && (location.protocol === "http:" || location.protocol === "https:")) {
        return location.origin.replace(/\/+$/, "");
      }
    } catch (e) {}
    return "";
  }

  // ==================== базовые утилиты ====================

  function readJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return fallback;
      const data = JSON.parse(raw);
      return data == null ? fallback : data;
    } catch (e) { return fallback; }
  }

  function writeJson(key, value) {
    const raw = JSON.stringify(value);
    try { localStorage.setItem(key, raw); } catch (e) {}
    try { if (P.Preferences) P.Preferences.set({ key: key, value: raw }); } catch (e) {}
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onloadend = () => {
        const res = String(reader.result || "");
        resolve(res.includes(",") ? res.split(",")[1] : res);
      };
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
  }

  function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function base64ToBytes(b64) {
    const binary = atob(String(b64 || "").replace(/^data:[^,]*,/, ""));
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return bytes;
  }

  function base64ToText(b64) {
    try {
      return new TextDecoder("utf-8", { fatal: false }).decode(base64ToBytes(b64));
    } catch (e) { return ""; }
  }

  function textToBase64(text) {
    try {
      return arrayBufferToBase64(new TextEncoder().encode(String(text)).buffer);
    } catch (e) { return ""; }
  }

  function nativePath(path) {
    return "vault/" + String(path || "").split("/").filter(Boolean).map(encodeURIComponent).join("/");
  }

  function encodePath(p) {
    return String(p || "").split("/").map(encodeURIComponent).join("/");
  }

  function safeName(name) {
    return String(name || "file").replace(/[\\/:*?"<>|]+/g, "_").replace(/^\.+/, "") || "file";
  }

  // ==================== токен WOSB ID ====================

  async function getToken() {
    return String(localStorage.getItem(KEYS.token) || "").trim();
  }

  async function setToken(token, account) {
    token = String(token || "").trim();
    if (token) await prefSet(KEYS.token, token);
    else await prefRemove(KEYS.token);
    if (account) writeJson(KEYS.account, account);
  }

  function tokenPayload(token) {
    token = String(token || "").trim();
    return token.indexOf(WOSB_API_PREFIX) === 0 ? token.slice(WOSB_API_PREFIX.length) : token;
  }

  function maskToken(token) {
    token = String(token || "");
    if (token.length <= 14) return token.slice(0, 4) + "…";
    return token.slice(0, 10) + "…" + token.slice(-4);
  }

  function authHeaders(token) {
    return { "Authorization": "Bearer " + String(token || "").trim() };
  }

  /** POST https://ai.wosb-chat.us.ci/api/auth/token — только облачная проверка. */
  async function wosbIdLogin(token) {
    token = String(token || "").trim();
    if (!token) return { ok: false, error: "Введите токен WOSB ID" };
    if (token.length < 12 || /\s/.test(token)) {
      return { ok: false, error: "Токен слишком короткий или содержит пробелы" };
    }
    const site = getGateway();
    try {
      const r = await fetch(site + "/api/auth/token", {
        method: "POST",
        headers: Object.assign({ "Content-Type": "application/json" }, authHeaders(token)),
        body: JSON.stringify({ token: token, api_key: tokenPayload(token) }),
      });
      let data = {};
      try { data = await r.json(); } catch (e) {}
      if (r.ok && data && data.ok) {
        await setToken(token, {
          username: data.username || data.name || "",
          tier: data.tier != null ? data.tier : "",
          site: site,
          checked_at: Date.now(),
        });
        return { ok: true, account: data };
      }
      // Токен wosb-api// валиден структурно: шлюз мог не уметь его проверять.
      if (token.indexOf(WOSB_API_PREFIX) === 0 && [404, 405, 501].indexOf(r.status) >= 0) {
        await setToken(token, { username: "WOSB API", site: site, offline: true, checked_at: Date.now() });
        return { ok: true, account: { username: "WOSB API", offline: true } };
      }
      return { ok: false, error: (data && (data.error || data.detail)) || ("HTTP " + r.status) };
    } catch (e) {
      // Нет сети — токен формата wosb-api// принимаем офлайн.
      if (token.indexOf(WOSB_API_PREFIX) === 0) {
        await setToken(token, { username: "WOSB API", site: site, offline: true, checked_at: Date.now() });
        return { ok: true, account: { username: "WOSB API", offline: true, reason: e.message } };
      }
      return { ok: false, error: "Нет связи с WOSB ID: " + e.message };
    }
  }

  async function wosbIdLogout() {
    await prefRemove(KEYS.token);
    await prefRemove(KEYS.account);
  }

  function getAccount() {
    return readJson(KEYS.account, null);
  }

  // ==================== локальное хранилище файлов ====================

  function readIndex() {
    const data = readJson(KEYS.files, {});
    return data && typeof data === "object" ? data : {};
  }

  function writeIndex(index) {
    writeJson(KEYS.files, index);
  }

  function listCached() {
    return Object.keys(readIndex())
      .map((k) => readIndex()[k])
      .filter(Boolean)
      .sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
  }

  function cacheSize() {
    return listCached().reduce((sum, e) => sum + (e.size || 0), 0);
  }

  function getCached(path) {
    const e = readIndex()[path];
    return e ? Object.assign({}, e, { content: e.text || "" }) : null;
  }

  /** Совместимость: сохранить текст документа в локальный индекс. */
  function cacheFile(path, name, content, truncated) {
    if (!path || typeof content !== "string" || !content) return;
    const index = readIndex();
    const onDisk = !!getLocalBackendBase();
    const entry = {
      path: path,
      name: name || path.split("/").pop(),
      size: content.length,
      mtime: Date.now() / 1000,
      is_text: true,
      truncated: !!truncated || content.length > MAX_LOCAL_TEXT,
      // На ПК файл уже лежит на диске — не дублируем текст в localStorage.
      text: onDisk ? "" : content.slice(0, MAX_LOCAL_TEXT),
    };
    index[path] = entry;
    writeIndex(index);
    if (!onDisk && IS_NATIVE && P.Filesystem) {
      try {
        P.Filesystem.writeFile({
          path: nativePath(path),
          data: textToBase64(content),
          directory: "DATA",
          recursive: true,
        });
      } catch (e) {}
    }
  }

  function removeCached(path) {
    const index = readIndex();
    delete index[path];
    writeIndex(index);
    if (IS_NATIVE && P.Filesystem) {
      try { P.Filesystem.deleteFile({ path: nativePath(path), directory: "DATA" }); } catch (e) {}
    }
  }

  function clearCache() {
    const index = readIndex();
    writeIndex({});
    if (IS_NATIVE && P.Filesystem) {
      Object.keys(index).forEach((path) => {
        try { P.Filesystem.deleteFile({ path: nativePath(path), directory: "DATA" }); } catch (e) {}
      });
    }
  }

  function detectText(name, bytes) {
    if (looksLikeText(name)) return true;
    if (!bytes || !bytes.length) return true;
    const sample = bytes.subarray(0, 4096);
    for (let i = 0; i < sample.length; i++) {
      if (sample[i] === 0) return false;
    }
    return true;
  }

  async function writeNative(path, bytes) {
    if (!IS_NATIVE || !P.Filesystem) return false;
    try {
      await P.Filesystem.writeFile({
        path: nativePath(path),
        data: arrayBufferToBase64(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)),
        directory: "DATA",
        recursive: true,
      });
      return true;
    } catch (e) {
      console.warn("WOSB: не удалось записать файл на устройство", e);
      return false;
    }
  }

  async function readNative(path) {
    if (!IS_NATIVE || !P.Filesystem) return null;
    try {
      const r = await P.Filesystem.readFile({ path: nativePath(path), directory: "DATA" });
      if (r && r.data != null) {
        if (typeof r.data === "string") return base64ToBytes(r.data);
        return new Uint8Array(await r.data.arrayBuffer());
      }
    } catch (e) {}
    return null;
  }

  async function deleteNative(path) {
    if (!IS_NATIVE || !P.Filesystem) return;
    try { await P.Filesystem.deleteFile({ path: nativePath(path), directory: "DATA" }); } catch (e) {}
  }

  async function localSaveFile(file, dir) {
    const name = safeName(file.name || "file");
    const path = (dir ? String(dir).replace(/^\/+|\/+$/g, "") + "/" : "") + name;
    const buffer = await file.arrayBuffer();
    const bytes = new Uint8Array(buffer);
    const isText = detectText(name, bytes);
    let text = "";
    if (isText) {
      try { text = new TextDecoder("utf-8", { fatal: false }).decode(bytes); } catch (e) { text = ""; }
    }
    const stored = await writeNative(path, bytes);
    if (!stored && !isText && !getLocalBackendBase()) {
      throw new Error("бинарные файлы сохраняются только в приложении на устройстве");
    }
    const index = readIndex();
    index[path] = {
      path: path,
      name: name,
      size: bytes.length,
      mtime: Date.now() / 1000,
      is_text: isText,
      truncated: isText && text.length > MAX_LOCAL_TEXT,
      text: isText ? text.slice(0, MAX_LOCAL_TEXT) : "",
    };
    writeIndex(index);
    await prefSet(KEYS.files, JSON.stringify(index));
    return index[path];
  }

  async function localGetFile(path) {
    const entry = readIndex()[path];
    if (!entry) return null;
    if (entry.text) {
      return {
        ok: true,
        path: entry.path,
        name: entry.name,
        size: entry.size,
        is_text: true,
        truncated: !!entry.truncated || entry.text.length >= MAX_LOCAL_TEXT,
        content: entry.text,
      };
    }
    const bytes = await readNative(path);
    if (!bytes) return null;
    if (entry.is_text) {
      let text = "";
      try { text = new TextDecoder("utf-8", { fatal: false }).decode(bytes); } catch (e) {}
      return {
        ok: true,
        path: entry.path,
        name: entry.name,
        size: entry.size,
        is_text: true,
        truncated: bytes.length > MAX_LOCAL_TEXT,
        content: text.slice(0, MAX_LOCAL_TEXT),
      };
    }
    return { ok: true, path: entry.path, name: entry.name, size: entry.size, is_text: false, binary: true };
  }

  function localListItems(dir) {
    const prefix = dir ? String(dir).replace(/^\/+|\/+$/g, "") + "/" : "";
    const index = readIndex();
    const folders = {};
    const files = [];
    Object.keys(index).forEach((path) => {
      if (prefix && path.indexOf(prefix) !== 0) return;
      const rest = path.slice(prefix.length);
      if (!rest) return;
      if (rest.indexOf("/") >= 0) {
        const folder = rest.split("/")[0];
        folders[folder] = true;
        return;
      }
      const e = index[path];
      files.push({
        name: e.name,
        path: e.path,
        is_dir: false,
        size: e.size || 0,
        mtime: e.mtime || 0,
        is_text: !!e.is_text,
        ext: "." + extOf(e.name),
      });
    });
    const items = Object.keys(folders).sort().map((f) => ({
      name: f,
      path: prefix + f,
      is_dir: true,
      size: 0,
      mtime: 0,
      ext: "/",
    }));
    files.sort((a, b) => a.name.localeCompare(b.name, "ru"));
    return items.concat(files);
  }

  function localSearch(query) {
    const q = String(query || "").trim().toLowerCase();
    if (!q) return [];
    const tokens = q.split(/\s+/).filter(Boolean);
    const results = [];
    const index = readIndex();
    Object.keys(index).forEach((path) => {
      const e = index[path] || {};
      if (e.is_dir) return;
      const name = String(e.name || "").toLowerCase();
      const text = String(e.text || "").toLowerCase();
      let score = 0;
      if (name.indexOf(q) >= 0) score += 60;
      if (text.indexOf(q) >= 0) score += 40;
      tokens.forEach((t) => {
        if (name.indexOf(t) >= 0) score += 10;
        if (text.indexOf(t) >= 0) score += 4;
      });
      if (score > 0) {
        results.push({
          name: e.name,
          path: e.path,
          is_dir: false,
          size: e.size || 0,
          mtime: e.mtime || 0,
          ext: "." + extOf(e.name),
          score: Math.min(1, score / 100),
        });
      }
    });
    results.sort((a, b) => (b.score || 0) - (a.score || 0));
    return results.slice(0, 30);
  }

  // ==================== файловые операции (ПК или устройство) ====================

  async function httpJson(url, options) {
    const r = await fetch(url, options);
    let data = {};
    const ct = r.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      try { data = await r.json(); } catch (e) { data = {}; }
    }
    if (!r.ok && !data.error) data.error = "HTTP " + r.status;
    if (data.ok === undefined) data.ok = r.ok;
    return data;
  }

  async function listFiles(dir) {
    const base = getLocalBackendBase();
    if (base) {
      return httpJson(base + "/api/files?dir=" + encodeURIComponent(dir || ""));
    }
    return { ok: true, dir: dir || "", items: localListItems(dir || "") };
  }

  async function readFile(path) {
    const base = getLocalBackendBase();
    if (base) {
      const r = await fetch(base + "/api/files/" + encodePath(path), { cache: "no-store" });
      if (!r.ok) {
        let msg = "HTTP " + r.status;
        try { const d = await r.json(); msg = d.error || msg; } catch (e) {}
        throw new Error(msg);
      }
      const ct = r.headers.get("content-type") || "";
      if (!ct.includes("application/json")) {
        return { ok: true, path: path, name: String(path).split("/").pop(), binary: true, blob: await r.blob() };
      }
      const d = await r.json();
      if (d.ok && d.is_text !== false && typeof d.content === "string") {
        cacheFile(path, d.name || String(path).split("/").pop(), d.content, !!d.truncated);
      }
      return d;
    }
    const d = await localGetFile(path);
    if (!d) throw new Error("документ не найден в локальном хранилище");
    return d;
  }

  async function uploadFiles(fileList, dir) {
    const files = Array.prototype.slice.call(fileList || []);
    if (!files.length) return { ok: true, uploaded: 0 };
    const base = getLocalBackendBase();
    if (base) {
      let uploaded = 0;
      for (let i = 0; i < files.length; i++) {
        const fd = new FormData();
        fd.append("file", files[i]);
        const r = await fetch(base + "/api/files/upload?dir=" + encodeURIComponent(dir || ""), {
          method: "POST",
          body: fd,
        });
        if (!r.ok) {
          let msg = "HTTP " + r.status;
          try { const d = await r.json(); msg = d.error || msg; } catch (e) {}
          return { ok: false, error: files[i].name + ": " + msg, uploaded: uploaded };
        }
        uploaded++;
      }
      return { ok: true, uploaded: uploaded };
    }
    let uploaded = 0;
    for (let i = 0; i < files.length; i++) {
      try {
        await localSaveFile(files[i], dir || "");
        uploaded++;
      } catch (e) {
        return { ok: false, error: files[i].name + ": " + e.message, uploaded: uploaded };
      }
    }
    return { ok: true, uploaded: uploaded };
  }

  async function deleteFile(path) {
    const base = getLocalBackendBase();
    if (base) {
      const r = await fetch(base + "/api/files/" + encodePath(path), { method: "DELETE" });
      if (!r.ok) throw new Error("HTTP " + r.status);
      removeCached(path);
      return { ok: true };
    }
    removeCached(path);
    return { ok: true };
  }

  async function downloadBlob(path) {
    const base = getLocalBackendBase();
    if (base) {
      const r = await fetch(base + "/api/files/" + encodePath(path) + "?download=1");
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.blob();
    }
    const entry = readIndex()[path];
    if (!entry) throw new Error("файл не найден");
    const bytes = entry.text ? new TextEncoder().encode(entry.text) : await readNative(path);
    if (!bytes) throw new Error("файл не найден");
    return new Blob([bytes], { type: "application/octet-stream" });
  }

  async function searchFiles(query) {
    const base = getLocalBackendBase();
    if (base) {
      const d = await httpJson(base + "/api/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: query }),
      });
      if (d.ok) return d;
    }
    return { ok: true, results: localSearch(query), query: query };
  }

  async function fileText(path) {
    try {
      const d = await readFile(path);
      if (d && d.is_text !== false && typeof d.content === "string") return d.content;
      return "";
    } catch (e) {
      return "";
    }
  }

  // ==================== сохранение и шаринг файлов ====================

  /**
   * Сохранить Blob в Cache и открыть системное меню «Поделиться».
   * Возвращает true, если нативный путь сработал.
   */
  async function saveBlob(blob, filename) {
    if (!IS_NATIVE || !P.Filesystem) return false;
    const name = safeName(filename);
    const path = "wosb-share/" + Date.now() + "-" + name;
    try {
      const data = await blobToBase64(blob);
      const written = await P.Filesystem.writeFile({
        path: path,
        data: data,
        directory: "CACHE",
        recursive: true,
      });
      if (P.Share) {
        try {
          await P.Share.share({
            title: name,
            text: "Файл из WOSB Vault",
            url: written.uri,
            dialogTitle: "Отправить «" + name + "»",
          });
          return true;
        } catch (e) {
          return true;
        }
      }
      return true;
    } catch (e) {
      console.warn("WOSB: не удалось сохранить файл нативно", e);
      return false;
    }
  }

  async function readNativeFile(path) {
    if (!P.Filesystem) return null;
    try {
      const r = await P.Filesystem.readFile({ path: path });
      return "data:application/octet-stream;base64," + r.data;
    } catch (e) { return null; }
  }

  // ==================== BYOK-провайдеры (локальная копия) ====================

  function localProviders() {
    const list = readJson(KEYS.providers, []);
    return Array.isArray(list) ? list : [];
  }

  function saveLocalProvider(p) {
    const list = localProviders();
    const key = String(p.key || p.name || "").toLowerCase();
    const idx = list.findIndex((x) => String(x.key).toLowerCase() === key);
    const entry = Object.assign({}, p, { key: key });
    if (p.active) list.forEach((x) => { x.active = false; });
    if (idx >= 0) list[idx] = Object.assign(list[idx], entry);
    else list.push(entry);
    writeJson(KEYS.providers, list);
    return entry;
  }

  function removeLocalProvider(key) {
    writeJson(KEYS.providers, localProviders().filter((p) => p.key !== key));
  }

  function setLocalActive(key) {
    const list = localProviders();
    list.forEach((p) => { p.active = p.key === key; });
    writeJson(KEYS.providers, list);
  }

  function activeLocalProvider() {
    const list = localProviders();
    return list.find((p) => p.active) || list[0] || null;
  }

  // ==================== чат через облако WOSB AI / BYOK ====================

  async function callOpenAI(baseUrl, apiKey, model, messages, temperature) {
    const base = String(baseUrl || "").replace(/\/+$/, "");
    if (!base) throw new Error("облачный шлюз не настроен");
    const url = base + "/chat/completions";
    const headers = { "Content-Type": "application/json" };
    if (apiKey) headers["Authorization"] = "Bearer " + apiKey;
    const r = await fetch(url, {
      method: "POST",
      headers: headers,
      body: JSON.stringify({
        model: model,
        messages: messages,
        temperature: temperature == null ? 0.7 : temperature,
        stream: false,
      }),
    });
    let data = {};
    try { data = await r.json(); } catch (e) {}
    if (!r.ok) {
      const msg = (data && data.error && (data.error.message || data.error)) || ("HTTP " + r.status);
      const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
      err.status = r.status;
      throw err;
    }
    const choice = (data.choices || [])[0] || {};
    const content = (choice.message && choice.message.content) || choice.text || "";
    return String(content || "").trim();
  }

  function chatHistory() {
    const list = readJson(KEYS.chat, []);
    return Array.isArray(list) ? list.slice(-12) : [];
  }

  function pushChat(role, content) {
    if (!content) return;
    const list = chatHistory();
    list.push({ role: role, content: String(content).slice(0, 8000) });
    writeJson(KEYS.chat, list.slice(-12));
  }

  function clearChat() {
    writeJson(KEYS.chat, []);
  }

  async function askAssistant(text, docPath) {
    const messages = [];
    let docNote = "";

    if (docPath) {
      const content = await fileText(docPath);
      if (!content) {
        return {
          ok: false,
          text: "Документ «" + docPath + "» не найден в локальном хранилище устройства. " +
            "Загрузите его в приложение — файлы хранятся локально и в облако не отправляются.",
          source: "local",
        };
      }
      docNote = String(docPath).split("/").pop();
      messages.push({
        role: "system",
        content: "Ты ассистент для ответа на вопросы по документу. Отвечай только на основе контекста. Если ответа нет — скажи, что информации недостаточно.",
      });
      messages.push({
        role: "user",
        content: "Контекст документа «" + docNote + "»:\n" + content.slice(0, 12000) +
          "\n\nВопрос: " + text,
      });
    } else {
      chatHistory().forEach((m) => messages.push({ role: m.role, content: m.content }));
      messages.push({ role: "user", content: text });
    }

    // 1) Активный BYOK-провайдер — прямой запрос с устройства.
    const provider = activeLocalProvider();
    let lastError = "";
    if (provider && provider.base_url && provider.api_key) {
      try {
        const reply = await callOpenAI(provider.base_url, provider.api_key, provider.model, messages, 0.7);
        pushChat("user", text);
        pushChat("assistant", reply);
        return {
          ok: true,
          text: reply,
          source: "byok",
          note: "Режим: BYOK · " + (provider.name || provider.key),
        };
      } catch (e) {
        lastError = e.message;
      }
    }

    // 2) Облачный шлюз WOSB AI по токену WOSB ID.
    const token = await getToken();
    if (token) {
      const payload = tokenPayload(token);
      const base = getGateway() + "/api/v1";
      let wosbError = "";
      try {
        const reply = await callOpenAI(base, token, WOSB_MODEL, messages, 0.7);
        pushChat("user", text);
        pushChat("assistant", reply);
        return { ok: true, text: reply, source: "wosb", note: "Режим: облако WOSB AI" };
      } catch (e) {
        wosbError = e.message;
        // Для старых токенов без префикса пробуем «сырой» ключ.
        if (e.status === 401 && payload && payload !== token) {
          try {
            const reply = await callOpenAI(base, payload, WOSB_MODEL, messages, 0.7);
            pushChat("user", text);
            pushChat("assistant", reply);
            return { ok: true, text: reply, source: "wosb", note: "Режим: облако WOSB AI" };
          } catch (e2) {
            wosbError = e2.message;
          }
        }
      }
      return {
        ok: false,
        text: "Облачный шлюз WOSB AI не ответил: " + (wosbError || lastError || "неизвестная ошибка"),
        source: "wosb",
      };
    }

    return {
      ok: false,
      text: "Добавьте токен WOSB ID во вкладке «WOSB ID» или API-ключ (BYOK). " +
        "Файлы при этом остаются локально на устройстве.",
      source: "none",
    };
  }

  // ==================== статус-бар ====================

  async function initStatusBar() {
    if (!IS_NATIVE || !P.StatusBar) return;
    try {
      if (P.StatusBar.setStyle) await P.StatusBar.setStyle({ style: "LIGHT" });
    } catch (e) {}
    try {
      if (P.StatusBar.setBackgroundColor) {
        await P.StatusBar.setBackgroundColor({ color: "#0b0d10" });
      }
    } catch (e) {}
    try {
      if (P.StatusBar.setOverlaysWebView) await P.StatusBar.setOverlaysWebView({ overlay: false });
    } catch (e) {}
  }

  // ==================== публичный API ====================

  window.WOSB_MOBILE = {
    isNative: IS_NATIVE,
    keys: KEYS,
    site: WOSB_SITE,
    model: WOSB_MODEL,
    hydrate: hydrate,
    prefGet: prefGet,
    prefSet: prefSet,
    prefRemove: prefRemove,
    // шлюз
    getGateway: getGateway,
    setGateway: setGateway,
    getApiBase: getApiBase,
    getLocalBackendBase: getLocalBackendBase,
    // WOSB ID
    getToken: getToken,
    setToken: setToken,
    wosbIdLogin: wosbIdLogin,
    wosbIdLogout: wosbIdLogout,
    getAccount: getAccount,
    maskToken: maskToken,
    tokenPayload: tokenPayload,
    // локальные файлы
    listFiles: listFiles,
    readFile: readFile,
    uploadFiles: uploadFiles,
    deleteFile: deleteFile,
    downloadBlob: downloadBlob,
    searchFiles: searchFiles,
    fileText: fileText,
    // кэш/локальный индекс
    cacheFile: cacheFile,
    getCached: getCached,
    listCached: listCached,
    removeCached: removeCached,
    clearCache: clearCache,
    cacheSize: cacheSize,
    // файлы: нативное сохранение
    saveBlob: saveBlob,
    readNativeFile: readNativeFile,
    // BYOK
    localProviders: localProviders,
    saveLocalProvider: saveLocalProvider,
    removeLocalProvider: removeLocalProvider,
    setLocalActive: setLocalActive,
    activeLocalProvider: activeLocalProvider,
    // чат
    askAssistant: askAssistant,
    chatHistory: chatHistory,
    pushChat: pushChat,
    clearChat: clearChat,
  };

  // Гидратация настроек и оформление системной строки — как можно раньше.
  hydrate().then(initStatusBar).catch(() => {});
})();
