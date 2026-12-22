@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (echo Перетягни plan.json на цей файл & pause & exit /b 1)
python -m auto_broll render "%~1"
pause
