@echo off
setlocal
cd /d %~dp0
uv run meteor-track --host 127.0.0.1 --port 8765 %*

