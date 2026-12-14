# SPDX-License-Identifier: GPL-3.0-only
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateRange(1,2147483647)][int]$ProcessId,
    [ValidateRange(1,3600)][int]$Samples = 1,
    [ValidateRange(50,60000)][int]$IntervalMs = 500
)

$ErrorActionPreference = 'Stop'
$TargetProcess = Get-Process -Id $ProcessId -ErrorAction Stop
if ($TargetProcess.ProcessName -ne 'macrosip-cli') { throw 'O PID deve pertencer a macrosip-cli.' }
$Source = Join-Path $PSScriptRoot 'windows/audio-pid.cpp'
$Build = Join-Path (Split-Path -Parent $PSScriptRoot) '.build/audio-probe'
$Executable = Join-Path $Build 'audio-pid.exe'
$ObjectFile = Join-Path $Build 'audio-pid.obj'
if (-not (Test-Path -LiteralPath $Executable) -or
    (Get-Item -LiteralPath $Source).LastWriteTimeUtc -gt (Get-Item -LiteralPath $Executable).LastWriteTimeUtc) {
    New-Item -ItemType Directory -Force -Path $Build | Out-Null
    & cl.exe /nologo /EHsc /std:c++17 /utf-8 /W4 "/Fo$ObjectFile" "/Fe$Executable" $Source ole32.lib
    if ($LASTEXITCODE -ne 0) { throw "Falha a compilar a sonda no Windows SDK ($LASTEXITCODE)." }
}
for ($i = 0; $i -lt $Samples; $i++) {
    if ($TargetProcess.HasExited) { throw 'A CLI terminou durante a observacao.' }
    Write-Output ([DateTime]::UtcNow.ToString('o'))
    & $Executable $ProcessId
    if ($LASTEXITCODE -ne 0) { throw 'A amostra esta incompleta. Repetir antes de classificar o ensaio.' }
    if ($i + 1 -lt $Samples) { Start-Sleep -Milliseconds $IntervalMs }
}
