# HDU 信息整合 · 后台启动脚本（由任务计划在登录时调用）
# 手动测试：powershell -NoProfile -ExecutionPolicy Bypass -File web\start_hidden.ps1
$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$python = $env:HDU_PYTHON
if (-not $python -or -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $python = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $python) { exit 1 }

$log = Join-Path $root "web\data\server.log"
New-Item -ItemType Directory -Force (Split-Path $log -Parent) | Out-Null
"[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] starting server" | Out-File -Append -Encoding utf8 $log

& $python "web\server.py" --host 127.0.0.1 --port 8088 *>> $log
