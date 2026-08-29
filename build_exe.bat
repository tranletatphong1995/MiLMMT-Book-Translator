@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"

echo =======================================================
echo  DONG GOI MiLMMT BOOK TRANSLATOR - TU DONG HOAN TOAN
echo =======================================================

where py >nul 2>nul
if errorlevel 1 (
    echo Khong tim thay Python Launcher.
    where winget >nul 2>nul
    if errorlevel 1 (
        echo Vui long cai Python 3.11 x64, sau do chay lai file nay.
        pause
        exit /b 1
    )
    echo Dang cai Python 3.11 bang winget...
    winget install --id Python.Python.3.11 -e --accept-package-agreements --accept-source-agreements
    if errorlevel 1 exit /b 1
)

py -3.11 -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo Dang cai Python 3.11...
    winget install --id Python.Python.3.11 -e --accept-package-agreements --accept-source-agreements
)

if not exist ".venv-build\Scripts\python.exe" (
    echo Tao moi truong build...
    py -3.11 -m venv .venv-build
    if errorlevel 1 goto :error
)

call ".venv-build\Scripts\activate.bat"
python -m pip install --upgrade pip wheel setuptools
if errorlevel 1 goto :error
pip install -r requirements-build.txt
if errorlevel 1 goto :error

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if not exist release mkdir release

echo Dang dong goi ung dung...
pyinstaller --noconfirm --clean MiLMMTBookTranslator.spec
if errorlevel 1 goto :error

echo Tao goi ZIP du phong...
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path 'release\MiLMMT_Book_Translator_Portable.zip') { Remove-Item 'release\MiLMMT_Book_Translator_Portable.zip' -Force }; Compress-Archive -Path 'dist\MiLMMT_Book_Translator\*' -DestinationPath 'release\MiLMMT_Book_Translator_Portable.zip' -CompressionLevel Optimal"

set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    where winget >nul 2>nul
    if not errorlevel 1 (
        echo Dang cai Inno Setup de tao file Setup.exe...
        winget install --id JRSoftware.InnoSetup -e --accept-package-agreements --accept-source-agreements
        set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
        if not exist "!ISCC!" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
    )
)

if exist "!ISCC!" (
    echo Dang tao file cai dat EXE...
    "!ISCC!" installer.iss
    if errorlevel 1 goto :error
) else (
    echo Khong tim thay Inno Setup. Da tao ban Portable ZIP thay the.
)

echo.
echo =======================================================
echo HOAN TAT
echo File cai dat: release\MiLMMT_Book_Translator_Setup.exe
echo Ban portable: release\MiLMMT_Book_Translator_Portable.zip
echo =======================================================
explorer "%cd%\release"
pause
exit /b 0

:error
echo.
echo BUILD THAT BAI. Xem thong bao loi phia tren.
pause
exit /b 1
