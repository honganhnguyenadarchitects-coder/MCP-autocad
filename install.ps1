<#
  Cai dat AutoCAD MCP cho Windows.

  - Cai uv (trinh quan ly Python) neu may chua co
  - Tao moi truong Python (.venv) va cai cac thu vien can thiet
  - Them server "autocad" vao Claude Desktop (claude_desktop_config.json), co sao luu file cu
  - In ra lenh de them vao Claude Code (neu ban dung Claude Code)

  Chay:  nhap dup cai-dat.bat   (hoac)   powershell -ExecutionPolicy Bypass -File install.ps1
  Tuy chon:
    -Backend auto|com|file_ipc|ezdxf   (mac dinh auto: AutoCAD day du -> AutoCAD LT -> xuat DXF)
    -SkipClaudeDesktop                 (khong sua cau hinh Claude Desktop)
#>
param(
    [ValidateSet("auto", "com", "file_ipc", "ezdxf")]
    [string]$Backend = "auto",
    [switch]$SkipClaudeDesktop
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Step($text) { Write-Host ""; Write-Host "==> $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "    [OK] $text" -ForegroundColor Green }
function Warn($text) { Write-Host "    [!] $text" -ForegroundColor Yellow }

# 1. uv ---------------------------------------------------------------------
Step "Kiem tra uv (trinh cai Python)"
$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    Write-Host "    Chua co uv, dang cai dat..."
    powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uv) { throw "Khong cai duoc uv. Hay cai thu cong: https://docs.astral.sh/uv/getting-started/installation/" }
}
Ok "uv: $($uv.Source)"

# 2. Python environment ------------------------------------------------------
Step "Cai Python va thu vien (lan dau co the mat vai phut)"
& $uv.Source sync
if ($LASTEXITCODE -ne 0) { throw "uv sync that bai" }
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Khong tim thay $Python" }
Ok "Python: $Python"

# Thu muc trao doi lenh cho AutoCAD LT (File IPC)
if (-not (Test-Path "C:\temp")) { New-Item -ItemType Directory -Path "C:\temp" | Out-Null }

# 3. Kiem tra nhanh ----------------------------------------------------------
Step "Kiem tra server"
& $Python -c "import autocad_mcp.server, autocad_mcp.architecture; print('autocad_mcp OK')"
if ($LASTEXITCODE -ne 0) { throw "Server khong khoi dong duoc" }
$acad = "none"
try {
    $ErrorActionPreference = "Continue"
    $acad = & $Python -c "from autocad_mcp.backends.com_backend import get_autocad_app; a=get_autocad_app(); print(a.Name + ' ' + a.Version if a else 'none')" 2>$null
} catch { $acad = "none" } finally { $ErrorActionPreference = "Stop" }
if ($acad -and $acad -ne "none") { Ok "Dang thay AutoCAD qua COM: $acad" }
else { Warn "Chua thay AutoCAD (ban day du) dang mo. Khong sao: mo AutoCAD truoc khi ra lenh cho Claude." }

# 4. Claude Desktop ----------------------------------------------------------
$serverConfig = [ordered]@{
    command = $Python
    args    = @("-m", "autocad_mcp")
    env     = [ordered]@{ AUTOCAD_MCP_BACKEND = $Backend }
}

if (-not $SkipClaudeDesktop) {
    Step "Them server 'autocad' vao Claude Desktop"
    $candidates = @(Join-Path $env:APPDATA "Claude")
    $storeDirs = Get-ChildItem (Join-Path $env:LOCALAPPDATA "Packages") -Directory -Filter "Claude_*" -ErrorAction SilentlyContinue
    foreach ($d in $storeDirs) { $candidates += (Join-Path $d.FullName "LocalCache\Roaming\Claude") }
    $targets = @($candidates | Where-Object { Test-Path $_ })
    if ($targets.Count -eq 0) { $targets = @($candidates[0]); New-Item -ItemType Directory -Path $targets[0] -Force | Out-Null }

    foreach ($dir in $targets) {
        $cfgPath = Join-Path $dir "claude_desktop_config.json"
        $cfg = [ordered]@{}
        if (Test-Path $cfgPath) {
            $raw = Get-Content $cfgPath -Raw -Encoding UTF8
            Copy-Item $cfgPath "$cfgPath.bak-$(Get-Date -Format yyyyMMddHHmmss)"
            if ($raw.Trim()) {
                $parsed = $raw | ConvertFrom-Json
                foreach ($p in $parsed.PSObject.Properties) { $cfg[$p.Name] = $p.Value }
            }
        }
        $servers = [ordered]@{}
        if ($cfg.Contains("mcpServers") -and $cfg["mcpServers"]) {
            foreach ($p in $cfg["mcpServers"].PSObject.Properties) { $servers[$p.Name] = $p.Value }
        }
        $servers["autocad"] = $serverConfig
        $cfg["mcpServers"] = $servers
        $json = $cfg | ConvertTo-Json -Depth 20
        [System.IO.File]::WriteAllText($cfgPath, $json, (New-Object System.Text.UTF8Encoding $false))
        Ok "Da ghi $cfgPath"
    }
    Warn "Hay THOAT HAN Claude Desktop (chuot phai icon o khay he thong -> Quit) roi mo lai."
}

# 5. Claude Code --------------------------------------------------------------
Step "Neu ban dung Claude Code, chay lenh sau mot lan:"
Write-Host "    claude mcp add autocad -s user -e AUTOCAD_MCP_BACKEND=$Backend -- `"$Python`" -m autocad_mcp" -ForegroundColor White

Write-Host ""
Write-Host "HOAN TAT. Mo AutoCAD + mot ban ve, roi hoi Claude: 'Kiem tra ket noi AutoCAD'." -ForegroundColor Green
