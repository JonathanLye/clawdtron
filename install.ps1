#Requires -Version 7.0
<#
.SYNOPSIS
  Install the clawdtron shader into Windows Terminal (or take it out again).

.DESCRIPTION
  Copies the shader (and its image) next to Windows Terminal's settings.json and points
  profiles.defaults at it, so every profile gets it. settings.json is backed up first.

  Files are copied under a name that includes a hash of their contents. Windows Terminal
  caches shaders by file name, so this is what makes an update actually show up.

.PARAMETER Lite
  Install shaders/crt-lite.hlsl: just the curved glass and scanlines, no bezel or chin.

.PARAMETER Remove
  Remove the shader settings, the toggle key and the copied files. The backup stays.

.PARAMETER SettingsPath
  Path to settings.json. By default the script looks for Windows Terminal (Store),
  Windows Terminal Preview, and the unpackaged/portable install, in that order.

.EXAMPLE
  pwsh -File .\install.ps1
  pwsh -File .\install.ps1 -Lite
  pwsh -File .\install.ps1 -Remove
#>
[CmdletBinding()]
param(
    [switch]$Lite,
    [switch]$Remove,
    [string]$SettingsPath
)

$ErrorActionPreference = 'Stop'
$ToggleId = 'User.clawdtron.toggleShader'
$ToggleKeys = 'shift+f10'

function Find-Settings {
    $candidates = @(
        "$env:LOCALAPPDATA\Packages\Microsoft.WindowsTerminal_8wekyb3d8bbwe\LocalState\settings.json",
        "$env:LOCALAPPDATA\Packages\Microsoft.WindowsTerminalPreview_8wekyb3d8bbwe\LocalState\settings.json",
        "$env:LOCALAPPDATA\Microsoft\Windows Terminal\settings.json"
    )
    $found = @($candidates | Where-Object { Test-Path -LiteralPath $_ })
    if ($found.Count -eq 0) { throw "Couldn't find Windows Terminal's settings.json. Pass -SettingsPath." }
    if ($found.Count -gt 1) {
        Write-Host "Found more than one settings.json; using the first. Pass -SettingsPath to pick another:"
        $found | ForEach-Object { Write-Host "  $_" }
    }
    return $found[0]
}

function Get-ShortHash([string]$Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.Substring(0, 8).ToLowerInvariant()
}

if (-not $SettingsPath) { $SettingsPath = Find-Settings }
$SettingsPath = (Resolve-Path -LiteralPath $SettingsPath).Path
$TargetDir = Split-Path -Parent $SettingsPath
$Repo = $PSScriptRoot

# Windows Terminal allows // comments in settings.json; PowerShell 7 reads them, but they
# won't survive the rewrite. The backup keeps the original.
$raw = Get-Content -LiteralPath $SettingsPath -Raw -Encoding utf8
$settings = $raw | ConvertFrom-Json -AsHashtable -Depth 64
$backup = "$SettingsPath.bak-clawdtron-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
Copy-Item -LiteralPath $SettingsPath -Destination $backup
if ($raw -match '(?m)^\s*//') { Write-Host "Note: comments in settings.json are dropped; the original is in the backup." }

# Old-style settings have "profiles": [ ... ] with no defaults block.
if ($settings['profiles'] -is [System.Collections.IList]) {
    $settings['profiles'] = [ordered]@{ defaults = [ordered]@{}; list = $settings['profiles'] }
}
if (-not $settings['profiles']) { $settings['profiles'] = [ordered]@{} }
if (-not $settings['profiles']['defaults']) { $settings['profiles']['defaults'] = [ordered]@{} }
$defaults = $settings['profiles']['defaults']

# Clear out whatever an earlier run left behind.
$defaults.Remove('experimental.pixelShaderPath')
$defaults.Remove('experimental.pixelShaderImagePath')
Get-ChildItem -LiteralPath $TargetDir -Filter 'clawdtron-*' -File |
    Where-Object { $_.Name -match '^clawdtron-.*\.(hlsl|png)$' } |
    Remove-Item
if ($settings['actions']) {
    $settings['actions'] = @($settings['actions'] | Where-Object { $_['id'] -ne $ToggleId })
}
if ($settings['keybindings']) {
    $settings['keybindings'] = @($settings['keybindings'] | Where-Object { $_['id'] -ne $ToggleId })
}

if (-not $Remove) {
    $shaderSrc = Join-Path $Repo ($(if ($Lite) { 'shaders\crt-lite.hlsl' } else { 'shaders\clawdtron.hlsl' }))
    $shaderDst = Join-Path $TargetDir ("clawdtron-{0}-{1}.hlsl" -f $(if ($Lite) { 'lite' } else { 'full' }), (Get-ShortHash $shaderSrc))
    Copy-Item -LiteralPath $shaderSrc -Destination $shaderDst
    $defaults['experimental.pixelShaderPath'] = $shaderDst

    if (-not $Lite) {
        $atlasSrc = Join-Path $Repo 'shaders\clawdtron-atlas.png'
        $atlasDst = Join-Path $TargetDir ("clawdtron-atlas-{0}.png" -f (Get-ShortHash $atlasSrc))
        Copy-Item -LiteralPath $atlasSrc -Destination $atlasDst
        $defaults['experimental.pixelShaderImagePath'] = $atlasDst
    }

    # A key to switch the effect off and on, unless one already exists.
    $hasToggle = @($settings['actions'] | Where-Object { $_ -and $_['command'] -eq 'toggleShaderEffects' }).Count -gt 0
    $keyTaken = @($settings['keybindings'] | Where-Object { $_ -and $_['keys'] -eq $ToggleKeys }).Count -gt 0
    if (-not $hasToggle -and -not $keyTaken) {
        $settings['actions'] = @($settings['actions'] | Where-Object { $_ }) + [ordered]@{ command = 'toggleShaderEffects'; id = $ToggleId }
        $settings['keybindings'] = @($settings['keybindings'] | Where-Object { $_ }) + [ordered]@{ id = $ToggleId; keys = $ToggleKeys }
        $toggleNote = "Toggle the effect with Shift+F10."
    } elseif ($hasToggle) {
        $toggleNote = "You already have a toggleShaderEffects action; use its key to switch the effect."
    } else {
        $toggleNote = "Shift+F10 is taken, so no toggle key was added (add a toggleShaderEffects action yourself)."
    }

    if ($defaults['padding'] -notin @('0', 0) -or $defaults['scrollbarState'] -ne 'hidden') {
        Write-Host 'Tip: set "padding": "0" and "scrollbarState": "hidden" in profiles.defaults, or a strip of plain background shows around the case.'
    }

    # A profile with its own pixelShaderPath wins over defaults.
    $own = @($settings['profiles']['list'] | Where-Object { $_ -and $_.Contains('experimental.pixelShaderPath') })
    foreach ($p in $own) { Write-Host "Note: profile '$($p['name'])' sets its own pixelShaderPath, so it won't show clawdtron." }
}

$json = $settings | ConvertTo-Json -Depth 64
Set-Content -LiteralPath $SettingsPath -Value $json -Encoding utf8NoBOM

if ($Remove) {
    Write-Host "Removed clawdtron from $SettingsPath"
} else {
    Write-Host "Installed $(Split-Path -Leaf $shaderDst) into $TargetDir"
    Write-Host $toggleNote
}
Write-Host "Backup: $backup"
