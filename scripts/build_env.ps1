#Requires -Version 7
<#
.SYNOPSIS
重建 pdf2zh 桌面版 Windows 运行环境：core\runtime（嵌入式 Python 3.12）+ core\site-packages（锁定依赖）+ config\app.json。

.DESCRIPTION
发行包里的 core\site-packages 就是按本脚本装出来的。构建机需要一份带 pip 的 Python 3.12 x64（不要求是这个项目自带的运行时）。

步骤：
  1. 检查 core\runtime：缺 python.exe 时用 -RuntimeZip 指定的 python-3.12.x-embed-amd64.zip 解压，并修好 python312._pth
  2. 用 -PythonExe 的 pip 按 requirements.txt 安装到 core\site-packages（--target）
  3. 用 core\runtime\python.exe 生成 config\app.json（版本号取自 ui\version.py）

.PARAMETER PythonExe
带 pip 的 Python 3.12 x64 解释器，默认 PATH 里的 python。

.PARAMETER RuntimeZip
可选。core\runtime 缺失时用来解压的官方 embeddable 包：
  https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip

.PARAMETER SkipInstall
只做第 1、3 步（检查运行时 + 生成 app.json），不跑 pip。

.EXAMPLE
pwsh -File scripts\build_env.ps1 -PythonExe "C:\Python312\python.exe"
#>
param(
    [string]$PythonExe = "python",
    [string]$RuntimeZip = "",
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $ProjectDir "core\runtime"
$SiteDir    = Join-Path $ProjectDir "core\site-packages"
$RuntimePy  = Join-Path $RuntimeDir "python.exe"
$RunnerPy   = Join-Path $RuntimeDir "pythonw.exe"
$EmbeddedPy = Join-Path $ProjectDir "core\runtime\python.exe"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# ---------- 1. core\runtime ----------
Write-Step "检查嵌入式 Python 运行时：$RuntimeDir"
if (-not (Test-Path -LiteralPath $RuntimePy) -or -not (Test-Path -LiteralPath $RunnerPy)) {
    if (-not $RuntimeZip) {
        Write-Host "缺少 core\runtime\python.exe / pythonw.exe。" -ForegroundColor Red
        Write-Host "请从 https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip 下载后执行："
        Write-Host "  pwsh -File scripts\build_env.ps1 -RuntimeZip <zip 路径>"
        exit 1
    }
    if (-not (Test-Path -LiteralPath $RuntimeZip)) { throw "找不到 -RuntimeZip 指定的文件：$RuntimeZip" }
    Write-Step "解压嵌入式 Python：$RuntimeZip"
    New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
    Expand-Archive -LiteralPath $RuntimeZip -DestinationPath $RuntimeDir -Force
    $pth = Join-Path $RuntimeDir "python312._pth"
    if (Test-Path -LiteralPath $pth) {
        @("python312.zip", ".", "..\site-packages", "import site") | Set-Content -LiteralPath $pth -Encoding ascii
    }
} else {
    Write-Host "已存在，跳过。"
}

if (-not (Test-Path -LiteralPath $SiteDir)) { New-Item -ItemType Directory -Force -Path $SiteDir | Out-Null }

# ---------- 2. core\site-packages ----------
if ($SkipInstall) {
    Write-Host "已指定 -SkipInstall，跳过 pip 安装。"
} else {
    Write-Step "用 $PythonExe 按 requirements.txt 安装依赖到 $SiteDir"
    & $PythonExe -c "import sys; print(sys.version); assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32, '需要 64 位 Python 3.12'"
    if ($LASTEXITCODE -ne 0) { throw "构建机 Python 不是 64 位 3.12，或解释器不可用：$PythonExe" }

    $lockFile = Join-Path $ProjectDir "requirements.txt"
    & $PythonExe -m pip install --upgrade --no-compile --target $SiteDir -r $lockFile
    if ($LASTEXITCODE -ne 0) { throw "pip install 失败（退出码 $LASTEXITCODE）" }

    # 嵌入式运行时的 ._pth 不通 pythonw 的 __pycache__ 写入，这里清掉 pip 留下的 *.dist-info 之外的缓存目录也无妨；
    # 仅提示检查结果
    $pins = (Get-Content -LiteralPath $lockFile | Where-Object { $_ -match '^[A-Za-z0-9]' }).Count
    Write-Host "requirements.txt 共 $pins 个锁定包，已安装到 $SiteDir"
}

# ---------- 2.5 本地补丁版 pdf2zh（requirements 不含，必须从 vendor 同步）----------
$VendorPkg = Join-Path $ProjectDir "vendor\pdf2zh"
if (-not (Test-Path -LiteralPath $VendorPkg)) {
    throw "缺少 vendor\pdf2zh：本地补丁版 pdf2zh 必须随仓库提交并同步到 core\site-packages"
}
Write-Step "同步本地补丁版 pdf2zh 到 $SiteDir"
$DestPkg = Join-Path $SiteDir "pdf2zh"
if (Test-Path -LiteralPath $DestPkg) { Remove-Item -LiteralPath $DestPkg -Recurse -Force }
Copy-Item -LiteralPath $VendorPkg -Destination $DestPkg -Recurse -Force
& $EmbeddedPy -c "import pdf2zh.high_level, pdf2zh.translator, pdf2zh.net_policy; print('pdf2zh import ok')"
if ($LASTEXITCODE -ne 0) { throw "本地补丁版 pdf2zh 导入冒烟失败" }

# ---------- 3. config\app.json ----------
Write-Step "生成 config\app.json"
$gen = Join-Path $ProjectDir "scripts\gen_app_json.py"
if (-not (Test-Path -LiteralPath $EmbeddedPy)) { throw "缺少 $EmbeddedPy，无法生成 app.json" }
& $EmbeddedPy $gen
if ($LASTEXITCODE -ne 0) { throw "gen_app_json.py 失败" }

Write-Host "完成。" -ForegroundColor Green