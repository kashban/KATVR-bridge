# Registers the KAT OpenXR layer as an implicit layer (applies to all OpenXR games, but only acts
# while bridge.py --backend openxr is running). Needs administrator rights (HKLM).
#   .\install.ps1            register
#   .\install.ps1 -Uninstall remove
param([switch]$Uninstall)
$ErrorActionPreference = 'Stop'

# User-facing messages follow the Windows display language (override: KATBRIDGE_LANG=en|de)
$lang = if ($env:KATBRIDGE_LANG) { $env:KATBRIDGE_LANG } else { (Get-UICulture).TwoLetterISOLanguageName }
$de = $lang -like 'de*'
function Msg([string]$en, [string]$german) { if ($de) { $german } else { $en } }

$key = 'HKLM:\SOFTWARE\Khronos\OpenXR\1\ApiLayers\Implicit'
$manifest = Join-Path $PSScriptRoot 'XR_APILAYER_KATBRIDGE_walk.json'

if ($Uninstall) {
    if ((Get-Item $key -ErrorAction SilentlyContinue).Property -contains $manifest) {
        Remove-ItemProperty -Path $key -Name $manifest
        Write-Host (Msg 'Layer removed.' 'Layer entfernt.')
    } else {
        Write-Host (Msg 'Layer was not registered.' 'Layer war nicht registriert.')
    }
    return
}

$dll = Join-Path $PSScriptRoot 'bin\XR_APILAYER_KATBRIDGE_walk.dll'
if (-not (Test-Path $dll)) {
    throw (Msg "DLL missing: $dll (download it from the GitHub releases or run build.bat)" `
               "DLL fehlt: $dll (aus den GitHub-Releases laden oder build.bat ausführen)")
}
if (-not (Test-Path $key)) { New-Item -Path $key -Force | Out-Null }
# value 0 = enabled (OpenXR loader convention)
New-ItemProperty -Path $key -Name $manifest -PropertyType DWord -Value 0 -Force | Out-Null
Write-Host (Msg "Layer registered: $manifest" "Layer registriert: $manifest")
Write-Host (Msg "Layer log: $env:LOCALAPPDATA\KatBridgeXR\layer-<program>.log" `
                "Log des Layers: $env:LOCALAPPDATA\KatBridgeXR\layer-<Programm>.log")
