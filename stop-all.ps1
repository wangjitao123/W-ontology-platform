<#
一键停止元枢全栈。

## 为什么要自己写，不用自带的 stop.bat

自带 stop.bat 是这样的：

    taskkill /FI "WINDOWTITLE eq Ontology-Backend*" /F

它按**窗口标题**杀进程。但用 Start-Process 后台启动的进程没有窗口标题，
所以它杀不掉——表现为"停了但端口还占着，再启动就报端口被占用"。

这里改成按**端口 + 命令行特征**匹配，不管怎么启动的都能停。

## 用法

    powershell -ExecutionPolicy Bypass -File stop-all.ps1
    powershell -ExecutionPolicy Bypass -File stop-all.ps1 -KeepDocker   # 保留 Docker 和容器
#>
param(
    [switch]$KeepDocker
)

$OutputEncoding = [System.Text.Encoding]::UTF8
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$dockerBin = "C:\Program Files\Docker\Docker\resources\bin"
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

# ── Docker ──────────────────────────────────────────────
if ($KeepDocker) {
    Say "[4/4] 容器（-KeepDocker，跳过）"
} else {
    Say "[4/4] 容器"
    $env:PATH = "$dockerBin;$env:PATH"
    & docker ps 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & docker stop postgres auto-ontology auto-ontology-ingestion-service 2>&1 |
            ForEach-Object { Say "      $_" }
    } else {
        Say "      Docker 守护进程没在跑，容器已经停了"
    }
}

# ── 确认端口 ────────────────────────────────────────────
Start-Sleep -Seconds 3
Say ""
Say "================ 端口检查 ================"
$left = 0
foreach ($p in @(5179, 8001, 4000, 3001, 3002, 5432)) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { Say "  :$p 仍在监听（PID=$($c.OwningProcess)）"; $left++ }
    else { Say "  :$p 已释放" }
}
Say "=========================================="
if ($left -gt 0) { Say "  还有 $left 个端口被占用，可能被别的程序占着" }
else { Say "  全部停止" }

Say ""
Say "数据文件没动：backend\ontology.db、cube-unified\cube\model\cubes\*.yml 都还在。"
