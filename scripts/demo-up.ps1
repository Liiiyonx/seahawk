[CmdletBinding()]
param(
    [switch]$RequireModel,
    [switch]$RotateSecrets
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $root '.demo/seasight.env'
$envExisted = Test-Path -LiteralPath $envPath -PathType Leaf

if ($RotateSecrets -and $envExisted) {
    & (Join-Path $PSScriptRoot 'demo-reset.ps1') -Force -Volumes
    if ($LASTEXITCODE -ne 0) {
        throw "Could not reset the old demonstration stack before rotating credentials."
    }
}

& (Join-Path $PSScriptRoot 'demo-env.ps1') -Rotate:$RotateSecrets
if ($LASTEXITCODE -ne 0) {
    throw "Could not generate the isolated demonstration environment."
}

if (-not $envExisted) {
    $volumes = @(
        & docker volume ls `
            --filter 'label=com.docker.compose.project=seasight' `
            --format '{{.Name}}'
    )
    if ($volumes.Count -gt 0) {
        Write-Host "Existing seasight volumes use an older credential set; resetting them once."
        & (Join-Path $PSScriptRoot 'demo-reset.ps1') -Force -Volumes
        if ($LASTEXITCODE -ne 0) {
            throw "Could not reset stale demonstration volumes."
        }
    }
}

& (Join-Path $PSScriptRoot 'preflight.ps1') -RequireModel:$RequireModel
if ($LASTEXITCODE -ne 0) {
    throw "Preflight failed. Resolve the reported failures before starting the demo."
}

$composeArgs = @(
    '--env-file', $envPath,
    '-p', 'seasight',
    '-f', (Join-Path $root 'docker-compose.yml'),
    '-f', (Join-Path $root 'docker-compose.demo.yml'),
    '--profile', 'prod',
    'up', '-d', '--build'
)

Write-Host ""
Write-Host "Starting the isolated seasight demonstration stack..."
& docker compose @composeArgs
if ($LASTEXITCODE -ne 0) {
    throw "docker compose up failed with exit code $LASTEXITCODE"
}

Write-Host ""
Write-Host "Demo URL: http://localhost:8088"
Write-Host "Only frontend-prod is published to the host by docker-compose.demo.yml."
Write-Host "Run scripts/demo-smoke.ps1 after the health checks settle."
