# SPDX-License-Identifier: GPL-3.0-only
[CmdletBinding(DefaultParameterSetName='Source')]
param(
    [Parameter(ParameterSetName='Source')][string]$Source,
    [Parameter(Mandatory, ParameterSetName='Prefix')][string]$UsePrefix
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitProcess) {
    throw 'Abra a Developer PowerShell x64 do Visual Studio 2022 no Windows x64.'
}
$RustInfo = & rustc -vV
if ($LASTEXITCODE -ne 0 -or $RustInfo -notcontains 'host: x86_64-pc-windows-msvc') {
    throw 'Selecione Rust stable para x86_64-pc-windows-msvc.'
}
# Resolve paths given by the caller before entering the project directory.
if ($Source) { $Source = (Resolve-Path -LiteralPath $Source).Path }
if ($UsePrefix) { $UsePrefix = (Resolve-Path -LiteralPath $UsePrefix).Path }
$PreviousPrefix = $env:MACROSIP_PJ_PREFIX
Push-Location -LiteralPath $Root
try {
    if ($UsePrefix) {
        $env:MACROSIP_PJ_PREFIX = $UsePrefix
    } else {
        $env:MACROSIP_PJ_PREFIX = Join-Path $Root '.build/pj-install'
        $BuildArgs = @('cmake/build-pj.py', '--prefix', $env:MACROSIP_PJ_PREFIX)
        if ($Source) { $BuildArgs += @('--source', $Source) }
        & python @BuildArgs
        if ($LASTEXITCODE -ne 0) { throw "Falha na compilacao nativa PJ ($LASTEXITCODE)." }
    }
    & cargo build --locked --release -p macrosip-cli
    if ($LASTEXITCODE -ne 0) { throw "Falha na compilacao Rust/MSVC ($LASTEXITCODE)." }
} finally {
    $env:MACROSIP_PJ_PREFIX = $PreviousPrefix
    Pop-Location
}
