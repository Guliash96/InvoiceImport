@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
python -B -m invoice_import.window %*
if errorlevel 1 pause
