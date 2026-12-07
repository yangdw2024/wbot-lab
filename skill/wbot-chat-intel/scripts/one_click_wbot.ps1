param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('demo', 'import', 'boards', 'web', 'mcp', 'doctor', 'diagnostics')]
    [string]$Mode,

    [Parameter(Mandatory = $true)]
    [string]$DataDir,

    [string]$RepoDir = '',
    [string]$PythonExe = '',
    [string]$NodeExe = '',
    [string]$InputFile = '',
    [ValidateSet('auto', 'telegram', 'discord', 'slack', 'github', 'markdown')]
    [string]$Adapter = 'auto',
    [string]$Group = '',
    [string]$Chat = '',
    [string]$Timezone = 'Asia/Shanghai',
    [string]$Out = '',
    [int]$Port = 8765,
    [switch]$Anonymize,
    [switch]$Browser
)

$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONDONTWRITEBYTECODE = '1'

function Resolve-RepoDir {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path (Join-Path $Explicit 'bin\wbot.js'))) {
        return (Resolve-Path $Explicit).Path
    }
    $skillRoot = Split-Path -Parent $PSScriptRoot
    $parentCandidate = Split-Path -Parent (Split-Path -Parent $skillRoot)
    if (Test-Path (Join-Path $parentCandidate 'bin\wbot.js')) {
        return (Resolve-Path $parentCandidate).Path
    }
    if (Test-Path (Join-Path (Get-Location).Path 'bin\wbot.js')) {
        return (Get-Location).Path
    }
    throw 'Cannot locate wbot-lab directory. Pass -RepoDir <path-to-wbot-lab>.'
}

function Resolve-Python {
    param([string]$Explicit)
    $candidates = @()
    if ($Explicit) { $candidates += $Explicit }
    if ($env:WBOT_PYTHON) { $candidates += $env:WBOT_PYTHON }
    foreach ($name in @('python', 'python3')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { $candidates += $cmd.Source }
    }
    foreach ($c in $candidates) {
        if (-not $c -or -not (Test-Path $c)) { continue }
        & $c -c "import sys, sqlite3, zoneinfo; assert sys.version_info >= (3, 10)" 2>$null
        if ($LASTEXITCODE -eq 0) { return $c }
    }
    throw 'Python 3.10+ with sqlite3 and zoneinfo not found. Pass -PythonExe <path-to-python>.'
}

function Resolve-Node {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $cmd = Get-Command node -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw 'Node.js 18+ not found in PATH. Pass -NodeExe <path-to-node>.'
}

$repo = Resolve-RepoDir -Explicit $RepoDir
$py = Resolve-Python -Explicit $PythonExe
$node = Resolve-Node -Explicit $NodeExe
$absData = [System.IO.Path]::GetFullPath($DataDir)
New-Item -ItemType Directory -Force -Path $absData | Out-Null
$env:WBOT_DATA_DIR = $absData
$env:WBOT_TIMEZONE = $Timezone

switch ($Mode) {
    'demo' {
        & $py -B (Join-Path $repo 'scripts\generate_mock_data.py') --data-dir $absData
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $cliArgs = @((Join-Path $repo 'bin\wbot.js'), '--python', $py, '--data-dir', $absData, '--timezone', $Timezone, '--port', "$Port")
        if ($Browser) { $cliArgs += '--browser' }
        & $node @cliArgs
    }
    'import' {
        if (-not $InputFile -or -not (Test-Path $InputFile)) {
            throw '-InputFile pointing to an existing export file is required in import mode.'
        }
        $absInput = (Resolve-Path $InputFile).Path
        $env:WBOT_IMPORT_FILE = $absInput
        $env:WBOT_IMPORT_ADAPTER = $Adapter
        $env:WBOT_IMPORT_GROUP = if ($Group) { $Group } elseif ($Chat) { $Chat } else { '' }
        $code = @"
import json, os, sys
from pathlib import Path
sys.path.insert(0, r'$repo')
from adapters import import_via_adapter
from core import connect, import_data

path = Path(os.environ['WBOT_IMPORT_FILE'])
raw = path.read_text(encoding='utf-8-sig')
adapter = os.environ['WBOT_IMPORT_ADAPTER']
group_name = os.environ['WBOT_IMPORT_GROUP']
conn = connect()
try:
    if adapter == 'auto':
        res = import_data(conn, path.name, raw, group_override=group_name)
    else:
        res = import_via_adapter(conn, adapter, raw, group_name=group_name)
    print(json.dumps(res, ensure_ascii=False, indent=2))
finally:
    conn.close()
"@
        $code | & $py -B -
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    'boards' {
        $cliArgs = @((Join-Path $repo 'bin\wbot.js'), 'boards', '--python', $py, '--data-dir', $absData, '--timezone', $Timezone)
        if ($Chat) { $cliArgs += @('--chat', $Chat) }
        if ($Out) { $cliArgs += @('--out', $Out) }
        if ($Anonymize) { $cliArgs += '--anonymize' }
        & $node @cliArgs
    }
    'web' {
        $cliArgs = @((Join-Path $repo 'bin\wbot.js'), '--python', $py, '--data-dir', $absData, '--timezone', $Timezone, '--port', "$Port")
        if ($Chat) { $cliArgs += @('--chat', $Chat) }
        if ($Browser) { $cliArgs += '--browser' }
        & $node @cliArgs
    }
    'mcp' {
        $cliArgs = @((Join-Path $repo 'bin\wbot.js'), 'mcp', '--python', $py, '--data-dir', $absData, '--timezone', $Timezone)
        & $node @cliArgs
    }
    'doctor' {
        & $node (Join-Path $repo 'bin\wbot.js') doctor --python $py --data-dir $absData --timezone $Timezone
    }
    'diagnostics' {
        & $node (Join-Path $repo 'bin\wbot.js') diagnostics --python $py --data-dir $absData --timezone $Timezone
    }
}
