<#
一键启动元枢全栈（原生版，不再依赖 Docker）。

## 为什么改了

Docker Desktop 已被卸载（公司不允许装这类工具），容器跑不了。
但这套东西本来就不需要容器：

    Postgres    → 用免安装版二进制直接跑（D:\pythonWorkSpace\pg）
    Cube        → 本来就是 node 进程
    后端        → 本来就是 python uvicorn
    前端        → 本来就是 vite

所以现在四个服务都是本机进程，没有虚拟机、没有容器。

## 启动顺序（有依赖，不能乱）

    1. Postgres（:5432）  对象索引、对象连线都在这。没起来对象页面就是空的
    2. Cube（:4000）      指标层。没起来指标目录为空、问数走不了指标路径
    3. 后端（:8001）      启动时要拉 Cube 的指标目录
    4. 前端（:5179）      只要后端在就能用

## 数据在哪

    Postgres 数据目录    D:\pythonWorkSpace\pg\data
    平台元数据（SQLite）  backend\ontology.db
    Cube 模型            cube-unified\cube\model\cubes\*.yml

## 注意

Postgres 是"免安装版"，没有注册成 Windows 服务，所以**开机不会自启**。
每次重启机器后都要跑一次这个脚本。想开机自启可以把本脚本的快捷方式
放进 shell:startup 目录。

## 用法

    powershell -ExecutionPolicy Bypass -File start-all.ps1
#>
param(
    [switch]$NoWait
)

$OutputEncoding = [System.Text.Encoding]::UTF8
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
$ErrorActionPreference = 'Continue'

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pgRoot = "D:\pythonWorkSpace\pg"
$pgBin = Join-Path $pgRoot "pgsql\bin"
$pgData = Join-Path $pgRoot "data"

function Say($msg) { Write-Host $msg }

function Wait-Port($port, $timeoutSec = 120) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($c) { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Wait-Http($url, $timeoutSec = 120) {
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

# ── 1. Postgres ──────────────────────────────────────────
Say "[1/4] Postgres（:5432，免安装版）"
$listening = Get-NetTCPConnection -LocalPort 5432 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listening) {
    Say "      已在运行，跳过"
} else {
    if (-not (Test-Path (Join-Path $pgData "PG_VERSION"))) {
        Say "      ✗ 找不到数据目录 $pgData（Postgres 没初始化过）"
        exit 1
    }
    Start-Process -FilePath (Join-Path $pgBin "postgres.exe") `
        -ArgumentList "-D `"$pgData`" -p 5432 -c listen_addresses=127.0.0.1" `
        -RedirectStandardOutput (Join-Path $pgRoot "pg-stdout.log") `
        -RedirectStandardError (Join-Path $pgRoot "pg.log") `
        -WindowStyle Hidden | Out-Null
    if (-not $NoWait) {
        if (Wait-Port 5432 60) { Say "      ✓ 就绪" }
        else { Say "      ✗ 超时，看 $pgRoot\pg.log"; exit 1 }
    }
}

# ── 2. Cube ──────────────────────────────────────────────
Say "[2/4] Cube（指标层，:4000）"
$cubeDir = Join-Path $root "cube-unified\cube"
if (-not (Test-Path (Join-Path $cubeDir "node_modules"))) {
    Say "      ✗ cube-unified\cube\node_modules 不存在（Cube 依赖没装）"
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
    -WindowStyle Hidden | Out-Null
if (-not $NoWait) {
    if (Wait-Http "http://127.0.0.1:4000/readyz" 150) { Say "      ✓ 就绪" }
    else { Say "      ✗ 超时，看 cube-err.log" }
}

# ── 3. 后端 ──────────────────────────────────────────────
Say "[3/4] 后端（:8001）"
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
    -WindowStyle Hidden | Out-Null
if (-not $NoWait) {
    if (Wait-Http "http://127.0.0.1:8001/api/health" 150) { Say "      ✓ 就绪" }
    else { Say "      ✗ 超时，看 backend-err.log" }
}

# ── 4. 前端 ──────────────────────────────────────────────
Say "[4/4] 前端（:5179）"
$frontDir = Join-Path $root "frontend"
Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
    Where-Object { $_.CommandLine -like '*vite*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Process -FilePath (Join-Path $frontDir "node_modules\.bin\vite.cmd") `
    -ArgumentList "--port", "5179" `
    -WorkingDirectory $frontDir `
    -RedirectStandardOutput (Join-Path $root "frontend-out.log") `
    -RedirectStandardError (Join-Path $root "frontend-err.log") `
    -WindowStyle Hidden | Out-Null
if (-not $NoWait) {
    if (Wait-Http "http://127.0.0.1:5179/" 90) { Say "      ✓ 就绪" }
    else { Say "      ✗ 超时，看 frontend-err.log" }
}

# ── 汇总 ─────────────────────────────────────────────────
Say ""
Say "================ 启动完成 ================"
Say "  打开：http://127.0.0.1:5179    登录 admin / bonc"
Say "  API 文档：http://127.0.0.1:8001/docs"
Say ""
if (-not $NoWait) {
    try {
        $m = Invoke-RestMethod "http://127.0.0.1:8001/api/v1/metrics/health" -TimeoutSec 30
        Say "  指标层：$($m.cubeCount) cube / $($m.measureCount) 指标"
    } catch { Say "  ! 后端起来了但指标层不通 —— 检查 Cube" }
    try {
        $s = Invoke-RestMethod "http://127.0.0.1:8001/api/v1/studio/index/stats" -TimeoutSec 30
        Say "  对象索引：$($s.totalRows) 条 / $($s.objectTypes.Count) 类"
    } catch { Say "  ! 对象索引不通 —— 检查 Postgres" }
}
Say "=========================================="
