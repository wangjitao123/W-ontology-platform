<#
一键停止元枢全栈（原生版，不再依赖 Docker）。

## 为什么要自己写，不用自带的 stop.bat

自带 stop.bat 是这样的：

    taskkill /FI "WINDOWTITLE eq Ontology-Backend*" /F

它按**窗口标题**杀进程。但后台启动的进程没有窗口标题，所以它杀不掉
——表现为"停了但端口还占着，再启动就报端口被占用"。

这里改成按**端口 + 命令行特征**匹配，不管怎么启动的都能停。

## 用法

    powershell -ExecutionPolicy Bypass -File stop-all.ps1
    powershell -ExecutionPolicy Bypass -File stop-all.ps1 -KeepPostgres   # 保留数据库
#>
param(
    [switch]$KeepPostgres
)

$OutputEncoding = [System.Text.Encoding]::UTF8
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
$ErrorActionPreference = 'Continue'

$pgBin = "D:\pythonWorkSpace\pg\pgsql\bin"
$pgData = "D:\pythonWorkSpace\pg\data"

function Say($msg) { Write-Host $msg }

# ── 前端 ────────────────────────────────────────────────
Say "[1/4] 前端（vite）"
$n = 0
Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
    Where-Object { $_.CommandLine -like '*vite*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }
Say "      停了 $n 个进程"

# ── 后端 ────────────────────────────────────────────────
Say "[2/4] 后端（uvicorn）"
$n = 0
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*uvicorn*app.main*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }
Say "      停了 $n 个进程"

# ── Cube ────────────────────────────────────────────────
Say "[3/4] Cube"
$n = 0
Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
    Where-Object { $_.CommandLine -like '*cubejs-backend*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }
Say "      停了 $n 个进程"

# ── Postgres ────────────────────────────────────────────
if ($KeepPostgres) {
    Say "[4/4] Postgres（-KeepPostgres，跳过）"
} else {
    Say "[4/4] Postgres"
    # 用 pg_ctl 优雅停止：它会等事务结束再退，比直接 kill 安全
    if (Test-Path "$pgBin\pg_ctl.exe") {
        & "$pgBin\pg_ctl.exe" -D $pgData -m fast stop 2>&1 | ForEach-Object { Say "      $_" }
    } else {
        Say "      找不到 pg_ctl，直接结束进程"
        Get-Process postgres -ErrorAction SilentlyContinue |
            ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
    }
}

# ── 确认端口 ────────────────────────────────────────────
Start-Sleep -Seconds 3
Say ""
Say "================ 端口检查 ================"
$left = 0
foreach ($p in @(5179, 8001, 4000, 5432)) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { Say "  :$p 仍在监听（PID=$($c.OwningProcess)）"; $left++ }
    else { Say "  :$p 已释放" }
}
Say "=========================================="
if ($left -gt 0) { Say "  还有 $left 个端口被占用，可能被别的程序占着" }
else { Say "  全部停止" }

Say ""
Say "数据文件没动：backend\ontology.db、D:\pythonWorkSpace\pg\data、cube 模型 yml 都还在。"
