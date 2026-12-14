[CmdletBinding()]
param(
    [switch]$RequireModel
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$failures = [System.Collections.Generic.List[string]]::new()
$warnings = [System.Collections.Generic.List[string]]::new()
$envPath = Join-Path $root '.demo/seasight.env'
$mqttBootstrapPath = Join-Path $root '.demo/emqx/bootstrap.csv'

function Add-Failure([string]$Message) {
    $script:failures.Add($Message)
    Write-Host "[FAIL] $Message" -ForegroundColor Red
}

function Add-Warning([string]$Message) {
    $script:warnings.Add($Message)
    Write-Host "[WARN] $Message" -ForegroundColor Yellow
}

function Add-Pass([string]$Message) {
    Write-Host "[PASS] $Message" -ForegroundColor Green
}

Write-Host "Oceanus demonstration preflight"
Write-Host "Project name: seasight"
Write-Host "Root: $root"

try {
    $null = & docker version --format '{{.Server.Version}}'
    if ($LASTEXITCODE -ne 0) {
        throw "docker version exited with $LASTEXITCODE"
    }
    Add-Pass "Docker daemon is reachable"
} catch {
    Add-Failure "Docker daemon is unavailable: $($_.Exception.Message)"
}

try {
    $null = & docker compose version
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose version exited with $LASTEXITCODE"
    }
    Add-Pass "Docker Compose plugin is available"
} catch {
    Add-Failure "Docker Compose plugin is unavailable: $($_.Exception.Message)"
}

$composeArgs = @(
    '--env-file', $envPath,
    '-f', (Join-Path $root 'docker-compose.yml'),
    '-f', (Join-Path $root 'docker-compose.demo.yml'),
    '--profile', 'prod',
    'config',
    '--quiet'
)

try {
    $null = & docker compose @composeArgs
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose config exited with $LASTEXITCODE"
    }
    Add-Pass "Merged demonstration Compose configuration is valid"
} catch {
    Add-Failure "Merged demonstration Compose configuration is invalid: $($_.Exception.Message)"
}

if (Test-Path -LiteralPath $envPath -PathType Leaf) {
    Add-Pass "Generated demonstration environment exists"
} else {
    Add-Failure "Missing .demo/seasight.env. Run scripts/demo-env.ps1 first."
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

function Test-SafeSecret([string]$Value, [string[]]$UnsafeDefaults = @()) {
    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $false
    }
    $normalized = $Value.Trim().ToLowerInvariant()
    return -not ($normalized -match 'change[_-]?me' -or $UnsafeDefaults -contains $normalized)
}

if (Test-Path -LiteralPath $envPath -PathType Leaf) {
    $secretKey = Get-EnvValue $envPath 'SECRET_KEY'
    $postgresPassword = Get-EnvValue $envPath 'POSTGRES_PASSWORD'
    $redisPassword = Get-EnvValue $envPath 'REDIS_PASSWORD'
    $mqttPassword = Get-EnvValue $envPath 'MQTT_PASSWORD'
    $minioAccessKey = Get-EnvValue $envPath 'MINIO_ACCESS_KEY'
    $minioSecretKey = Get-EnvValue $envPath 'MINIO_SECRET_KEY'
    $corsOrigins = Get-EnvValue $envPath 'CORS_ORIGINS'

    if ((Test-SafeSecret $secretKey) -and $secretKey.Length -ge 32) {
        Add-Pass "SECRET_KEY is non-placeholder and long enough"
    } else {
        Add-Failure "SECRET_KEY is empty, placeholder, or shorter than 32 characters"
    }

    foreach ($entry in @(
        @{ Name = 'POSTGRES_PASSWORD'; Value = $postgresPassword; Unsafe = @('seasight') },
        @{ Name = 'REDIS_PASSWORD'; Value = $redisPassword; Unsafe = @('redis') },
        @{ Name = 'MQTT_PASSWORD'; Value = $mqttPassword; Unsafe = @('seasight') },
        @{ Name = 'MINIO_ACCESS_KEY'; Value = $minioAccessKey; Unsafe = @('minioadmin') },
        @{ Name = 'MINIO_SECRET_KEY'; Value = $minioSecretKey; Unsafe = @('minioadmin') }
    )) {
        if (Test-SafeSecret $entry.Value $entry.Unsafe) {
            Add-Pass "$($entry.Name) is non-placeholder"
        } else {
            Add-Failure "$($entry.Name) is empty, placeholder, or a known default"
        }
    }

    if ([string]::IsNullOrWhiteSpace($corsOrigins) -or $corsOrigins.Contains('*')) {
        Add-Failure "CORS_ORIGINS must be explicit and must not contain '*'"
    } else {
        Add-Pass "CORS_ORIGINS is explicit"
    }

    if (Test-Path -LiteralPath $mqttBootstrapPath -PathType Leaf) {
        $sha256 = [System.Security.Cryptography.SHA256]::Create()
        try {
            $hashBytes = $sha256.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($mqttPassword))
        } finally {
            $sha256.Dispose()
        }
        $mqttHash = ([BitConverter]::ToString($hashBytes)).Replace('-', '').ToLowerInvariant()
        $bootstrap = Get-Content -Raw -LiteralPath $mqttBootstrapPath
        if ($bootstrap -match "(?m)^mqtt_user,backend_service,$mqttHash,,false\r?$") {
            Add-Pass "EMQX bootstrap hash matches MQTT_PASSWORD"
        } else {
            Add-Failure "EMQX bootstrap hash does not match MQTT_PASSWORD"
        }
    } else {
        Add-Failure "Missing generated EMQX bootstrap: .demo/emqx/bootstrap.csv"
    }
}

