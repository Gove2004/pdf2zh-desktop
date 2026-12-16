# 构建 pdf2zh.exe（项目根目录的轻量启动器 exe）。
# 作用：双击后用安装目录里的 core\runtime\pythonw.exe 启动 _launcher.py（转交命令行参数）。
# 需要：装有 PyInstaller 的 Windows Python 3.11+（-PythonExe 指定，默认用 PATH 里的 python）。
# 用法：pwsh -File scripts\build_launcher_exe.ps1 -PythonExe "D:\python\python\python.exe"
param(
    [string]$PythonExe = "python"
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $PSScriptRoot
$Entry = Join-Path $PSScriptRoot "win_launcher.py"
$Icon = Join-Path $ProjectDir "assets\icon.ico"

$TmpRoot = Join-Path $env:TEMP ("pdf2zh_launcher_build_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$DistDir = Join-Path $TmpRoot "dist"
$WorkDir = Join-Path $TmpRoot "build"
$SpecDir = Join-Path $TmpRoot "spec"
New-Item -ItemType Directory -Force -Path $DistDir, $WorkDir, $SpecDir | Out-Null

try {
    & $PythonExe -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) { throw "指定的 Python 没有安装 PyInstaller：$PythonExe" }

    $argsList = @(
        "--onefile", "--windowed", "--clean", "--noconfirm",
        "--name", "pdf2zh",
        "--distpath", $DistDir,
        "--workpath", $WorkDir,
        "--specpath", $SpecDir,
        "--paths", $ProjectDir
    )
    if (Test-Path -LiteralPath $Icon) { $argsList += @("--icon", $Icon) }
    $argsList += $Entry

    & $PythonExe -m PyInstaller @argsList
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败（退出码 $LASTEXITCODE）" }

    $built = Join-Path $DistDir "pdf2zh.exe"
    if (-not (Test-Path -LiteralPath $built)) { throw "没有生成 pdf2zh.exe" }
    Copy-Item -LiteralPath $built -Destination (Join-Path $ProjectDir "pdf2zh.exe") -Force
    Write-Host "已生成: $(Join-Path $ProjectDir 'pdf2zh.exe')" -ForegroundColor Green
} finally {
    Remove-Item -LiteralPath $TmpRoot -Recurse -Force -ErrorAction SilentlyContinue
}