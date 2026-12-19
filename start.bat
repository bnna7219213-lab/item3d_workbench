@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [item3d_workbench] 启动后台服务...
echo 浏览器打开: http://127.0.0.1:8788
python server\app.py
pause