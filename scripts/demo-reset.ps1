[CmdletBinding()]
param(
    [switch]$Force,
    [switch]$Volumes
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$demoEnvPath = Join-Path $root '.demo/seasight.env'
$envFile = if (Test-Path -LiteralPath $demoEnvPath -PathType Leaf) {
    $demoEnvPath
} else {
    Join-Path $root '.env.example'
}

Write-Host "This operation targets only the Compose project 'seasight'."
Write-Host "It will never target 'seasight-prod'."

if (-not $Force) {
    $answer = Read-Host "Type RESET to stop and remove the local seasight demo stack"
    if ($answer -cne 'RESET') {
        Write-Host "Cancelled."
        exit 0
    }
}

$composeArgs = @(
    '--env-file', $envFile,
    '-p', 'seasight',
    '-f', (Join-Path $root 'docker-compose.yml'),
    '-f', (Join-Path $root 'docker-compose.demo.yml'),
    '--profile', 'prod',
    'down',
    '--remove-orphans'
)

if ($Volumes) {
    $composeArgs += '--volumes'
    Write-Host "Persistent volumes for seasight will also be removed."
}

& docker compose @composeArgs
if ($LASTEXITCODE -ne 0) {
    throw "docker compose down failed with exit code $LASTEXITCODE"
}

Write-Host "seasight demonstration stack stopped."
