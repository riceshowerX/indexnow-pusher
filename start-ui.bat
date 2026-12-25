@echo off
chcp 65001 >nul
cd /d "%~dp0"
title IndexNow Push Tool
python "%~dp0indexnow.py" ui
if errorlevel 1 (
  echo.
  echo 启动失败：请确认电脑已安装 Python 3.8 及以上版本，并已将 python 加入 PATH。
  pause
)
