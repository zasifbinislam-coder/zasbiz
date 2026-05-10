# Zasbiz post-install — runs after Inno Setup extracts files.
# Creates the Python venv, installs requirements, registers Claude Code MCP
# server, drops the persona file, creates Start Menu / Desktop shortcuts.

param(
    [string]$InstallDir = $PSScriptRoot
)

$ErrorActionPreference = "Stop"
Set-Location $InstallDir

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "    $msg" -ForegroundColor Yellow }

Write-Step "Checking Python..."
$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) {
    $python = (Get-Command py -ErrorAction SilentlyContinue).Source
}
if (-not $python) {
    Write-Error @"
Python 3.10+ is not installed on this machine.

Please:
  1. Install Python from https://www.python.org/downloads/  (check 'Add to PATH')
     OR run:  winget install -e --id Python.Python.3.12
  2. Re-run this installer
"@
    exit 1
}
Write-Ok "Python found at $python"

Write-Step "Creating Python venv..."
if (-not (Test-Path "$InstallDir\.venv")) {
    & $python -m venv .venv
    if ($LASTEXITCODE -ne 0) { Write-Error "venv creation failed"; exit 1 }
}
$venvPy = "$InstallDir\.venv\Scripts\python.exe"
Write-Ok "venv at $InstallDir\.venv"

Write-Step "Installing Python dependencies (this takes 3-5 minutes)..."
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r "$InstallDir\requirements.txt" --quiet
if ($LASTEXITCODE -ne 0) { Write-Error "pip install failed"; exit 1 }
Write-Ok "deps installed"

Write-Step "Installing Zasbiz persona at ~/.claude/CLAUDE.md..."
$claudeDir = "$env:USERPROFILE\.claude"
if (-not (Test-Path $claudeDir)) { New-Item -ItemType Directory -Path $claudeDir | Out-Null }
$claudeMd = "$claudeDir\CLAUDE.md"
if (-not (Test-Path $claudeMd)) {
    Copy-Item "$InstallDir\CLAUDE.md" $claudeMd
    Write-Ok "installed"
} else {
    Write-Warn "$claudeMd already exists; not overwriting (compare with $InstallDir\CLAUDE.md)"
}

Write-Step "Looking for Claude Code CLI..."
$claudeExe = (Get-Command claude -ErrorAction SilentlyContinue).Source
if (-not $claudeExe) {
    $candidates = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Anthropic.ClaudeCode_*\claude.exe" -ErrorAction SilentlyContinue
    if ($candidates) { $claudeExe = $candidates[0].FullName }
}
if ($claudeExe) {
    Write-Ok "found at $claudeExe"
    Write-Step "Registering zasbiz MCP server..."
    & $claudeExe mcp add --scope user zasbiz $venvPy -- -m zasbiz.mcp_server 2>&1 | Out-Host
    if ($LASTEXITCODE -eq 0) {
        Write-Ok "MCP server registered"
    } else {
        Write-Warn "MCP registration failed; if Claude Code isn't logged in yet, run 'claude' once and then:"
        Write-Warn "  claude mcp add --scope user zasbiz `"$venvPy`" -- -m zasbiz.mcp_server"
    }
} else {
    Write-Warn "Claude Code not found on this machine."
    Write-Warn "Install it: winget install -e --id Anthropic.ClaudeCode"
    Write-Warn "Then run:    claude mcp add --scope user zasbiz `"$venvPy`" -- -m zasbiz.mcp_server"
}

Write-Step "Creating shortcuts..."
$wsh = New-Object -ComObject WScript.Shell
$pythonw = "$InstallDir\.venv\Scripts\pythonw.exe"
$iconPath = "$InstallDir\zasbiz\ui\zasbiz.ico"
if (-not (Test-Path $iconPath)) { $iconPath = "$pythonw,0" }

$desktop = [Environment]::GetFolderPath("Desktop")
$desktopLink = "$desktop\Zasbiz.lnk"
$sc1 = $wsh.CreateShortcut($desktopLink)
$sc1.TargetPath = $pythonw
$sc1.Arguments = "-m zasbiz.ui"
$sc1.WorkingDirectory = $InstallDir
$sc1.IconLocation = $iconPath
$sc1.Description = "Zasbiz - personal AI assistant"
$sc1.Save()
Write-Ok "desktop shortcut: $desktopLink"

$startMenu = [Environment]::GetFolderPath("Programs")
$startLink = "$startMenu\Zasbiz.lnk"
$sc2 = $wsh.CreateShortcut($startLink)
$sc2.TargetPath = $pythonw
$sc2.Arguments = "-m zasbiz.ui"
$sc2.WorkingDirectory = $InstallDir
$sc2.IconLocation = $iconPath
$sc2.Description = "Zasbiz - personal AI assistant"
$sc2.Save()
Write-Ok "start menu shortcut: $startLink"

Write-Step "Registering autonomy daemon (Windows Task Scheduler, at logon)..."
try {
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m zasbiz.autonomy --no-toast" -WorkingDirectory $InstallDir
    $trigger = New-ScheduledTaskTrigger -AtLogon -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -Hidden -ExecutionTimeLimit ([TimeSpan]::Zero)
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName "ZasbizAutonomy" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "Zasbiz autonomy daemon" -Force | Out-Null
    Write-Ok "task 'ZasbizAutonomy' registered (will start on next logon)"
} catch {
    Write-Warn "could not register Task Scheduler entry: $_"
}

Write-Host ""
Write-Host "================================================================" -ForegroundColor Green
Write-Host " ZASBIZ INSTALLED" -ForegroundColor Green
Write-Host "================================================================" -ForegroundColor Green
Write-Host ""
Write-Host "Launch options:" -ForegroundColor White
Write-Host "  - Double-click 'Zasbiz' on your desktop"
Write-Host "  - Search 'Zasbiz' in Start Menu"
Write-Host "  - Run from CLI: $pythonw -m zasbiz.ui"
Write-Host ""
Write-Host "If Claude Code isn't logged in yet:" -ForegroundColor White
Write-Host "  1. Run 'claude' from any terminal"
Write-Host "  2. Sign in with your Max-plan account"
Write-Host "  3. Verify: claude mcp list   (should show 'zasbiz - Connected')"
Write-Host ""
