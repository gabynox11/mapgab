@echo off
chcp 65001 >nul
title MapGab
cd /d "%~dp0"
rem --- MapGab tourne toujours en administrateur (nécessaire pour piloter WinOLS et la VM ECM) ---
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs -WindowStyle Minimized"
  exit /b
)
tasklist /FI "IMAGENAME eq ollama.exe" | find /I "ollama.exe" >nul || start "" /B ollama serve
call .venv\Scripts\activate
:boucle
python -m pip install -q --disable-pip-version-check -r requirements.txt
start "" /wait pythonw -m mapgab.lanceur
rem code 3 = mise à jour installée : MapGab redémarre tout seul
if %errorlevel%==3 goto boucle
