@echo off
chcp 65001 > nul
set "PATH=C:\Program Files\nodejs;C:\Program Files (x86)\Common Files\Oracle\Java\javapath;%PATH%"
echo === НастройкаCapacitor ===
call npm install @capacitor/core @capacitor/cli @capacitor/android @capacitor/ios @capacitor/filesystem @capacitor/share
echo === Синхронизация Android ===
call npx cap sync android
echo === Сборка Android Debug ===
cd android
call .\gradlew.bat assembleDebug
echo === Готово! APK находится в: android\app\build\outputs\apk\debug ===