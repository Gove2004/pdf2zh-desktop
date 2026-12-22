@echo off
chcp 936 >nul 2>&1
setlocal enabledelayedexpansion

:: pdf2zh 桌面版一键安装脚本
title pdf2zh 桌面版 - 安装程序

echo ================================================================
echo   pdf2zh 桌面版 - 一键安装程序
echo   PDF 文档翻译工具
echo ================================================================
echo.

:: 检查管理员权限：非管理员时自动请求提权（安装 VC++ 运行库与写开始菜单需要）
net session >nul 2>&1
if %errorLevel% == 0 (
    echo [信息] 检测到管理员权限
) else (
    echo [信息] 安装运行库与快捷方式需要管理员权限，正在请求提升权限...
    set "PDF2ZH_BAT=%~f0"
    powershell -NoProfile -Command "Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', ([char]34 + $env:PDF2ZH_BAT + [char]34) -Verb RunAs"
    if errorlevel 1 (
        echo [×] 未获得管理员权限
        echo 请右键本脚本，选择“以管理员身份运行”
        pause
        exit /b 1
    )
    exit /b 0
)

:: 设置安装目录
set "INSTALL_DIR=%~dp0"
echo [信息] 安装目录: %INSTALL_DIR%

:: 检查系统要求
echo.
echo [1/6] 检查系统要求...
ver | find "10.0" >nul
if %errorlevel% == 0 (
    echo [√] Windows 10/11 64位系统
) else (
    echo [×] 不支持的操作系统版本
    echo 需要 Windows 10/11 64位系统
    pause
    exit /b 1
)

:: 检查 VC++ Redistributable
echo.
echo [2/6] 检查 Visual C++ 运行库...
set "VC_OK=0"
set "VC_MINOR="
set "VC_MINOR_DEC=0"
for /f "tokens=3" %%a in ('reg query "HKLM\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" /v Minor 2^>nul ^| find /i "Minor"') do set "VC_MINOR=%%a"
if defined VC_MINOR set /a VC_MINOR_DEC=!VC_MINOR!
rem onnxruntime 1.21 需要 14.40 以上的运行库；旧版只看注册表键在不在，旧运行库也当已安装跳过
if !VC_MINOR_DEC! GEQ 40 set "VC_OK=1"
if "!VC_OK!"=="1" (
    echo [√] Visual C++ 运行库已安装（14.!VC_MINOR_DEC!）
) else (
    if defined VC_MINOR (
        echo [注意] Visual C++ 运行库版本过旧（14.!VC_MINOR_DEC!），需要更新
    ) else (
        echo [注意] 需要安装 Visual C++ 运行库
    )
    if exist "%INSTALL_DIR%VC_redist.x64.exe" (
        echo 正在安装 VC++ 运行库...
        "%INSTALL_DIR%VC_redist.x64.exe" /install /quiet /norestart
        set "VC_RC=!errorlevel!"
        if "!VC_RC!"=="0" (
            echo [√] VC++ 运行库安装成功
        ) else if "!VC_RC!"=="3010" (
            echo [√] VC++ 运行库安装成功（建议重启电脑）
        ) else if "!VC_RC!"=="1638" (
            echo [√] 已有更新版本的 VC++ 运行库
        ) else (
            echo [×] VC++ 运行库安装失败（代码 !VC_RC!）
            echo 请确认以管理员身份运行，或手动安装 VC_redist.x64.exe
            pause
            exit /b 1
        )
    ) else (
        echo [×] 找不到 VC_redist.x64.exe 安装包
        echo 请从 https://aka.ms/vs/17/release/vc_redist.x64.exe 下载
        pause
        exit /b 1
    )
)

:: 创建目录结构
echo.
echo [3/6] 创建目录结构...
mkdir "%INSTALL_DIR%pdf2zh_files" 2>nul
mkdir "%INSTALL_DIR%logs" 2>nul
echo [√] 目录结构创建完成（只读安装目录会自动改用 %LOCALAPPDATA%\pdf2zh）

:: 检查核心文件
echo.
echo [4/6] 检查核心模块...
if exist "%INSTALL_DIR%core\runtime\pythonw.exe" (
    echo [√] Python 运行时已就绪
) else (
    echo [×] Python 运行时缺失，请重新下载完整的发行包
    pause
    exit /b 1
)
if exist "%INSTALL_DIR%core\site-packages\pdf2zh\__init__.py" (
    echo [√] pdf2zh 本地补丁包已就绪
) else (
    echo [×] 缺少 pdf2zh 本地补丁包，请先运行 scripts\build_env.ps1
    pause
    exit /b 1
)

