# WOSB Vault / WOSB Хранилище

Локальное файловое хранилище с быстрым поиском по документам и чатом с документами (RAG)
через единый облачный шлюз **https://ai.wosb-chat.us.ci** по токену WOSB ID или через
собственные API-ключи (BYOK). Один фронтенд — три оболочки: Windows-приложение (Electron),
PWA в браузере и мобильное приложение (Capacitor: Android/iOS).

> Локальный P2P и подключение телефона к ПК по IP-адресу (`192.168.x.x:8788` / QR)
> полностью отключены. Все клиенты работают напрямую с облачным сайтом, а файлы
> хранятся локально на устройстве.

## Быстрый старт (ПК)

```bat
python app.py
```

Откройте <http://127.0.0.1:8788>. Сервер слушает только loopback и обслуживает
интерфейс и файлы на диске ПК. Файлы хранятся в `vault_storage/` рядом с проектом
(в собранном .exe — в `%USERPROFILE%\WOSB Vault\vault_storage`).

## Облачный шлюз

Единый адрес по умолчанию — `https://ai.wosb-chat.us.ci`:

| Что | Куда идёт запрос |
|-----|------------------|
| Проверка и сохранение токена WOSB ID | `POST https://ai.wosb-chat.us.ci/api/auth/token` |
| Заголовок авторизации | `Authorization: Bearer <token>` |
| Чат с документами (RAG) | `POST https://ai.wosb-chat.us.ci/api/v1/chat/completions` |
| BYOK-провайдер (по выбору) | базовый URL провайдера + `/chat/completions` |
| Файлы и поиск | локально на устройстве (диск ПК / память телефона) |

Если на сайте нет эндпоинтов хранилища, файлы остаются на устройстве, а в чат
отправляется только текст документа как контекст запроса.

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
`resources\WOSB_Vault_Server.exe`). Приложение поднимает локальный сервер на
`http://127.0.0.1:8788` и открывает окно с интерфейсом.

### 3. Мобильное приложение (Capacitor)

```bat
"C:\Program Files\nodejs\npx.cmd" cap sync
cd android && gradlew.bat assembleDebug
```

APK: `android\app\build\outputs\apk\debug\app-debug.apk`.
iOS (.ipa) собирается на macOS — см. `.github/workflows/build-wosb-vault.yml`
(workflow собирает unsigned .ipa на `macos-latest` и .apk на Java 21).

## Мобильное приложение

Мобильный клиент использует те же `www/`, что и ПК, плюс слой `www/mobile.js` и
нативные плагины Capacitor:

| Плагин | Назначение |
|--------|-----------|
| `@capacitor/filesystem` | локальное хранение файлов на устройстве |
| `@capacitor/share` | системное меню «Поделиться» для скачанных файлов |
| `@capacitor/preferences` | токен WOSB ID, индекс локальных файлов, BYOK-ключи |
| `@capacitor/status-bar` | тёмная строка состояния, safe-area |

Что умеет мобильный интерфейс:

- **нижняя таб-панель** на 5 вкладок: Файлы, Поиск, Чат, Ключи, WOSB ID;
- **локальное хранилище**: загруженные документы сохраняются в памяти телефона;
- **быстрый локальный поиск** по именам и тексту документов (без сервера ПК);
- **вход по токену WOSB ID**: `POST https://ai.wosb-chat.us.ci/api/auth/token`
  с заголовком `Authorization: Bearer <token>`;
- **чат с документами**: контекст документа и сообщения уходят напрямую в
  `https://ai.wosb-chat.us.ci/api/v1/chat/completions` или к активному BYOK-провайдеру;
- **оффлайн-доступ** к ранее загруженным текстовым документам;
- **никакого P2P, QR и адреса ПК** — только облачный шлюз и память устройства.

## Авторизация

Токен WOSB ID проверяется напрямую облачным шлюзом и сохраняется на устройстве
(в `@capacitor/preferences` на телефоне, в `~/.config/wosb-code/config.json` на ПК).
При всех запросах к сайту передаётся `Authorization: Bearer <token>`.

Решение по токену всегда принимает облачный шлюз. Только если шлюз физически
недоступен (нет сети) либо не имеет эндпоинта проверки, токены `wosb-api//<ключ>`
принимаются по формату — чтобы вход работал офлайн.

## API локального сервера (только loopback)

| Метод | Путь | Назначение |
|-------|------|-----------|
| GET | `/api/health` | состояние локального сервера |
| GET | `/api/info` | пути хранилища и облачный шлюз |
| GET | `/api/files?dir=` | список локальных файлов |
| POST | `/api/files/upload` | загрузка файла на диск ПК |
| GET | `/api/files/{path}` | текст → JSON, `?download=1` → файл |
| DELETE | `/api/files/{path}` | удаление |
| POST | `/api/search` | локальный поиск |
| GET/POST/DELETE | `/api/llm/providers` | BYOK-провайдеры |
| POST | `/api/auth/login`, `/api/auth/logout` | токен WOSB ID |
