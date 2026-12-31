@echo off
chcp 65001 >nul
title Signature de MapGab mobile
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0signer.ps1"
echo.
pause