:: 检查依赖包
echo.
echo [5/6] 检查依赖包...
if exist "%INSTALL_DIR%ui\app.py" (
    echo [√] 界面文件已就绪
) else (
    echo [×] 界面文件缺失，请重新下载完整的发行包
    pause
    exit /b 1
)
if exist "%INSTALL_DIR%assets\doclayout_yolo.onnx" (
    echo [√] 自带版面模型已就绪
) else (
    echo [注意] 缺少 assets\doclayout_yolo.onnx，首次翻译会尝试联网下载
)
if exist "%INSTALL_DIR%config\app.json" (
    echo [√] 版本信息 config\app.json 已就绪
) else (
    echo [注意] 缺少 config\app.json，请先运行 scripts\gen_app_json.py
)

:: 创建桌面与开始菜单快捷方式（带图标）
echo.
echo [6/6] 创建快捷方式...
set "PDF2ZH_INSTALL_DIR=%INSTALL_DIR%"
set "PDF2ZH_TARGET=%INSTALL_DIR%pdf2zh.exe"
if not exist "%PDF2ZH_TARGET%" set "PDF2ZH_TARGET=%INSTALL_DIR%pdf2zh.bat"
set "PDF2ZH_ICON=%INSTALL_DIR%assets\icon.ico"

powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $target = $env:PDF2ZH_TARGET; $icon = $env:PDF2ZH_ICON; $links = @((Join-Path ([Environment]::GetFolderPath('Desktop')) 'pdf2zh 桌面版.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'pdf2zh 桌面版.lnk')); foreach ($l in $links) { $s = $ws.CreateShortcut($l); $s.TargetPath = $target; $s.WorkingDirectory = $env:PDF2ZH_INSTALL_DIR; $s.Description = 'pdf2zh 桌面版 - PDF 文档翻译工具'; if (Test-Path -LiteralPath $icon) { $s.IconLocation = $icon }; $s.Save(); Write-Output ('快捷方式已创建: ' + $l) }"

:: 写入安装清单（版本 / 时间 / 目录）
powershell -NoProfile -Command "$ver = 'unknown'; $p = Join-Path $env:PDF2ZH_INSTALL_DIR 'config\app.json'; if (Test-Path -LiteralPath $p) { try { $obj = Get-Content -LiteralPath $p -Raw -Encoding UTF8 | ConvertFrom-Json; if ($obj.app -and $obj.app.version) { $ver = $obj.app.version } elseif ($obj.version) { $ver = $obj.version } } catch {} }; if (-not $ver) { $ver = 'unknown' }; $lines = @('version=' + $ver, 'installed_at=' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), 'install_dir=' + $env:PDF2ZH_INSTALL_DIR); Set-Content -LiteralPath (Join-Path $env:PDF2ZH_INSTALL_DIR 'install_manifest.txt') -Value $lines -Encoding UTF8"

:: 安装完成
echo.
echo ================================================================
echo   安装完成！
echo ================================================================
echo.
echo 安装信息:
echo   - 安装目录: %INSTALL_DIR%
echo   - 启动方式: 双击桌面/开始菜单快捷方式、pdf2zh.exe 或 pdf2zh.bat
echo   - 输出目录: 安装目录下 pdf2zh_files\（只读目录时改用 %LOCALAPPDATA%\pdf2zh\pdf2zh_files）
echo   - 配置文件: %USERPROFILE%\pdf2zh_gui_config.json（API Key 在 Windows 上由 DPAPI 加密）
echo.
echo 使用说明:
echo   1. 双击桌面快捷方式或 pdf2zh.exe 启动程序
echo   2. 把单个 PDF 拖进右侧预览区
echo   3. 选择翻译服务并填写参数
echo   4. 点击「开始翻译」
echo.
echo 技术支持:
echo   - 项目主页: https://github.com/AaronGIG/pdf2zh-desktop
echo   - 问题反馈: https://github.com/AaronGIG/pdf2zh-desktop/issues
echo.

choice /c YN /m "是否现在启动 pdf2zh 桌面版"
if %errorlevel% == 1 (
    echo 正在启动程序...
    start "" "%PDF2ZH_TARGET%"
)

echo 感谢使用 pdf2zh 桌面版！
pause