@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ========================================
echo  Сборка WOSB Vault (.exe, PyInstaller)
echo ========================================

cd /d "%~dp0"

:: Проверяем Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ОШИБКА: Python не найден в PATH.
    pause
    exit /b 1
)

:: Устанавливаем зависимости
echo [1/4] Установка зависимостей...
python -m pip install -r requirements.txt >nul 2>&1
if %errorlevel% neq 0 (
    echo ВНИМАНИЕ: не все зависимости установились, продолжаем...
)

:: Создаём spec-файл для компактной сборки (без тяжелых библиотек)
echo [2/4] Генерация spec-файла...
echo ^"^"^" WOSB Vault spec ^"^"^" > wosb_vault.spec
echo a = Analysis(['app.py'], >> wosb_vault.spec
echo     pathex=['.'], >> wosb_vault.spec
echo     binaries=[], >> wosb_vault.spec
echo     datas=[('manifest.json','.'), ('service-worker.js','.'), ('index.html','.')], >> wosb_vault.spec
echo     hiddenimports=['wosb_auth', 'onnx_engine', 'llm_providers', 'fastapi', 'uvicorn', 'requests'], >> wosb_vault.spec
echo     excludes=['torch', 'scipy', 'matplotlib', 'pandas', 'sklearn', 'tensorflow', 'transformers'], >> wosb_vault.spec
echo     win_no_prefer_redirects=False, >> wosb_vault.spec
echo     win_private_assemblies=False, >> wosb_vault.spec
echo     cipher=None, >> wosb_vault.spec
echo     noarchive=False), >> wosb_vault.spec
echo pyz = PYZ(a.pure), >> wosb_vault.spec
echo exe = EXE(pyz, a.scripts, [], >> wosb_vault.spec
echo            name='WOSB_Vault', >> wosb_vault.spec
echo            debug=False, >> wosb_vault.spec
echo            bootloader_ignore_signals=False, >> wosb_vault.spec
echo            strip=False, >> wosb_vault.spec
echo            upx=True, >> wosb_vault.spec
echo            upx_exclude=[], >> wosb_vault.spec
echo            runtime_tmpdir=None, >> wosb_vault.spec
echo            console=True, >> wosb_vault.spec
echo            disabled_windowed=False, >> wosb_vault.spec
echo            argv_emulation=False, >> wosb_vault.spec
echo            target_arch=None, >> wosb_vault.spec
echo            codesign_identity=None, >> wosb_vault.spec
echo            entitlements=None), >> wosb_vault.spec
echo app = BUNDLE(exe, >> wosb_vault.spec
echo     name='WOSB_Vault.app', >> wosb_vault.spec
echo     bundle_identifier=None), >> wosb_vault.spec
echo ) >> wosb_vault.spec

:: Собираем .exe (onefile)
echo [3/4] Сборка WOSB_Vault.exe (это может занять несколько минут)...
python -m PyInstaller --onefile --clean --name WOSB_Vault ^
    --add-data "manifest.json;." ^
    --add-data "service-worker.js;." ^
    --add-data "index.html;." ^
    --hidden-import wosb_auth ^
    --hidden-import onnx_engine ^
    --hidden-import llm_providers ^
    --hidden-import fastapi ^
    --hidden-import uvicorn ^
    --hidden-import requests ^
    --exclude-module torch ^
    --exclude-module scipy ^
    --exclude-module matplotlib ^
    app.py

if %errorlevel% neq 0 (
    echo ОШИБКА: сборка не удалась.
    pause
    exit /b 1
)

echo [4/4] Готово!
echo .
echo WOSB_Vault.exe находится в папке dist\
echo Размер файла:
if exist "dist\WOSB_Vault.exe" (
    for %%f in ("dist\WOSB_Vault.exe") do echo   %%~zf байт
)
echo .
pause
