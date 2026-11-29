param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('demo', 'discover', 'sync', 'boards', 'web', 'mcp')]
    [string]$Mode,

    [Parameter(Mandatory = $true)]
    [string]$DataDir,

    [string]$RepoDir = '',
    [string]$PythonExe = '',
    [string]$NodeExe = '',
    [string]$WechatDir = '',
    [string]$Chat = '',
    [string]$Timezone = 'Asia/Shanghai',
    [string]$Out = '',
    [int]$Port = 8765,
    [switch]$AllowAllChats,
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
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }
    foreach ($c in $candidates) {
        if (-not $c -or -not (Test-Path $c)) { continue }
        & $c -c "import cryptography, zstandard, zoneinfo" 2>$null
        if ($LASTEXITCODE -eq 0) { return $c }
    }
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    if ($cmd) { return $cmd.Source }
    throw 'Python 3.10+ not found. Pass -PythonExe <path-to-python.exe>.'
}

function Resolve-Node {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path $Explicit)) { return $Explicit }
    $cmd = Get-Command node -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @('C:\Program Files\nodejs\node.exe', 'D:\nodejs\node.exe', 'E:\nodejs\node.exe')) {
        if (Test-Path $p) { return $p }
    }
    throw 'Node.js 18+ not found. Pass -NodeExe <path-to-node.exe>.'
}

function Resolve-WechatDir {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path $Explicit)) { return (Resolve-Path $Explicit).Path }
    if ($env:WBOT_WECHAT_DIR -and (Test-Path $env:WBOT_WECHAT_DIR)) { return $env:WBOT_WECHAT_DIR }
    $iniDir = Join-Path $env:APPDATA 'Tencent\xwechat\config'
    if (Test-Path $iniDir) {
        $iniFiles = Get-ChildItem -Path $iniDir -Filter '*.ini' -ErrorAction SilentlyContinue
        foreach ($f in $iniFiles) {
            $txt = Get-Content $f.FullName -Raw -ErrorAction SilentlyContinue
            if ($txt -match '([A-Za-z]:\\[^\r\n]+?xwechat_files)') {
                if (Test-Path $matches[1]) { return $matches[1] }
            }
        }
    }
    $defaultDoc = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'xwechat_files'
    if (Test-Path $defaultDoc) { return $defaultDoc }
    return ''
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
    'discover' {
        $wdir = Resolve-WechatDir -Explicit $WechatDir
        if (-not $wdir) { throw 'WeChat xwechat_files directory not found. Pass -WechatDir.' }
        $env:WBOT_WECHAT_DIR = $wdir
        $code = @"
import sys, json
sys.path.insert(0, r'$repo')
from wechat_source import list_wechat_chats
res = list_wechat_chats()
print(json.dumps(res, ensure_ascii=False, indent=2))
"@
        $code | & $py -B -
    }
    'sync' {
        if (-not $Chat) { throw '-Chat is required in sync mode.' }
        $wdir = Resolve-WechatDir -Explicit $WechatDir
        if (-not $wdir) { throw 'WeChat xwechat_files directory not found. Pass -WechatDir.' }
        $env:WBOT_WECHAT_DIR = $wdir
        $env:WBOT_GROUP = $Chat
        if ($AllowAllChats) { $env:WBOT_ALLOW_ANY_CHAT = '1' }
        $code = @"
import sys, json, os
sys.path.insert(0, r'$repo')
from wechat_source import sync_target_chat
res = sync_target_chat(os.environ['WBOT_GROUP'])
print(json.dumps(res, ensure_ascii=False, indent=2))
"@
        $code | & $py -B -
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
        $wdir = Resolve-WechatDir -Explicit $WechatDir
        if ($wdir) { $cliArgs += @('--wechat-dir', $wdir) }
        if ($Chat) { $cliArgs += @('--chat', $Chat) }
        if ($AllowAllChats) { $cliArgs += '--allow-all-chats' }
        if ($Browser) { $cliArgs += '--browser' }
        & $node @cliArgs
    }
    'mcp' {
        $cliArgs = @((Join-Path $repo 'bin\wbot.js'), 'mcp', '--python', $py, '--data-dir', $absData, '--timezone', $Timezone)
        $wdir = Resolve-WechatDir -Explicit $WechatDir
        if ($wdir) { $cliArgs += @('--wechat-dir', $wdir) }
        if ($AllowAllChats) { $cliArgs += '--allow-all-chats' }
        & $node @cliArgs
    }
}
