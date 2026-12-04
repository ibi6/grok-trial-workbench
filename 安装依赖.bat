@echo off
chcp 65001 >nul
echo 正在安装依赖 curl_cffi ...
python -m pip install -U curl_cffi
if %errorlevel% neq 0 (
    echo.
    echo [错误] 安装失败，请确认已安装 Python 3.9+ 并已加入环境变量 PATH。
) else (
    echo.
    echo [完成] 依赖已就绪，可以双击「启动工作台.bat」了。
)
pause
