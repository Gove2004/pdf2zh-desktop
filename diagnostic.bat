@echo off
chcp 936 >nul 2>&1
setlocal enabledelayedexpansion

:: pdf2zh 桌面版系统诊断：把运行环境、配置、日志汇总到一个 txt 报告
title pdf2zh 桌面版 - 系统诊断

set "APP_DIR=%~dp0"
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
if exist "%APP_DIR%ui\server.py" (echo 本地服务 ui\server.py: 正常) else (echo 本地服务: 缺失)
if exist "%APP_DIR%core\site-packages\pdf2zh" (echo pdf2zh 库: 正常) else (echo pdf2zh 库: 缺失)
if exist "%APP_DIR%ui\web\index.html" (echo 界面页面: 正常) else (echo 界面页面: 缺失 ui\web\index.html)
if exist "%APP_DIR%ui\translate_worker.py" (echo 翻译流水线: 正常) else (echo 翻译流水线: 缺失 ui\translate_worker.py)
if exist "%APP_DIR%config\app.json" (echo 版本信息 config\app.json: 存在) else (echo 版本信息 config\app.json: 缺失)
reg query "HKLM\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" /v Major >nul 2>&1
if !errorlevel! == 0 (echo VC++ 运行库: 已安装) else (echo VC++ 运行库: 未安装，AI 版面模型无法使用)
echo.
echo [用户配置]
if exist "%USERPROFILE%\pdf2zh_gui_config.json" (echo 用户配置: 存在) else (echo 用户配置: 未使用，全部为默认值)
echo.
echo [最近日志]
if exist "%APP_DIR%logs" (
    for /f %%f in ('dir /b /o-d "%APP_DIR%logs\*.log" 2^>nul') do (
        echo --- %%f ---
        powershell -NoProfile -Command "Get-Content -LiteralPath '%APP_DIR%logs\%%f' -Tail 15"
        goto :log_done
    )
)
echo 还没有日志文件
:log_done
echo.
echo [目录]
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