$requiredPaths = @(
    'backend/db/init/01_schema.sql',
    'deploy/go2rtc/go2rtc.yaml',
    'deploy/emqx/bootstrap.csv',
    'frontend/nginx.conf'
)

foreach ($relativePath in $requiredPaths) {
    $path = Join-Path $root $relativePath
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        Add-Pass "Required file exists: $relativePath"
    } else {
        Add-Failure "Required file is missing: $relativePath"
    }
}

$demoPort = 8088
$listener = [System.Net.Sockets.TcpClient]::new()
try {
    $connect = $listener.ConnectAsync('127.0.0.1', $demoPort)
    $inUse = $connect.Wait(300) -and $listener.Connected
} catch {
    $inUse = $false
} finally {
    $listener.Dispose()
}

if ($inUse) {
    Add-Warning "Port $demoPort is already in use. Stop the existing demo stack or choose another host port."
} else {
    Add-Pass "Demo port $demoPort is free"
}

$modelPath = Join-Path $root 'ml/models/best.onnx'
$manifestPath = Join-Path $root 'ml/models/model_manifest.json'
$modelExists = Test-Path -LiteralPath $modelPath -PathType Leaf
$manifestExists = Test-Path -LiteralPath $manifestPath -PathType Leaf
$hasModel = $modelExists -and ((Get-Item -LiteralPath $modelPath).Length -gt 0)

function Add-ModelContractIssue([string]$Message) {
    if ($RequireModel) {
        Add-Failure $Message
    } else {
        Add-Warning $Message
    }
}

if ($hasModel) {
    Add-Pass "ONNX model artifact exists and is non-empty"
} else {
    Add-ModelContractIssue "Missing non-empty model: ml/models/best.onnx"
}

if ($manifestExists) {
    Add-Pass "Model manifest exists"
} else {
    Add-ModelContractIssue "Missing model manifest: ml/models/model_manifest.json"
}

if ($hasModel -and $manifestExists) {
    $manifestIssues = [System.Collections.Generic.List[string]]::new()
    try {
        $manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
    } catch {
        $manifest = $null
        $manifestIssues.Add("Model manifest is not valid JSON: $($_.Exception.Message)")
    }

    if ($null -ne $manifest) {
        $classes = @($manifest.classes | ForEach-Object { [string]$_ })
        $classCount = $classes.Count
        $inputShape = @($manifest.input.shape)
        $outputShape = @($manifest.output.shape)
        $inputShapeText = $inputShape -join ','
        $outputShapeText = $outputShape -join ','

        if ([string]$manifest.schema_version -ne '1.0') {
            $manifestIssues.Add("manifest.schema_version must be 1.0")
        }
        foreach ($field in @('model_id', 'version', 'task')) {
            if ([string]::IsNullOrWhiteSpace([string]$manifest.$field)) {
                $manifestIssues.Add("manifest.$field must be non-empty")
            }
        }
        if ($classCount -eq 0 -or @($classes | Where-Object { [string]::IsNullOrWhiteSpace($_) }).Count -gt 0) {
            $manifestIssues.Add("manifest.classes must be a non-empty string array")
        }
        if (@($classes | Select-Object -Unique).Count -ne $classCount) {
            $manifestIssues.Add("manifest.classes must not contain duplicates")
        }

        if ([string]$manifest.input.name -ne 'images') {
            $manifestIssues.Add("manifest.input.name must be images")
        }
        if ($inputShapeText -ne '1,3,640,640') {
            $manifestIssues.Add("manifest.input.shape must be [1,3,640,640]")
        }
        if ([string]$manifest.input.color_space -ne 'RGB') {
            $manifestIssues.Add("manifest.input.color_space must be RGB")
        }
        if ([string]$manifest.input.channel_order -ne 'NCHW') {
            $manifestIssues.Add("manifest.input.channel_order must be NCHW")
        }
        if ([string]$manifest.input.normalization -ne '0..1') {
            $manifestIssues.Add("manifest.input.normalization must be 0..1")
        }
        if ([string]$manifest.input.resize_policy -ne 'letterbox') {
            $manifestIssues.Add("manifest.input.resize_policy must be letterbox")
        }
        if ([int]$manifest.input.pad_value -ne 114) {
            $manifestIssues.Add("manifest.input.pad_value must be 114")
        }

        if ([string]$manifest.output.name -ne 'output0') {
            $manifestIssues.Add("manifest.output.name must be output0")
        }
        if ($outputShapeText -ne '1,5,8400') {
            $manifestIssues.Add("manifest.output.shape must be [1,5,8400]")
        }
        $expectedChannels = 4 + $classCount
        if ([int]$manifest.output.expected_channels -ne $expectedChannels) {
            $manifestIssues.Add("manifest.output.expected_channels must equal 4+len(classes)=$expectedChannels")
        }

        $declaredSha = ([string]$manifest.artifact.sha256).Trim().ToLowerInvariant()
        if ($declaredSha -notmatch '^[0-9a-f]{64}$') {
            $manifestIssues.Add("manifest.artifact.sha256 must be 64 lowercase hexadecimal characters")
        } else {
            $actualHash = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($declaredSha -ne $actualHash) {
                $manifestIssues.Add("manifest artifact SHA-256 does not match ml/models/best.onnx")
            }
        }
    }

    if ($manifestIssues.Count -eq 0) {
        Add-Pass "Model manifest and ONNX artifact satisfy the strict runtime contract"
        Add-Pass "ONNX SHA-256 matches the manifest"
    } else {
        foreach ($issue in $manifestIssues) {
            Add-ModelContractIssue $issue
        }
    }
}

Write-Host ""
Write-Host "Summary: $($failures.Count) failure(s), $($warnings.Count) warning(s)"

if ($failures.Count -gt 0) {
    exit 1
}

exit 0
