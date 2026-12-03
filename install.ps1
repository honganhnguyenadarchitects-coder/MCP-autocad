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
    -SkipClaudeLisp                    (khong cai lenh CLAUDE trong AutoCAD: API key, acaddoc.lsp)
#>
param(
    [ValidateSet("auto", "com", "file_ipc", "ezdxf")]
    [string]$Backend = "auto",
    [switch]$SkipClaudeDesktop,
    [switch]$SkipClaudeLisp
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

# 3b. Lenh CLAUDE trong AutoCAD (lisp-code\claude.lsp) -------------------------
if (-not $SkipClaudeLisp) {
    Step "Lenh CLAUDE trong AutoCAD (goi Claude tu dong lenh)"
    # claude.lsp doc duong dan python.exe tu registry
    $regKey = "HKCU:\Software\AutoCAD-MCP"
    if (-not (Test-Path $regKey)) { New-Item -Path $regKey -Force | Out-Null }
    Set-ItemProperty -Path $regKey -Name "Python" -Value $Python
    Set-ItemProperty -Path $regKey -Name "Root" -Value $Root
    Ok "Da ghi duong dan Python cho claude.lsp"

    # API key -> %USERPROFILE%\.autocad-mcp\claude.json (khong ghi vao file LISP hay ban ve)
    $cfgDir = Join-Path $env:USERPROFILE ".autocad-mcp"
    $cfgFile = Join-Path $cfgDir "claude.json"
    $haveKey = [bool]$env:ANTHROPIC_API_KEY
    if (Test-Path $cfgFile) {
        try { if ((Get-Content $cfgFile -Raw | ConvertFrom-Json).api_key) { $haveKey = $true } } catch {}
    }
    if ($haveKey) {
        Ok "Da co API key"
    } else {
        Write-Host "    Lenh CLAUDE can API key cua Anthropic (tao tai https://console.anthropic.com/settings/keys)."
        Write-Host "    Bo trong va Enter neu muon nhap sau (chay lai cai-dat.bat)."
        $secure = Read-Host "    Dan API key (sk-ant-...)" -AsSecureString
        $key = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
        if ($key) {
            if (-not (Test-Path $cfgDir)) { New-Item -ItemType Directory -Path $cfgDir | Out-Null }
            $cfgObj = [ordered]@{ api_key = $key.Trim(); model = "claude-opus-5-5"; effort = "medium" }
            [System.IO.File]::WriteAllText($cfgFile, ($cfgObj | ConvertTo-Json), (New-Object System.Text.UTF8Encoding $false))
            Ok "Da luu API key vao $cfgFile"
        } else {
            Warn "Chua co API key: lenh CLAUDE se bao loi cho den khi ban nhap key."
        }
    }

    # Tu nap claude.lsp moi khi mo ban ve: them 1 dong vao acaddoc.lsp cua tung ban AutoCAD
    $lsp = (Join-Path $Root "lisp-code\claude.lsp").Replace("\", "/")
    $loadLine = "(if (findfile `"$lsp`") (load `"$lsp`")) ; AutoCAD-MCP CLAUDE"
    $supports = @(Get-ChildItem (Join-Path $env:APPDATA "Autodesk") -Directory -Filter "AutoCAD*" -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -notmatch "LT" } |
        ForEach-Object { Get-ChildItem $_.FullName -Directory -Filter "R*" -ErrorAction SilentlyContinue } |
        ForEach-Object { Get-ChildItem $_.FullName -Directory -ErrorAction SilentlyContinue } |
        ForEach-Object { Join-Path $_.FullName "Support" } |
        Where-Object { Test-Path $_ })
    if ($supports.Count -eq 0) {
        Warn "Khong tim thay thu muc Support cua AutoCAD. Nap claude.lsp bang APPLOAD > Startup Suite (xem HUONG-DAN-CLAUDE-LISP.md)."
    } else {
        $answer = Read-Host "    Tu dong nap lenh CLAUDE moi khi mo AutoCAD? (Y/n)"
        if ($answer -notmatch "^[nN]") {
            foreach ($dir in $supports) {
                $doc = Join-Path $dir "acaddoc.lsp"
                $old = ""
                if (Test-Path $doc) { $old = Get-Content $doc -Raw -Encoding Default }
                if ($old -match "AutoCAD-MCP CLAUDE") { Ok "Da co san trong $doc"; continue }
                if (Test-Path $doc) { Copy-Item $doc "$doc.bak-$(Get-Date -Format yyyyMMddHHmmss)" }
                Add-Content -Path $doc -Value "`r`n$loadLine" -Encoding Default
                Ok "Da them vao $doc"
            }
            Warn "Trong AutoCAD: OPTIONS > Files > Trusted Locations > Add: $Root\lisp-code (de khong bi hoi khi nap)."
        }
    }
}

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
