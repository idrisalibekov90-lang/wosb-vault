@echo off
chcp 65001 > nul
set "ANDROID_SDK_ROOT=C:\Android\Sdk"
set "ANDROID_HOME=%ANDROID_SDK_ROOT%"
set "JAVA_HOME=C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot"
set "PATH=%ANDROID_SDK_ROOT%\tools;%ANDROID_SDK_ROOT%\platform-tools;%JAVA_HOME%\bin;C:\Program Files\nodejs;%PATH%"
call npx cap sync android
cd android
call .\gradlew.bat clean
call .\gradlew.bat assembleDebug
echo.
echo APK build completed. Check apk_log.txt for details.