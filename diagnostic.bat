@echo off
chcp 936 >nul 2>&1
setlocal enabledelayedexpansion

:: pdf2zh 桌面版系统诊断：把运行环境、配置、日志汇总到一个 txt 报告
title pdf2zh 桌面版 - 系统诊断

set "APP_DIR=%~dp0"
set "PDF2ZH_APP_DIR=%APP_DIR%"
set "REPORT_FILE=%APP_DIR%diagnostic_report_%date:~0,4%%date:~5,2%%date:~8,2%_%time:~0,2%%time:~3,2%.txt"
set "REPORT_FILE=%REPORT_FILE: =0%"

echo 正在生成诊断报告...
(
echo ================================================================
echo   pdf2zh 桌面版 - 系统诊断报告
echo   生成时间: %date% %time%
echo   安装目录: %APP_DIR%
echo ================================================================
echo.
echo [系统]
ver
echo 架构: %PROCESSOR_ARCHITECTURE%
echo.
echo [运行环境]
if exist "%APP_DIR%core\runtime\python.exe" (echo Python 运行时: 正常) else (echo Python 运行时: 缺失 core\runtime\python.exe)
if exist "%APP_DIR%core\site-packages\PyQt5" (echo PyQt5: 正常) else (echo PyQt5: 缺失)
if exist "%APP_DIR%core\site-packages\pdf2zh\__init__.py" (echo pdf2zh 库: 正常) else (echo pdf2zh 库: 缺失)
if exist "%APP_DIR%ui\app.py" (echo 界面 ui 包: 正常) else (echo 界面 ui 包: 缺失 ui\app.py)
if exist "%APP_DIR%ui\translate_worker.py" (echo 翻译流水线: 正常) else (echo 翻译流水线: 缺失 ui\translate_worker.py)
if exist "%APP_DIR%assets\doclayout_yolo.onnx" (echo 版面模型: 正常) else (echo 版面模型: 缺失 assets\doclayout_yolo.onnx)
if exist "%APP_DIR%config\app.json" (echo 版本信息 config\app.json: 存在) else (echo 版本信息 config\app.json: 缺失，请运行 scripts\gen_app_json.py)
reg query "HKLM\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" /v Major >nul 2>&1
if !errorlevel! == 0 (echo VC++ 运行库: 已安装) else (echo VC++ 运行库: 未安装，AI 版面模型无法使用)
echo.
echo [版本 / 路径 / 配置 / 存储摘要（脱敏）]
if exist "%APP_DIR%core\runtime\python.exe" (
    "%APP_DIR%core\runtime\python.exe" "%APP_DIR%scripts\diag_summary.py"
) else (
    echo 缺少 Python 运行时，无法读取版本与路径摘要
)
echo.
echo [最近日志]
powershell -NoProfile -Command "$dirs = @((Join-Path $env:PDF2ZH_APP_DIR 'logs'), (Join-Path $env:LOCALAPPDATA 'pdf2zh\logs')); $f = foreach($d in $dirs){ if(Test-Path -LiteralPath $d){ Get-ChildItem -LiteralPath $d -Filter '*.log' -File -ErrorAction SilentlyContinue } }; $latest = $f | Sort-Object LastWriteTime -Descending | Select-Object -First 1; if($latest){ Write-Output ('--- ' + $latest.FullName + ' ---'); Get-Content -LiteralPath $latest.FullName -Tail 20 -ErrorAction SilentlyContinue } else { Write-Output '还没有日志文件' }"
echo.
echo [安装目录清单]
dir /b "%APP_DIR%"
) > "%REPORT_FILE%"

type "%REPORT_FILE%"
echo.
echo 报告已保存: %REPORT_FILE%
choice /c YN /m "是否将报告复制到剪贴板"
if %errorlevel% == 1 (
    type "%REPORT_FILE%" | clip
    echo 已复制到剪贴板
)
pause