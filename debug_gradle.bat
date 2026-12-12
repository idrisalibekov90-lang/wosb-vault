@echo off
set "JAVA_HOME=C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot"
set "PATH=%JAVA_HOME%\bin;%APPDATA%\npm;%PATH%"

echo Running: gradlew assembleDebug --info
call gradlew.bat assembleDebug --info > debug_log.txt 2>&1

type debug_log.txt