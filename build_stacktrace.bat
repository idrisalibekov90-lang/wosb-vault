@echo off
set "ANDROID_SDK_ROOT=C:\Android\Sdk"
set "ANDROID_HOME=C:\Android\Sdk"
set "JAVA_HOME=C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot"
set "PATH=%ANDROID_SDK_ROOT%\tools;%ANDROID_SDK_ROOT%\platform-tools;%JAVA_HOME%\bin;C:\Program Files\nodejs;%PATH%"

cd D:\rkf\wosb_vault\android
call gradlew.bat --stacktrace assembleDebug > stacktrace_log.txt 2>&1

type stacktrace_log.txt