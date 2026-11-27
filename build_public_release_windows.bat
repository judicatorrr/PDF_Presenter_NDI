@echo off
setlocal
cd /d "%~dp0"
title PDF Presenter NDI - Public Release (ONEDIR)
echo Building PUBLIC RELEASE as a folder (ONEDIR).
echo This is not an antivirus guarantee. Review dependencies and scan before publishing.
call build_exe_windows_onedir.bat
if errorlevel 1 exit /b 1
if not exist "dist\PDF Presenter NDI\PDF Presenter NDI.exe" (
 echo Release output not found.
 exit /b 1
)
echo.
echo Ready: dist\PDF Presenter NDI\
echo Keep the ENTIRE folder when distributing.
echo Scan and hash the folder contents before publishing.
pause
exit /b 0
