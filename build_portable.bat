@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"

echo =======================================================
echo  DONG GOI PORTABLE - TICH HOP MODEL + BACKEND
echo =======================================================

REM --- Check Python ---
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

REM --- Venv ---
set "VENV=%~dp0.venv-build"
set "PY=%VENV%\Scripts\python.exe"
set "PIP=%VENV%\Scripts\pip.exe"
set "PYINST=%VENV%\Scripts\pyinstaller.exe"

if not exist "%PY%" (
    echo Tao moi truong build voi Python 3.11...
    py -3.11 -m venv "%VENV%"
    if errorlevel 1 goto :error
)

echo Kiem tra Python version trong venv...
"%PY%" --version
if errorlevel 1 goto :error

"%PY%" -m pip install --upgrade pip wheel setuptools
if errorlevel 1 goto :error
"%PIP%" install -r requirements-build.txt
if errorlevel 1 goto :error

REM --- Clean + PyInstaller ---
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if not exist release mkdir release

echo Dang dong goi ung dung...
"%PYINST%" --noconfirm --clean MiLMMTBookTranslator_Portable.spec
if errorlevel 1 goto :error

set "DIST=dist\MiLMMT_Book_Translator"

REM --- Bundle Model ---
echo.
echo Dang tich hop model dich thuat...
set "MODEL_SRC=%LOCALAPPDATA%\MiLMMTBookTranslator\models\MiLMMT-46-4B-v0.1.Q4_K_M.gguf"
set "MODEL_DST=%DIST%\bundled_model"
mkdir "%MODEL_DST%" 2>nul
if exist "%MODEL_SRC%" (
    echo Copy model tu %MODEL_SRC%...
    copy /b "%MODEL_SRC%" "%MODEL_DST%\MiLMMT-46-4B-v0.1.Q4_K_M.gguf" >nul
    if errorlevel 1 goto :error
    echo Model da copy thanh cong.
) else (
    echo Model khong tim thay tai %MODEL_SRC%
    echo Ban can tai model truoc. Xem README.
    goto :error
)

REM --- Bundle CPU Backend ---
echo.
echo Dang tai va tich hop llama.cpp CPU backend...
set "TAG=b10276"
set "CPU_DIR=%DIST%\bundled_backend\cpu"
set "VK_DIR=%DIST%\bundled_backend\vulkan"
mkdir "%CPU_DIR%" 2>nul
mkdir "%VK_DIR%" 2>nul

set "TEMP_DL=%TEMP%\milmmt_backend_dl"
mkdir "%TEMP_DL%" 2>nul

REM Download CPU
set "CPU_ZIP=%TEMP_DL%\llama-cpu.zip"
set "CPU_URL=https://github.com/ggml-org/llama.cpp/releases/download/%TAG%/llama-%TAG%-bin-win-cpu-x64.zip"
if not exist "%CPU_ZIP%" (
    echo Downloading CPU backend...
    powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%CPU_URL%' -OutFile '%CPU_ZIP%'"
    if errorlevel 1 goto :error
)
echo Giai nen CPU backend...
powershell -NoProfile -Command "Expand-Archive -Path '%CPU_ZIP%' -DestinationPath '%CPU_DIR%' -Force"

REM Download Vulkan
set "VK_ZIP=%TEMP_DL%\llama-vulkan.zip"
set "VK_URL=https://github.com/ggml-org/llama.cpp/releases/download/%TAG%/llama-%TAG%-bin-win-vulkan-x64.zip"
if not exist "%VK_ZIP%" (
    echo Downloading Vulkan backend...
    powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%VK_URL%' -OutFile '%VK_ZIP%'"
    if errorlevel 1 goto :error
)
echo Giai nen Vulkan backend...
powershell -NoProfile -Command "Expand-Archive -Path '%VK_ZIP%' -DestinationPath '%VK_DIR%' -Force"

REM --- Verify backends ---
dir /s /b "%CPU_DIR%\llama-server.exe" >nul 2>nul
if errorlevel 1 (
    echo KHONG TIM THAY llama-server.exe trong CPU backend!
    goto :error
)
dir /s /b "%VK_DIR%\llama-server.exe" >nul 2>nul
if errorlevel 1 (
    echo KHONG TIM THAY llama-server.exe trong Vulkan backend!
    goto :error
)

REM --- Create ZIP ---
REM Dung tar (co san Windows 10+) thay vi Compress-Archive (khong ho tro file >2GB)
echo.
echo Dang nen thanh file ZIP portable (co the mat vai phut)...
del /q "release\MiLMMT_Book_Translator_Portable_Full.zip" 2>nul
pushd dist
tar -a -cf "..\release\MiLMMT_Book_Translator_Portable_Full.zip" MiLMMT_Book_Translator
popd
if errorlevel 1 goto :error

REM --- Summary ---
echo.
echo =======================================================
echo HOAN TAT - BAN PORTABLE DAY DU
echo =======================================================
echo Thu muc portable: %DIST%
echo File ZIP: release\MiLMMT_Book_Translator_Portable_Full.zip
for %%F in ("release\MiLMMT_Book_Translator_Portable_Full.zip") do echo Kich thuoc ZIP: %%~zF bytes
echo.
echo Ban co the copy thu muc "%DIST%" hoac giai nen ZIP
echo sang bat ky may tinh Windows 10/11 x64 nao.
echo =======================================================
explorer "%cd%\release"
pause
exit /b 0

:error
echo.
echo BUILD THAT BAI. Xem thong bao loi phia tren.
pause
exit /b 1
