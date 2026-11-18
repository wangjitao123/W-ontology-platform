<#
一键启动元枢全栈。

## 为什么需要这个脚本

机器一重启，四个服务全没了：
    Docker Desktop（守护进程）→ postgres / auto-ontology 容器
    Cube（指标层，node）
    后端（uvicorn）
    前端（vite）

手动起容易漏、容易顺序错。**顺序有依赖，不能乱**：

    Docker 必须先起     Postgres 里存着 7 万个对象实例；Auto-Ontology 是临时分析引擎
    容器全 healthy 后   Cube 才能连 Doris
    Cube 起来后         后端才能拉到指标目录（21 cube / 145 指标）
    后端起来后          前端不需要等，但登录和接口都靠它

Cube 还需要 CUBEJS_DEV_MODE=true（在 cube-unified/cube/.env 里），
否则改 YAML 不会热重载——平台"新建指标"功能会失效。

## 用法

    powershell -ExecutionPolicy Bypass -File start-all.ps1

加 -NoWait 只启动不等待健康检查（不推荐）。
#>
param(
    [switch]$NoWait
)

$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1 默认用 ANSI 输出，中文会乱码。显式设成 UTF-8。
$OutputEncoding = [System.Text.Encoding]::UTF8
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$dockerBin = "C:\Program Files\Docker\Docker\resources\bin"

function Say($msg) { Write-Host $msg }

function Wait-Http($url, $name, $timeoutSec = 120) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $url -TimeoutSec 5 -UseBasicParsing -ErrorAction Stop
            if ($r.StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep -Seconds 2
    }
    return $false
}

# ── 1. Docker ────────────────────────────────────────────
Say "[1/5] Docker Desktop"
$env:PATH = "$dockerBin;$env:PATH"
& docker ps 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    if (-not (Get-Process "Docker Desktop" -ErrorAction SilentlyContinue)) {
        Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe" -ErrorAction SilentlyContinue
    }
    Say "      等待守护进程..."
    $ok = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 5
        & docker ps 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { $ok = $true; break }
    }
    if (-not $ok) { Say "      ✗ Docker 5 分钟内没起来，检查 Docker Desktop"; exit 1 }
}
Say "      ✓ 就绪"

# ── 2. 容器 ──────────────────────────────────────────────
Say "[2/5] 容器（postgres / auto-ontology ×2）"
$containers = @("postgres", "auto-ontology", "auto-ontology-ingestion-service")
$existing = & docker ps -a --format "{{.Names}}"
foreach ($c in $containers) {
    if ($existing -notcontains $c) { Say "      ⚠ 容器 $c 不存在，跳过"; continue }
    & docker start $c 2>&1 | Out-Null
}
if (-not $NoWait) {
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 4
        $ps = & docker ps --format "{{.Names}}`t{{.Status}}"
        $healthy = @($ps | Where-Object { $_ -match '\(healthy\)' }).Count
        if ($healthy -ge 2) { break }
    }
    $ps = & docker ps --format "{{.Names}}`t{{.Status}}"
    $ps | ForEach-Object { Say "      $_" }
}

# ── 3. Cube ──────────────────────────────────────────────
Say "[3/5] Cube（指标层，:4000）"
$cubeDir = Join-Path $root "cube-unified\cube"
if (-not (Test-Path (Join-Path $cubeDir "node_modules"))) {
    Say "      ✗ 找不到 $cubeDir\node_modules（Cube 依赖没装）"
    exit 1
}
Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
    Where-Object { $_.CommandLine -like '*cubejs-backend*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Process -FilePath "C:\Program Files\nodejs\node.exe" `
    -ArgumentList "node_modules\@cubejs-backend\server\bin\server" `
    -WorkingDirectory $cubeDir `
    -RedirectStandardOutput (Join-Path $root "cube-out.log") `
    -RedirectStandardError (Join-Path $root "cube-err.log") `
    -WindowStyle Hidden
if (-not $NoWait) {
    if (Wait-Http "http://127.0.0.1:4000/readyz" "Cube" 120) { Say "      ✓ 就绪" }
    else { Say "      ✗ 超时，看 cube-err.log" }
}

# ── 4. 后端 ──────────────────────────────────────────────
Say "[4/5] 后端（:8001）"
$backendDir = Join-Path $root "backend"
$py = Join-Path $backendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Say "      ✗ 找不到 $py"; exit 1 }
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*uvicorn*app.main*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Process -FilePath $py `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001" `
    -WorkingDirectory $backendDir `
    -RedirectStandardOutput (Join-Path $root "backend-out.log") `
    -RedirectStandardError (Join-Path $root "backend-err.log") `
    -WindowStyle Hidden
if (-not $NoWait) {
    if (Wait-Http "http://127.0.0.1:8001/api/health" "后端" 120) { Say "      ✓ 就绪" }
    else { Say "      ✗ 超时，看 backend-err.log" }
}

# ── 5. 前端 ──────────────────────────────────────────────
Say "[5/5] 前端（:5179）"
$frontDir = Join-Path $root "frontend"
Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
    Where-Object { $_.CommandLine -like '*vite*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Process -FilePath (Join-Path $frontDir "node_modules\.bin\vite.cmd") `
    -ArgumentList "--port", "5179" `
    -WorkingDirectory $frontDir `
    -RedirectStandardOutput (Join-Path $root "frontend-out.log") `
    -RedirectStandardError (Join-Path $root "frontend-err.log") `
    -WindowStyle Hidden
if (-not $NoWait) {
    if (Wait-Http "http://127.0.0.1:5179/" "前端" 60) { Say "      ✓ 就绪" }
    else { Say "      ✗ 超时，看 frontend-err.log" }
}

# ── 汇总 ─────────────────────────────────────────────────
Say ""
Say "================ 启动完成 ================"
Say "  打开：http://127.0.0.1:5179    登录 admin / bonc"
Say "  API 文档：http://127.0.0.1:8001/docs"
Say ""
if (-not $NoWait) {
    $m = $null
    try { $m = Invoke-RestMethod "http://127.0.0.1:8001/api/v1/metrics/health" -TimeoutSec 30 } catch { }
    if ($m) { Say "  指标层：$($m.cubeCount) cube / $($m.measureCount) 指标" }
    else { Say "  ⚠ 后端起来了但指标层不通 —— 检查 Cube 是否在跑" }
}
Say "=========================================="
