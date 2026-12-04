@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动 Grok Trial 工作台...
python workbench.py
pause
