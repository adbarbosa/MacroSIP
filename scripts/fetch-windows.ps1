# SPDX-License-Identifier: GPL-3.0-only
[CmdletBinding()]
param([string]$Source)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Fetch = Join-Path $Root 'scripts/fetch-pj.py'
$FetchArgs = @($Fetch)
if ($Source) { $FetchArgs += @('--source', $Source) }
& python @FetchArgs
if ($LASTEXITCODE -ne 0) { throw "Falhou a verificacao do checkout PJPROJECT ($LASTEXITCODE)." }
