[CmdletBinding()]
param(
    [switch]$Rotate
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$demoDir = Join-Path $root '.demo'
$emqxDir = Join-Path $demoDir 'emqx'
$envPath = Join-Path $demoDir 'seasight.env'
$bootstrapPath = Join-Path $emqxDir 'bootstrap.csv'

function New-RandomBase64Url([int]$ByteCount) {
    $bytes = [byte[]]::new($ByteCount)
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    } finally {
        $rng.Dispose()
    }
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Get-Sha256Hex([string]$Value) {
    $sha256 = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Value)
        $hash = $sha256.ComputeHash($bytes)
    } finally {
        $sha256.Dispose()
    }
    return ([BitConverter]::ToString($hash)).Replace('-', '').ToLowerInvariant()
}

function Get-EnvValue([string]$Path, [string]$Key) {
    foreach ($line in [System.IO.File]::ReadAllLines($Path)) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith('#')) {
            continue
        }
        $separator = $trimmed.IndexOf('=')
        if ($separator -lt 1) {
            continue
        }
        if ($trimmed.Substring(0, $separator).Trim() -eq $Key) {
            return $trimmed.Substring($separator + 1).Trim()
        }
    }
    return $null
}

function Write-EmqxBootstrap([string]$Path, [hashtable]$Passwords) {
    $lines = [System.Collections.Generic.List[string]]::new()
    $lines.Add('mqtt_user,user_id,password_hash,salt,is_superuser')
    foreach ($entry in @(
        @{ Name = 'seasight'; Password = $Passwords.Viewer },
        @{ Name = 'backend_service'; Password = $Passwords.Backend },
        @{ Name = 'edge_device'; Password = $Passwords.Edge },
        @{ Name = 'dashboard_viewer'; Password = $Passwords.Viewer },
        @{ Name = 'robot_device'; Password = $Passwords.Robot }
    )) {
        $hash = Get-Sha256Hex $entry.Password
        $lines.Add("mqtt_user,$($entry.Name),$hash,,false")
    }
    $lines.AddRange([string[]]@(
        'mqtt_acl,backend_service,allow,subscribe,marine/+/+/event',
        'mqtt_acl,backend_service,allow,subscribe,marine/+/+/telemetry',
        'mqtt_acl,backend_service,allow,subscribe,marine/+/+/status',
        'mqtt_acl,backend_service,allow,subscribe,robot/+/cmd/ack',
        'mqtt_acl,backend_service,allow,subscribe,robot/+/task/progress',
        'mqtt_acl,backend_service,allow,publish,robot/+/task',
        'mqtt_acl,backend_service,allow,publish,robot/+/cmd',
        'mqtt_acl,backend_service,allow,publish,marine/+/backend-+/status',
        'mqtt_acl,edge_device,allow,publish,marine/+/+/event',
        'mqtt_acl,edge_device,allow,publish,marine/+/+/telemetry',
        'mqtt_acl,edge_device,allow,publish,marine/+/+/status',
        'mqtt_acl,edge_device,allow,subscribe,robot/+/task',
        'mqtt_acl,edge_device,allow,subscribe,robot/+/cmd',
        'mqtt_acl,robot_device,allow,subscribe,robot/+/task',
        'mqtt_acl,robot_device,allow,subscribe,robot/+/cmd',
        'mqtt_acl,robot_device,allow,publish,robot/+/cmd/ack',
        'mqtt_acl,robot_device,allow,publish,robot/+/task/progress',
        'mqtt_acl,robot_device,allow,publish,marine/+/+/telemetry',
        'mqtt_acl,robot_device,allow,publish,marine/+/+/status',
        'mqtt_acl,dashboard_viewer,allow,subscribe,marine/+/+/status',
        'mqtt_acl,dashboard_viewer,allow,subscribe,marine/+/+/telemetry',
        'mqtt_acl,dashboard_viewer,allow,subscribe,robot/+/task/progress',
        'mqtt_acl,edge_device,deny,all,#',
        'mqtt_acl,dashboard_viewer,deny,all,#',
        'mqtt_acl,robot_device,deny,all,#'
    ))
    [System.IO.File]::WriteAllLines($Path, $lines, [System.Text.UTF8Encoding]::new($false))
}

