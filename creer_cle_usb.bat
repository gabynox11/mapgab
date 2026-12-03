@echo off
chcp 65001 >nul
title Creation de MapGab portable
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0creer_cle_usb.ps1"
