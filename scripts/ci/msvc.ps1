# SPDX-License-Identifier: GPL-3.0-only
# Cada passo pwsh do Actions começa num processo novo.
$ErrorActionPreference = 'Stop'
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$installation = & $vswhere -latest -products '*' -version '[17.0,18.0)' `
    -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $installation) {
    throw 'Visual Studio 2022 com as ferramentas C++ x64 em falta.'
}
$launch = Join-Path $installation 'Common7/Tools/Launch-VsDevShell.ps1'
& $launch -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
if ($env:VSCMD_ARG_TGT_ARCH -notin @('x64', 'amd64') -or -not $env:WindowsSDKVersion) {
    throw 'Developer PowerShell x64 com Windows SDK em falta.'
}
$cl = Get-Command cl.exe -CommandType Application
$dumpbin = Get-Command dumpbin.exe -CommandType Application
Write-Host "Windows $([Environment]::OSVersion.Version), MSVC $env:VCToolsVersion, SDK $env:WindowsSDKVersion"
Write-Host "$($cl.Path) ($($cl.FileVersionInfo.ProductVersion))"
Write-Host $dumpbin.Path
