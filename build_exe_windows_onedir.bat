@echo off
setlocal
cd /d "%~dp0"
title PDF Presenter NDI - Build v0.6.11

echo =============================================================
echo PDF Presenter NDI v0.6.11 - WINDOWS ONE-DIR BUILD
echo =============================================================
echo.
echo [1/4] Installing and checking dependencies...
call install_windows.bat
if errorlevel 1 goto :error

echo.
echo [2/4] Installing PyInstaller...
py -m pip install --upgrade pyinstaller
if errorlevel 1 goto :error

echo.
echo [3/4] Checking PyMuPDF, PIL, drag and drop, NDI bindings...
py -c "import pymupdf, PIL, tkinterdnd2, ndi, psutil; print('All required modules are available')"
if errorlevel 1 goto :error

echo.
echo [4/4] Packaging directory of files (diagnostic build)...
py -m PyInstaller ^
    --noconfirm --clean --onedir --windowed ^
    --name "PDF Presenter NDI" ^
    --icon "icons\app_icon.ico" ^
    --add-data "icons;icons" ^
    --add-data "donation;donation" ^
    --hidden-import=pymupdf ^
    --collect-all pymupdf ^
    --collect-all tkinterdnd2 ^
    --collect-all ndi ^
    --hidden-import=PIL.ImageTk ^
    --hidden-import=PIL.ImageOps ^
    --hidden-import=PIL.ImageDraw ^
    --hidden-import=PIL.ImageFont ^
    --hidden-import=PIL.PngImagePlugin ^
    --hidden-import=PIL.JpegImagePlugin ^
    --exclude-module matplotlib ^
    --exclude-module pandas ^
    --exclude-module scipy ^
    --exclude-module PyQt5 ^
    --exclude-module PyQt6 ^
    --exclude-module PySide2 ^
    --exclude-module PySide6 ^
    main.py
if errorlevel 1 goto :error

if not exist "dist\PDF Presenter NDI\PDF Presenter NDI.exe" goto :error

echo.
echo Removing intermediate build files...
if exist "build" rmdir /s /q "build"
if exist "PDF Presenter NDI.spec" del /q "PDF Presenter NDI.spec"
echo.
echo =============================================================
echo SUCCESS: dist\PDF Presenter NDI\PDF Presenter NDI.exe
echo =============================================================
echo.
echo IMPORTANT: NDI Runtime must be installed separately on Windows.
echo Size depends on installed Python and package versions; verify EXE features.
echo The onedir application must be distributed with its entire folder.
echo.
pause
exit /b 0

:error
echo.
echo BUILD FAILED. Read the error messages above.
echo Do not use the previous EXE until the build succeeds.
pause
exit /b 1