if ((Test-Path -LiteralPath $envPath -PathType Leaf) -and -not $Rotate) {
    if (-not (Test-Path -LiteralPath $bootstrapPath -PathType Leaf)) {
        $mqttPassword = Get-EnvValue $envPath 'MQTT_PASSWORD'
        if (-not $mqttPassword) {
            throw "Demo environment exists but MQTT_PASSWORD is missing. Run scripts/demo-env.ps1 -Rotate."
        }
        $edgePassword = Get-EnvValue $envPath 'MQTT_EDGE_PASSWORD'
        $robotPassword = Get-EnvValue $envPath 'MQTT_ROBOT_PASSWORD'
        $viewerPassword = Get-EnvValue $envPath 'MQTT_VIEWER_PASSWORD'
        if (-not ($edgePassword -and $robotPassword -and $viewerPassword)) {
            throw "Demo MQTT device credentials are incomplete. Run scripts/demo-env.ps1 -Rotate."
        }
        New-Item -ItemType Directory -Force -Path $emqxDir | Out-Null
        Write-EmqxBootstrap $bootstrapPath @{
            Backend = $mqttPassword
            Edge = $edgePassword
            Robot = $robotPassword
            Viewer = $viewerPassword
        }
    }
    Write-Host "Reusing generated demonstration credentials: .demo/seasight.env"
    exit 0
}

New-Item -ItemType Directory -Force -Path $emqxDir | Out-Null

$secrets = @{
    Backend = New-RandomBase64Url 32
    Edge = New-RandomBase64Url 32
    Robot = New-RandomBase64Url 32
    Viewer = New-RandomBase64Url 32
}

$envContent = @"
# Generated by scripts/demo-env.ps1. Never commit this file.
# Rotate with: .\scripts\demo-up.ps1 -RotateSecrets
APP_ENV=production
DEBUG=false
SECRET_KEY=$(New-RandomBase64Url 48)
ACCESS_TOKEN_EXPIRE_MINUTES=1440

POSTGRES_DB=seasight
POSTGRES_USER=seasight
POSTGRES_PASSWORD=$(New-RandomBase64Url 32)

REDIS_PASSWORD=$(New-RandomBase64Url 32)

MQTT_USERNAME=backend_service
MQTT_PASSWORD=$($secrets.Backend)
MQTT_EDGE_PASSWORD=$($secrets.Edge)
MQTT_ROBOT_PASSWORD=$($secrets.Robot)
MQTT_VIEWER_PASSWORD=$($secrets.Viewer)
MQTT_DASHBOARD_USER=admin
MQTT_DASHBOARD_PASSWORD=$(New-RandomBase64Url 32)
MQTT_CLIENT_ID=seasight-backend-demo
MQTT_TOPIC_PREFIX=marine

MINIO_ACCESS_KEY=oceanus_$(New-RandomBase64Url 18)
MINIO_SECRET_KEY=$(New-RandomBase64Url 32)
MINIO_BUCKET_EVENTS=events

CORS_ORIGINS=http://127.0.0.1:8088,http://localhost:8088
AI_ALLOW_STUB=false
AI_MODEL_VERSION=det_v0.1.0
KNOWLEDGE_LLM_ENABLED=false
KNOWLEDGE_LLM_API_KEY=
AGENT_REQUIRE_APPROVAL_FOR_WRITE=true
"@

[System.IO.File]::WriteAllText($envPath, $envContent, [System.Text.UTF8Encoding]::new($false))
Write-EmqxBootstrap $bootstrapPath $secrets

Write-Host "Generated isolated demonstration credentials: .demo/seasight.env"
Write-Host "Generated EMQX bootstrap data: .demo/emqx/bootstrap.csv"
Write-Host "No secret value was printed."
