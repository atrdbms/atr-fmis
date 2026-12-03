@echo off
REM Starts the website and the HTTPS front door (Caddy) together.
REM Put caddy.exe in this folder and your DuckDNS name in Caddyfile first.
cd /d "%~dp0"
start "ATR FMS website" venv\Scripts\python app.py
if exist caddy.exe (start "ATR HTTPS (Caddy)" caddy.exe run --config Caddyfile) else (echo caddy.exe not found - only the office address will work.)
