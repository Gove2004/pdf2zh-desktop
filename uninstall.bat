@echo off
chcp 936 >nul 2>&1
setlocal enabledelayedexpansion

:: pdf2zh 桌面版卸载程序
title pdf2zh 桌面版 - 卸载程序

set "INSTALL_DIR=%~dp0"
if "%INSTALL_DIR:~-1%"=="\" set "INSTALL_DIR=%INSTALL_DIR:~0,-1%"
for %%I in ("%INSTALL_DIR%") do set "DRIVE_ROOT=%%~dI\"

echo ================================================================
echo   pdf2zh 桌面版 - 卸载程序
echo ================================================================
echo.
echo 安装目录: %INSTALL_DIR%
echo.

:: 安全校验：只允许在确认是 pdf2zh 安装目录时继续，防止误删
if /i "%INSTALL_DIR%"=="%DRIVE_ROOT%" goto :bad_dir
if not exist "%INSTALL_DIR%\_launcher.py" if not exist "%INSTALL_DIR%\pdf2zh.exe" goto :bad_dir
if not exist "%INSTALL_DIR%\core" if not exist "%INSTALL_DIR%\ui" goto :bad_dir
goto :ask

:bad_dir
echo [错误] 无法确认当前目录是 pdf2zh 桌面版的安装目录，已中止卸载。
echo        请把本脚本放在安装目录中再运行。
pause
exit /b 1

:ask
echo [警告] 此操作将移除 pdf2zh 桌面版程序、配置、缓存和快捷方式。
echo [注意] 翻译输出（pdf2zh_files）会尽量备份到用户目录，不会主动删除。
echo.
choice /c YN /m "确定要卸载 pdf2zh 桌面版吗"
if errorlevel 2 (
    echo 取消卸载
    pause
    exit /b 0
)

echo.
echo 开始卸载...

:: 1. 只结束本安装目录下的进程（绝不按 python.exe 镜像名误杀其他 Python 程序）
echo [1/6] 关闭本安装目录下运行中的程序...
set "PDF2ZH_UNINSTALL_DIR=%INSTALL_DIR%"
powershell -NoProfile -Command "$root=[IO.Path]::GetFullPath($env:PDF2ZH_UNINSTALL_DIR).TrimEnd('\') + '\'; Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ExecutablePath -and ([IO.Path]::GetFullPath($_.ExecutablePath)).StartsWith($root, [StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 2 /nobreak >nul

:: 2. 删除快捷方式
echo [2/6] 删除快捷方式...
set "DESKTOP=%USERPROFILE%\Desktop"
del "%DESKTOP%\pdf2zh 桌面版.lnk" 2>nul
set "STARTMENU=%APPDATA%\Microsoft\Windows\Start Menu\Programs"
del "%STARTMENU%\pdf2zh 桌面版.lnk" 2>nul
echo [OK] 快捷方式已清理

:: 3. 备份用户数据（全部使用绝对路径，避免从其他目录启动时备份错位置）
echo [3/6] 备份用户数据...
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss" 2^>nul`) do set "STAMP=%%i"
if not defined STAMP set "STAMP=backup"
set "BACKUP_DIR=%USERPROFILE%\pdf2zh_backup_%STAMP%"
mkdir "%BACKUP_DIR%" >nul 2>&1
if exist "%INSTALL_DIR%\pdf2zh_files" (
    echo 正在备份翻译文件到: %BACKUP_DIR%
    xcopy "%INSTALL_DIR%\pdf2zh_files" "%BACKUP_DIR%\pdf2zh_files" /e /i /q >nul 2>&1
)
if exist "%LOCALAPPDATA%\pdf2zh\pdf2zh_files" (
    echo 正在备份用户目录输出到: %BACKUP_DIR%
    xcopy "%LOCALAPPDATA%\pdf2zh\pdf2zh_files" "%BACKUP_DIR%\pdf2zh_files_user" /e /i /q >nul 2>&1
)
if exist "%USERPROFILE%\pdf2zh_gui_config.json" copy "%USERPROFILE%\pdf2zh_gui_config.json" "%BACKUP_DIR%\" >nul 2>&1
if exist "%USERPROFILE%\pdf2zh_gui_config.json.bak" copy "%USERPROFILE%\pdf2zh_gui_config.json.bak" "%BACKUP_DIR%\" >nul 2>&1
if exist "%USERPROFILE%\.config\PDFMathTranslate" xcopy "%USERPROFILE%\.config\PDFMathTranslate" "%BACKUP_DIR%\PDFMathTranslate" /e /i /q >nul 2>&1
echo [OK] 用户数据已备份到: %BACKUP_DIR%

:: 4. 清理用户配置和本应用缓存（只清理已知属于本应用的目录）
echo [4/6] 清理用户配置与缓存...
del "%USERPROFILE%\pdf2zh_gui_config.json" 2>nul
del "%USERPROFILE%\pdf2zh_gui_config.json.bak" 2>nul
del "%USERPROFILE%\pdf2zh_gui_config.broken.json" 2>nul
rmdir /s /q "%USERPROFILE%\.config\PDFMathTranslate" 2>nul
rmdir /s /q "%USERPROFILE%\.cache\pdf2zh" 2>nul
rmdir /s /q "%USERPROFILE%\.cache\babeldoc" 2>nul
rmdir /s /q "%USERPROFILE%\.pdf2zh_ocr_models" 2>nul
echo [OK] 配置与缓存已清理

:: 5. 删除程序文件（全部使用绝对路径）
echo [5/6] 删除程序文件...
for %%D in (core ui cache assets config scripts logs vendor tests) do (
    if exist "%INSTALL_DIR%\%%D" rmdir /s /q "%INSTALL_DIR%\%%D" 2>nul
)
for %%F in (_launcher.py app_paths.py pdf2zh.bat pdf2zh.vbs pdf2zh.exe pdf2zh.spec install.bat diagnostic.bat requirements.in requirements.txt VC_redist.x64.exe README.md README_EN.md INSTALL.md LICENSE THIRD_PARTY_NOTICES.md CHANGELOG.md install_manifest.txt) do (
    if exist "%INSTALL_DIR%\%%F" del /f /q "%INSTALL_DIR%\%%F" 2>nul
)
del "%INSTALL_DIR%\diagnostic_report_*.txt" 2>nul
echo [OK] 程序文件已清理

:: 6. 完成
echo [6/6] 卸载完成
echo.
echo ================================================================
echo   卸载完成！
echo ================================================================
echo.
echo 保留内容:
echo   - 翻译文件备份: %BACKUP_DIR%
echo   - 原始 pdf2zh_files 目录: %INSTALL_DIR%\pdf2zh_files
echo.
echo 如需完全清理，请手动删除备份目录和安装目录。

choice /c YN /m "是否删除整个安装目录（包括其中的 pdf2zh_files）"
if errorlevel 2 (
    echo 安装目录已保留: %INSTALL_DIR%
    goto :finish
)
echo 正在删除安装目录...
cd /d "%TEMP%"
rmdir /s /q "%INSTALL_DIR%" 2>nul
if exist "%INSTALL_DIR%" (
    echo [提示] 安装目录仍有文件被占用，请关闭资源管理器后手动删除。
) else (
    echo [OK] 安装目录已删除
)

:finish
echo.
echo 感谢使用 pdf2zh 桌面版！
pause
cd /d "%TEMP%"
del "%~f0" 2>nul