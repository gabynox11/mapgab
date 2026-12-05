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
rem --- IA locale : Ollama démarré s'il est installé ---
tasklist /FI "IMAGENAME eq ollama.exe" | find /I "ollama.exe" >nul && goto ollama_ok
where ollama >nul 2>&1 && start "" /B ollama serve && goto ollama_ok
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" start "" /B "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" serve
:ollama_ok
rem --- Python fourni par MapGab-Setup.exe (dossier python), sinon environnement .venv (installation manuelle) ---
if not exist "%~dp0python\python.exe" goto venv
set "PATH=%~dp0python;%~dp0python\Scripts;%PATH%"
goto boucle
:venv
call .venv\Scripts\activate
:boucle
python -m pip install -q --disable-pip-version-check -r requirements.txt
start "" /wait pythonw -m mapgab.lanceur
rem code 3 = mise à jour installée : MapGab redémarre tout seul
if %errorlevel%==3 goto boucle
