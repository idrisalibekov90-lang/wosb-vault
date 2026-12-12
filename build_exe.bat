@echo off
chcp 65001 >nul
setlocal

echo ========================================
echo  Сборка WOSB Vault — серверный движок (.exe)
echo  PyInstaller --onefile --windowed
echo ========================================

cd /d "%~dp0"

python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ОШИБКА: Python не найден в PATH.
    pause
    exit /b 1
)

echo [1/4] Установка зависимостей...
python -m pip install -r requirements.txt >nul 2>&1
if %errorlevel% neq 0 (
    echo ВНИМАНИЕ: не все зависимости установились, продолжаем...
)

echo [2/4] Сборка WOSB_Vault_Server.exe (onefile, windowed)...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name WOSB_Vault_Server ^
    --add-data "www;www" ^
    --add-data "models;models" ^
    --hidden-import app ^
    --hidden-import wosb_auth ^
    --hidden-import onnx_engine ^
    --hidden-import llm_providers ^
    --hidden-import fastapi ^
    --hidden-import starlette ^
    --hidden-import uvicorn ^
    --hidden-import uvicorn.logging ^
    --hidden-import uvicorn.loops.auto ^
    --hidden-import uvicorn.protocols.http.auto ^
    --hidden-import uvicorn.protocols.websockets.auto ^
    --hidden-import uvicorn.lifespan.on ^
    --hidden-import requests ^
    --hidden-import onnxruntime ^
    --hidden-import tokenizers ^
    --exclude-module torch ^
    --exclude-module tensorflow ^
    --exclude-module transformers ^
    --exclude-module scipy ^
    --exclude-module matplotlib ^
    --exclude-module pandas ^
    --exclude-module sklearn ^
    app.py

if %errorlevel% neq 0 (
    echo ОШИБКА: сборка серверного движка не удалась.
    pause
    exit /b 1
)

echo [3/4] Обновление копии в dist_electron\win-unpacked\resources...
if exist "dist_electron\win-unpacked\resources" (
    copy /Y "dist\WOSB_Vault_Server.exe" "dist_electron\win-unpacked\resources\WOSB_Vault_Server.exe" >nul
    echo   Скопировано в dist_electron\win-unpacked\resources
) else (
    echo   Папка dist_electron\win-unpacked\resources ещё не создана — пропуск.
)

echo [4/4] Готово.
for %%f in ("dist\WOSB_Vault_Server.exe") do echo   dist\WOSB_Vault_Server.exe — %%~zf байт
echo.
echo Далее: сборка Electron-приложения
echo   "C:\Program Files\nodejs\npm.cmd" run dist
echo.
pause
