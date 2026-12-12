# WOSB Vault / WOSB Хранилище

Локальное файловое хранилище с оффлайн-поиском (ONNX rubert-tiny2) и чатом с документами
через собственные API-ключи (BYOK). Один бэкенд — три оболочки: Windows-приложение
(Electron), PWA в браузере и мобильное приложение (Capacitor: Android/iOS).

## Быстрый старт (ПК)

```bat
python app.py
```

Откройте <http://127.0.0.1:8788>. Файлы хранятся в `vault_storage/` рядом с проектом
(в собранном .exe — в `%USERPROFILE%\WOSB Vault\vault_storage`).

## Сборка

### 1. Серверный движок

```bat
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name WOSB_Vault_Server ^
    --add-data "www;www" --add-data "models;models" app.py
```
или `build_exe.bat` (он же копирует .exe в `dist_electron\win-unpacked\resources`).

Результат: `dist\WOSB_Vault_Server.exe`.

### 2. Портативное Windows-приложение (Electron)

```bat
"C:\Program Files\nodejs\npm.cmd" run dist
```

Результат: `dist_electron\WOSB-Vault-1.0.0-portable.exe` (серверный движок лежит внутри
`resources\WOSB_Vault_Server.exe`). Приложение поднимает сервер на `http://127.0.0.1:8788`
и открывает окно с интерфейсом.

### 3. Мобильное приложение (Capacitor)

```bat
"C:\Program Files\nodejs\npx.cmd" cap sync
cd android && gradlew.bat assembleDebug
```

APK: `android\app\build\outputs\apk\debug\app-debug.apk`.
iOS (.ipa) собирается на macOS — см. `.github/workflows/build-wosb-vault.yml`
(workflow собирает unsigned .ipa и .apk на GitHub Actions).

## Мобильное приложение (полу-нативный режим)

Мобильный клиент использует те же `www/`, что и ПК, плюс отдельный слой
`www/mobile.js` и нативные плагины Capacitor:

| Плагин | Назначение |
|--------|-----------|
| `@capacitor/filesystem` | сохранение в `Cache` и чтение локальных файлов |
| `@capacitor/share` | системное меню «Поделиться» для скачанных файлов |
| `@capacitor/preferences` | адрес ПК, токен WOSB ID, кэш документов, BYOK-ключи |
| `@capacitor/status-bar` | тёмная строка состояния, safe-area |

Что умеет мобильный интерфейс:

- **нижняя таб-панель** на 5 вкладок: Файлы, Поиск, Чат, Ключи, WOSB ID;
- **safe-area** для «челки» и жестовой полосы (`env(safe-area-inset-*)`);
- **загрузка с телефона** через системный выбор файлов;
- **предпросмотр текста** в модальном окне (не уходит на сырой JSON);
- **сохранение/отправка** файла: `Filesystem.writeFile` в `Cache` → `Share.share`;
- **оффлайн-кэш**: открытые текстовые документы доступны без сервера ПК;
- **подключение к ПК** по IP (`http://192.168.x.x:8788`) с проверкой `/api/health`;
- **быстрый вход по токену WOSB ID**: `POST https://ai.wosb-chat.us.ci/api/auth/token`,
  токен хранится в `@capacitor/preferences`;
- **прямой режим**: если ПК недоступен, чат идёт через
  `https://ai.wosb-chat.us.ci/api/v1/chat/completions` (токен WOSB ID) или через
  активный BYOK-провайдер, а документы берутся из локального кэша.

## Как подключить телефон

1. Запустите сервер на ПК (`WOSB_Vault_Server.exe` или Electron-приложение).
2. В интерфейсе на ПК нажмите «QR для телефона» — в QR будет LAN-адрес вида
   `http://192.168.x.x:8788`.
3. Отсканируйте QR камерой (мобильный браузер) **или** в приложении откройте
   «WOSB ID → Сервер хранилища ПК», введите адрес и нажмите «Подключиться».
4. Телефон и ПК должны быть в одной Wi-Fi сети.
5. Для работы вне дома войдите по токену WOSB ID — чат продолжит работать напрямую.

## Авторизация

По умолчанию включён локальный режим: файлы доступны без токена. Для обязательной
авторизации задайте переменную окружения `WOSB_VAULT_REQUIRE_AUTH=1`.

Токены `wosb-api//<ключ>` (и обычные токены WOSB ID) сохраняются в
`~/.config/wosb-code/config.json` и проверяются на шлюзе WOSB ID; токен `wosb-api//`
дополнительно валидируется локально по формату (работает офлайн).

## API (основное)

| Метод | Путь | Назначение |
|-------|------|-----------|
| GET | `/api/health` | состояние сервера |
| GET | `/api/info` | адреса ПК/LAN, пути хранилища |
| GET | `/api/files?dir=` | список файлов (с папками) |
| POST | `/api/files/upload` | загрузка файла |
| GET | `/api/files/{path}` | текст → JSON, `?download=1` → файл |
| DELETE | `/api/files/{path}` | удаление |
| POST | `/api/search` | семантический поиск |
| GET/POST/DELETE | `/api/llm/providers` | BYOK-провайдеры |
| POST | `/api/llm/chat`, `/api/llm/ask-document` | чат / вопрос по документу |
| POST | `/api/auth/login`, `/api/auth/logout` | токен WOSB ID |
