@echo off
setlocal
cd /d "%~dp0"

echo ==============================================
echo PDF Presenter NDI - автоустановка зависимостей
echo ==============================================

echo.
echo [1/4] Обновление pip...
py -m pip install --upgrade pip
if errorlevel 1 goto :err

echo.
echo [2/4] Установка основных зависимостей...
py -m pip install -r requirements.txt
if errorlevel 1 goto :err

echo.
echo [3/4] Установка NDIForPython напрямую из GitHub...
py -m pip install https://github.com/UnveilStudio/NDIForPython/archive/refs/heads/master.zip
if errorlevel 1 py -m pip install https://github.com/UnveilStudio/NDIForPython/archive/refs/heads/main.zip
if errorlevel 1 goto :err

echo.
echo [4/4] Проверка модулей...
py -c "from PIL import Image; import fitz; import tkinterdnd2; import ndi; print('OK: все зависимости установлены')"
if errorlevel 1 goto :err

echo.
echo Готово. Теперь можно запускать run_windows.bat
pause
exit /b 0

:err
echo.
echo Ошибка установки. Проверьте интернет и установленный Python.
pause
exit /b 1
