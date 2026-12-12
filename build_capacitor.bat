@echo off
chcp 65001 > nul
set "PATH=C:\Program Files\nodejs;C:\Program Files (x86)\Common Files\Oracle\Java\javapath;%PATH%"
call npm install
call npx cap add android
call npx cap add ios
call npx cap sync android
echo.
echo Build capacitor completed. Check cap_log.txt for details.