/*
 * WOSB Vault — мобильный слой (полу-нативный режим).
 *
 * Отвечает за:
 *   • хранение настроек/токена/кэша в @capacitor/preferences (с зеркалом в localStorage);
 *   • сохранение и отправку файлов через Filesystem (Cache) + Share (нативное меню);
 *   • оффлайн-кэш текстовых документов для чтения без сервера ПК;
 *   • прямой fallback-чат через https://ai.wosb-chat.us.ci/api/v1/chat/completions
 *     и локальные BYOK-провайдеры, когда сервер ПК недоступен;
 *   • быстрый вход по токену WOSB ID (POST /api/auth/token);
 *   • оформление системной строки состояния (@capacitor/status-bar).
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

  const KEYS = {
    apiBase: "wosb_api_base",
    token: "wosb_token",
    site: "wosb_site_url",
    cache: "wosb_offline_cache",
    providers: "wosb_local_providers",
    chat: "wosb_chat_history",
    account: "wosb_account",
  };

  const CACHE_MAX_FILES = 40;
  const CACHE_MAX_TOTAL = 2 * 1024 * 1024; // 2 МБ на всё устройство
  const CACHE_MAX_FILE = 256 * 1024;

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
   * Вызывается на старте до computeApiBase(), чтобы интерфейс сразу видел
   * сохранённые адрес сервера, токен и кэш.
   */
  async function hydrate() {
    if (!P.Preferences) return;
    for (const key of Object.values(KEYS)) {
      try {
        const r = await P.Preferences.get({ key: key });
        if (r && r.value != null && localStorage.getItem(key) !== r.value) {
          localStorage.setItem(key, r.value);
        }
      } catch (e) {}
    }
  }

  // ==================== базовые утилиты ====================

  function getApiBase() {
    try {
      if (typeof apiBase !== "undefined" && apiBase) return String(apiBase).replace(/\/+$/, "");
    } catch (e) {}
    return (localStorage.getItem(KEYS.apiBase) || "http://127.0.0.1:8788").replace(/\/+$/, "");
  }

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

  // ==================== токен WOSB ID ====================

  async function getToken() {
    return (localStorage.getItem(KEYS.token) || "").trim();
  }

  async function setToken(token, account) {
    token = String(token || "").trim();
    if (token) await prefSet(KEYS.token, token);
    else await prefRemove(KEYS.token);
    if (account) writeJson(KEYS.account, account);
  }

  function tokenPayload(token) {
    token = String(token || "").trim();
    return token.indexOf("wosb-api//") === 0 ? token.slice("wosb-api//".length) : token;
  }

  function maskToken(token) {
    token = String(token || "");
    if (token.length <= 14) return token.slice(0, 4) + "…";
    return token.slice(0, 10) + "…" + token.slice(-4);
  }

  /** POST https://ai.wosb-chat.us.ci/api/auth/token */
  async function wosbIdLogin(token) {
    token = String(token || "").trim();
    if (!token) return { ok: false, error: "Введите токен WOSB ID" };
    if (token.length < 12 || /\s/.test(token)) {
      return { ok: false, error: "Токен слишком короткий или содержит пробелы" };
    }
    const site = (localStorage.getItem(KEYS.site) || WOSB_SITE).replace(/\/+$/, "");
    try {
      const r = await fetch(site + "/api/auth/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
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
      // Токен wosb-api// валиден структурно: сервер мог не уметь его проверять.
      if (token.indexOf("wosb-api//") === 0 && [404, 405, 501].indexOf(r.status) >= 0) {
        await setToken(token, { username: "WOSB API", site: site, offline: true, checked_at: Date.now() });
        return { ok: true, account: { username: "WOSB API", offline: true } };
      }
      return { ok: false, error: (data && (data.error || data.detail)) || ("HTTP " + r.status) };
    } catch (e) {
      // Нет сети — токен формата wosb-api// принимаем офлайн.
      if (token.indexOf("wosb-api//") === 0) {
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

  // ==================== оффлайн-кэш файлов ====================

  function cacheMap() {
    const data = readJson(KEYS.cache, {});
    return data && typeof data === "object" ? data : {};
  }

  function cacheSave() {
    writeJson(KEYS.cache, cacheMap());
  }

  /** Сохранить текст документа для оффлайн-доступа. */
  function cacheFile(path, name, content, truncated) {
    if (!path || typeof content !== "string" || !content) return;
    const map = cacheMap();
    const entry = {
      path: path,
      name: name || path.split("/").pop(),
      size: content.length,
      truncated: !!truncated,
      ts: Date.now(),
      content: content.slice(0, CACHE_MAX_FILE),
    };
    map[path] = entry;

    // Эвакуация старых записей, чтобы не раздувать хранилище.
    const entries = Object.keys(map).map((k) => map[k]).sort((a, b) => (b.ts || 0) - (a.ts || 0));
    let total = 0;
    const keep = {};
    entries.forEach((e) => {
      total += (e.content || "").length;
      if (Object.keys(keep).length < CACHE_MAX_FILES && total <= CACHE_MAX_TOTAL) keep[e.path] = e;
    });
    writeJson(KEYS.cache, keep);
  }

  function getCached(path) {
    return cacheMap()[path] || null;
  }

  function listCached() {
    return Object.keys(cacheMap())
      .map((k) => cacheMap()[k])
      .sort((a, b) => (b.ts || 0) - (a.ts || 0));
  }

  function removeCached(path) {
    const map = cacheMap();
    delete map[path];
    writeJson(KEYS.cache, map);
  }

  function clearCache() {
    writeJson(KEYS.cache, {});
  }

  function cacheSize() {
    return listCached().reduce((sum, e) => sum + (e.content || "").length, 0);
  }

  // ==================== файлы: нативное сохранение и шаринг ====================

  /**
   * Сохранить Blob в Cache и открыть системное меню «Поделиться».
   * Возвращает true, если нативный путь сработал.
   */
  async function saveBlob(blob, filename) {
    if (!IS_NATIVE || !P.Filesystem) return false;
    const safeName = String(filename || "file").replace(/[\\/:*?"<>|]+/g, "_");
    const path = "wosb-share/" + Date.now() + "-" + safeName;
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
            title: safeName,
            text: "Файл из WOSB Vault",
            url: written.uri,
            dialogTitle: "Отправить «" + safeName + "»",
          });
          return true;
        } catch (e) {
          // Пользователь закрыл меню — файл уже в кэше, это не ошибка.
          return true;
        }
      }
      return true;
    } catch (e) {
      console.warn("WOSB: не удалось сохранить файл нативно", e);
      return false;
    }
  }

  /** Прочитать локальный файл (после выбора в WebView) как data URL. */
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

  // ==================== прямой чат (без сервера ПК) ====================

  async function callOpenAI(baseUrl, apiKey, model, messages, temperature) {
    const base = String(baseUrl || "").replace(/\/+$/, "");
    if (!base || !apiKey) throw new Error("провайдер не настроен");
    const url = base + "/chat/completions";
    const r = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + apiKey,
      },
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
    const cached = docPath ? getCached(docPath) : null;

    if (cached && cached.content) {
      messages.push({
        role: "system",
        content: "Ты ассистент для ответа на вопросы по документу. Отвечай только на основе контекста. Если ответа нет — скажи, что информации недостаточно.",
      });
      messages.push({
        role: "user",
        content: "Контекст документа «" + cached.name + "»:\n" + cached.content.slice(0, 6000) +
          "\n\nВопрос: " + text,
      });
    } else {
      chatHistory().forEach((m) => messages.push({ role: m.role, content: m.content }));
      messages.push({ role: "user", content: text });
    }

    const base = getApiBase();
    let pcReachable = false;
    let pcError = "";

    // 1) Сервер ПК (полный функционал: ONNX, файлы, активный провайдер).
    try {
      let d;
      if (docPath) {
        d = await window.apiJson("/api/llm/ask-document", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: text, path: docPath }),
        });
        pcReachable = true;
        if (d.ok) return { ok: true, text: d.answer || "", source: "pc" };
        pcError = d.error || "";
      } else {
        d = await window.apiJson("/api/llm/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ messages: messages, temperature: 0.7 }),
        });
        pcReachable = true;
        if (d.ok) return { ok: true, text: d.response || "", source: "pc" };
        pcError = d.error || "";
      }
    } catch (e) {
      // Сервер недоступен — идём в прямой режим.
      pcError = e.message || "";
    }

    // 2) Прямой режим: активный локальный BYOK-провайдер.
    if (docPath && (!cached || !cached.content)) {
      return {
        ok: false,
        text: (pcReachable
          ? "Сервер ПК ответил: «" + (pcError || "LLM не настроен") + "». "
          : "Сервер ПК (" + base + ") недоступен. ") +
          "Документ «" + docPath + "» ещё не сохранён в кэше телефона — откройте его при подключении к ПК.",
        source: "cache",
        pcReachable: pcReachable,
        pcError: pcError,
      };
    }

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
          source: "direct",
          note: "Прямой режим: " + (provider.name || provider.key) + " (сервер ПК недоступен)",
        };
      } catch (e) {
        lastError = e.message;
        // Пробуем WOSB ID ниже.
      }
    }

    // 3) Прямой режим через WOSB ID.
    const token = await getToken();
    if (token) {
      const payload = tokenPayload(token);
      const attempts = [{ key: token, base: WOSB_SITE + "/api/v1" }];
      let wosbError = "";
      for (const c of attempts) {
        try {
          const reply = await callOpenAI(c.base, c.key, WOSB_MODEL, messages, 0.7);
          pushChat("user", text);
          pushChat("assistant", reply);
          return { ok: true, text: reply, source: "wosb", note: "Прямой режим WOSB AI" };
        } catch (e) {
          wosbError = e.message;
          // Для старых токенов без префикса пробуем «сырой» ключ.
          if (e.status === 401 && payload && payload !== token) {
            try {
              const reply = await callOpenAI(c.base, payload, WOSB_MODEL, messages, 0.7);
              pushChat("user", text);
              pushChat("assistant", reply);
              return { ok: true, text: reply, source: "wosb", note: "Прямой режим WOSB AI" };
            } catch (e2) {
              wosbError = e2.message;
            }
          }
        }
      }
      return {
        ok: false,
        text: (pcReachable
          ? "Сервер ПК ответил: «" + (pcError || "LLM не настроен") + "». "
          : "Сервер ПК (" + base + ") недоступен. ") +
          "Прямой запрос к WOSB AI не удался: " + (wosbError || lastError || "неизвестная ошибка"),
        source: "wosb",
        pcReachable: pcReachable,
        pcError: pcError,
      };
    }

    return {
      ok: false,
      text: (pcReachable
        ? "Сервер ПК ответил: «" + (pcError || "LLM не настроен") + "». "
        : "Сервер ПК (" + base + ") недоступен. ") +
        "Для работы вне домашней сети укажите токен WOSB ID во вкладке «WOSB ID» или добавьте API-ключ (BYOK).",
      source: "none",
      pcReachable: pcReachable,
      pcError: pcError,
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
    hydrate: hydrate,
    prefGet: prefGet,
    prefSet: prefSet,
    prefRemove: prefRemove,
    getApiBase: getApiBase,
    // WOSB ID
    getToken: getToken,
    setToken: setToken,
    wosbIdLogin: wosbIdLogin,
    wosbIdLogout: wosbIdLogout,
    getAccount: getAccount,
    maskToken: maskToken,
    // кэш
    cacheFile: cacheFile,
    getCached: getCached,
    listCached: listCached,
    removeCached: removeCached,
    clearCache: clearCache,
    cacheSize: cacheSize,
    // файлы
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
