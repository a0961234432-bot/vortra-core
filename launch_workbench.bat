@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "VCORE_EXE=%ROOT_DIR%\.venv\Scripts\vcore.exe"

set "DATA_DIR=%~1"
if "%DATA_DIR%"=="" set "DATA_DIR=%VORTRA_DATA_DIR%"
if not "%DATA_DIR%"=="" if "%DATA_DIR:~-1%"=="\" set "DATA_DIR=%DATA_DIR:~0,-1%"

echo ==============================================================
echo   vortra-core 離線工程工作台 (100%% Local / Zero Network)
echo   引擎目錄: "%ROOT_DIR%"
if "%DATA_DIR%"=="" echo   執行模式: 內建合成範例機模式 (Synthetic Sample Mode)
if not "%DATA_DIR%"=="" echo   資料目錄: "%DATA_DIR%"
echo   關閉方式: 按 Ctrl+C 或直接關閉本視窗即可停機
echo ==============================================================
echo.

if exist "%VCORE_EXE%" goto :run_venv

where uv >nul 2>nul
if errorlevel 1 goto :missing_env

pushd "%ROOT_DIR%"
if "%DATA_DIR%"=="" goto :run_uv_sample

uv run --no-sync --offline vcore doctor --data-dir "%DATA_DIR%"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" goto :doctor_failed_popd

uv run --no-sync --offline vcore serve --data-dir "%DATA_DIR%" --lang zh-TW --open
set "RC=%ERRORLEVEL%"
popd
goto :after_serve

:run_uv_sample
uv run --no-sync --offline vcore doctor
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" goto :doctor_failed_popd

uv run --no-sync --offline vcore serve --lang zh-TW --open
set "RC=%ERRORLEVEL%"
popd
goto :after_serve

:run_venv
if "%DATA_DIR%"=="" goto :run_venv_sample

"%VCORE_EXE%" doctor --data-dir "%DATA_DIR%"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" goto :doctor_failed

"%VCORE_EXE%" serve --data-dir "%DATA_DIR%" --lang zh-TW --open
set "RC=%ERRORLEVEL%"
goto :after_serve

:run_venv_sample
"%VCORE_EXE%" doctor
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" goto :doctor_failed

"%VCORE_EXE%" serve --lang zh-TW --open
set "RC=%ERRORLEVEL%"
goto :after_serve

:after_serve
if not "%RC%"=="0" goto :serve_failed
endlocal
exit /b 0

:missing_env
echo [FAIL] 找不到 .venv\Scripts\vcore.exe 與 uv 指令。
echo 請先於 "%ROOT_DIR%" 目錄建立虛擬環境並執行 uv sync 安裝離線相依套件。
pause
exit /b 1

:doctor_failed_popd
popd
:doctor_failed
echo.
echo [FAIL] 環境預檢 (vcore doctor) 未通過，已中止啟動。
echo 請依上方 [FAIL] 與「建議處理」修正後再重新執行本啟動器。
pause
exit /b %RC%

:serve_failed
echo.
echo [FAIL] 工作台啟動失敗，錯誤碼: %RC%
echo 請確認埠號未被封鎖或參考上方訊息排查。
pause
exit /b %RC%
