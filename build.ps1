# 一键重新打包
# 用法（在项目根目录）：powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"

Write-Host "==> 检查依赖" -ForegroundColor Cyan
python -m pip install --quiet --upgrade pyinstaller customtkinter pillow requests winotify

$need = @("ffmpeg.exe", "yt-dlp.exe", "DanmakuFactory.exe")
foreach ($f in $need) {
    if (-not (Test-Path -LiteralPath (Join-Path "Bin" $f))) {
        Write-Host "缺少 Bin\$f，见 Bin\README.md" -ForegroundColor Red
        exit 1
    }
}

Write-Host "==> 打包" -ForegroundColor Cyan
python -m PyInstaller "B站缓存合并工具.spec" --noconfirm --clean

if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "==> 完成：dist\B站缓存合并工具.exe" -ForegroundColor Green
