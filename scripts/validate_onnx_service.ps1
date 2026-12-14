[CmdletBinding()]
param(
    [string]$ImagePath = 'frontend/public/demo/beach-mixed-debris-4k.webp',
    [int]$Port = 18081,
    [switch]$SkipBackendProxy
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$root = Split-Path -Parent $PSScriptRoot
if (-not [System.IO.Path]::IsPathRooted($ImagePath)) {
    $ImagePath = Join-Path $root $ImagePath
}
$backendPath = Join-Path $root 'backend'
$pythonPath = Join-Path $root '.venv\Scripts\python.exe'
$analysisPythonPath = Join-Path $root '.venv-analysis\Scripts\python.exe'
$modelPath = Join-Path $root 'ml\models\best.onnx'
$manifestPath = Join-Path $root 'ml\models\model_manifest.json'
$proxyScript = Join-Path $PSScriptRoot 'validate_ai_proxy.py'
$outputPath = Join-Path $root 'artifacts\model-validation'
$healthPath = Join-Path $outputPath 'health.json'
$detectPath = Join-Path $outputPath 'detect.json'
$metadataPath = Join-Path $outputPath 'request-metadata.json'
$summaryPath = Join-Path $outputPath 'acceptance-summary.json'
$modelHashPath = Join-Path $outputPath 'best.onnx.sha256'
$serviceLogPath = Join-Path $outputPath 'ai-service.log'
$serviceStdoutPath = Join-Path $outputPath 'ai-service.stdout.log'
$serviceStderrPath = Join-Path $outputPath 'ai-service.stderr.log'
$proxyLogPath = Join-Path $outputPath 'backend-proxy.log'
$negativePath = Join-Path $outputPath 'negative-security-cases.json'
$oversizeImagePath = Join-Path $outputPath 'oversize-image.bin'
$wrongMagicPath = Join-Path $outputPath 'wrong-magic.bin'
$truncatedImagePath = Join-Path $outputPath 'truncated.png'
$baseUrl = "http://127.0.0.1:$Port"
$controlToken = 'validation-only-control-token-0123456789abcdef'

$failures = [System.Collections.Generic.List[string]]::new()
$checks = [System.Collections.Generic.List[object]]::new()
$savedEnvironment = @{}
$process = $null
$health = $null

function Save-JsonFile([string]$Path, [object]$Value) {
    $json = $Value | ConvertTo-Json -Depth 40
    [System.IO.File]::WriteAllText(
        $Path,
        $json + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )
}

function Add-Check([string]$Name, [bool]$Passed, [object]$Detail) {
    $entry = [pscustomobject]@{
        name = $Name
        passed = $Passed
        detail = $Detail
    }
    $checks.Add($entry)
    if ($Passed) {
        Write-Host "[PASS] $Name" -ForegroundColor Green
    } else {
        Write-Host "[FAIL] $Name : $Detail" -ForegroundColor Red
        $failures.Add("$Name : $Detail")
    }
}

function Assert-Check([string]$Name, [bool]$Condition, [object]$Detail) {
    Add-Check $Name $Condition $Detail
}

function Invoke-WebRequestCompat {
    param(
        [string]$Uri,
        [string]$Method = 'Get',
        [hashtable]$Form,
        [hashtable]$Headers,
        [int]$TimeoutSec = 30
    )
    $parameters = @{
        Uri = $Uri
        Method = $Method
        TimeoutSec = $TimeoutSec
        UseBasicParsing = $true
    }
    if ($null -ne $Form) {
        $boundary = "----SeaSightValidation$([guid]::NewGuid().ToString('N'))"
        $stream = [System.IO.MemoryStream]::new()
        $encoding = [System.Text.UTF8Encoding]::new($false)
        foreach ($key in @($Form.Keys)) {
            $value = $Form[$key]
            $disposition = "--$boundary`r`nContent-Disposition: form-data; name=`"$key`""
            if ($value -is [System.IO.FileInfo]) {
                $disposition += "; filename=`"$($value.Name)`"`r`nContent-Type: application/octet-stream`r`n`r`n"
                $headerBytes = $encoding.GetBytes($disposition)
                $stream.Write($headerBytes, 0, $headerBytes.Length)
                $fileBytes = [System.IO.File]::ReadAllBytes($value.FullName)
                $stream.Write($fileBytes, 0, $fileBytes.Length)
                $stream.WriteByte(13)
                $stream.WriteByte(10)
            } else {
                $disposition += "`r`n`r`n$value`r`n"
                $headerBytes = $encoding.GetBytes($disposition)
                $stream.Write($headerBytes, 0, $headerBytes.Length)
            }
        }
        $closingBytes = $encoding.GetBytes("--$boundary--`r`n")
        $stream.Write($closingBytes, 0, $closingBytes.Length)
        $parameters['Body'] = $stream.ToArray()
        $parameters['ContentType'] = "multipart/form-data; boundary=$boundary"
        $stream.Dispose()
    }
    if ($null -ne $Headers) { $parameters['Headers'] = $Headers }
    try {
        return Invoke-WebRequest @parameters
    } catch {
        $response = $_.Exception.Response
        if ($null -eq $response) { throw }
        $stream = $response.GetResponseStream()
        $reader = [System.IO.StreamReader]::new($stream)
        $statusCode = [int]$response.StatusCode
        try {
            $content = $reader.ReadToEnd()
        } finally {
            $reader.Dispose()
            $response.Close()
        }
        return [pscustomobject]@{
            StatusCode = $statusCode
            Content = $content
        }
    }
}

function Set-ProcessEnvironment([string]$Name, [string]$Value) {
    if (-not $script:savedEnvironment.ContainsKey($Name)) {
        $script:savedEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
    }
    [Environment]::SetEnvironmentVariable($Name, $Value, 'Process')
}

function Restore-ProcessEnvironment {
    foreach ($entry in $script:savedEnvironment.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'Process')
    }
}

function Test-LocalPortFree([int]$TargetPort) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $connect = $client.ConnectAsync('127.0.0.1', $TargetPort)
        return -not ($connect.Wait(300) -and $client.Connected)
    } catch {
        return $true
    } finally {
        $client.Dispose()
    }
}

function Wait-ForHealthResponse([int]$TimeoutSeconds) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $lastError = $null
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($null -ne $script:process -and $script:process.HasExited) {
            throw "AI service exited early with code $($script:process.ExitCode)"
        }
        try {
            $response = Invoke-WebRequestCompat `
                -Uri "$baseUrl/infer/health" `
                -Method Get `
                -TimeoutSec 10
            if ($null -ne $response.Content) {
                return $response
            }
        } catch {
            $lastError = $_.Exception.Message
        }
        Start-Sleep -Milliseconds 500
    }
    throw "Timed out waiting for AI health endpoint. Last error: $lastError"
}

try {
    New-Item -ItemType Directory -Path $outputPath -Force | Out-Null

    Assert-Check 'venv inference Python exists' (Test-Path -LiteralPath $pythonPath -PathType Leaf) $pythonPath
    Assert-Check 'analysis Python exists' (Test-Path -LiteralPath $analysisPythonPath -PathType Leaf) $analysisPythonPath
    Assert-Check 'ONNX model exists and is non-empty' (
        (Test-Path -LiteralPath $modelPath -PathType Leaf) -and
        ((Get-Item -LiteralPath $modelPath).Length -gt 0)
    ) $modelPath
    Assert-Check 'model manifest exists' (Test-Path -LiteralPath $manifestPath -PathType Leaf) $manifestPath
    Assert-Check 'acceptance image exists and is non-empty' (
        (Test-Path -LiteralPath $ImagePath -PathType Leaf) -and
        ((Get-Item -LiteralPath $ImagePath).Length -gt 0)
    ) $ImagePath
    Assert-Check "port $Port is free" (Test-LocalPortFree $Port) "TCP 127.0.0.1:$Port"

    if ($failures.Count -gt 0) {
        throw 'Preconditions failed before starting the AI service.'
    }

    $manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath $manifestPath | ConvertFrom-Json
    $expectedSha = ([string]$manifest.artifact.sha256).Trim().ToLowerInvariant()
    $modelSha = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $imageSha = (Get-FileHash -LiteralPath $ImagePath -Algorithm SHA256).Hash.ToLowerInvariant()
    [System.IO.File]::WriteAllText(
        $modelHashPath,
        "$modelSha  best.onnx" + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )
    Assert-Check 'model SHA-256 matches manifest before startup' ($modelSha -eq $expectedSha) @{
        actual = $modelSha
        declared = $expectedSha
    }

    $runtimeInfoOutput = & $pythonPath -c 'import json,platform,numpy,onnxruntime,PIL; print(json.dumps(dict(python=platform.python_version(),platform=platform.platform(),onnxruntime=onnxruntime.__version__,providers=onnxruntime.get_available_providers(),numpy=numpy.__version__,pillow=PIL.__version__),ensure_ascii=False))'
    $runtimeInfo = $runtimeInfoOutput | ConvertFrom-Json

    Set-ProcessEnvironment 'AI_MODEL_PATH' $modelPath
    Set-ProcessEnvironment 'AI_MODEL_MANIFEST' $manifestPath
    Set-ProcessEnvironment 'AI_MODEL_DIR' (Split-Path -Parent $modelPath)
    Set-ProcessEnvironment 'AI_ALLOW_STUB' 'false'
    Set-ProcessEnvironment 'AI_RELOAD_TOKEN' $controlToken
    Set-ProcessEnvironment 'AI_MODEL_VERSION' 'onnx640-seed0-20261121'
    Set-ProcessEnvironment 'AI_INPUT_SIZE' '640'
    Set-ProcessEnvironment 'PYTHONIOENCODING' 'utf-8'
    Set-ProcessEnvironment 'AI_VALIDATION_IMAGE' $ImagePath

    if (Test-Path -LiteralPath $serviceStdoutPath) {
        Remove-Item -LiteralPath $serviceStdoutPath -Force
    }
    if (Test-Path -LiteralPath $serviceStderrPath) {
        Remove-Item -LiteralPath $serviceStderrPath -Force
    }

    $arguments = @(
        '-m', 'uvicorn',
        'app.services.ai.server:app',
        '--host', '127.0.0.1',
        '--port', [string]$Port,
        '--log-level', 'info'
    )
    $script:process = Start-Process `
        -FilePath $pythonPath `
        -ArgumentList $arguments `
        -WorkingDirectory $backendPath `
        -RedirectStandardOutput $serviceStdoutPath `
        -RedirectStandardError $serviceStderrPath `
        -WindowStyle Hidden `
        -PassThru

    $startedAt = [DateTimeOffset]::Now
    $healthResponse = Wait-ForHealthResponse 120
    $health = $healthResponse.Content | ConvertFrom-Json
    Save-JsonFile $healthPath $health

    Assert-Check 'AI health HTTP status is 200' ($healthResponse.StatusCode -eq 200) $healthResponse.StatusCode
    Assert-Check 'AI service mode is real' ([string]$health.mode -eq 'real') $health.mode
    Assert-Check 'simulated output is disabled' ($health.simulated_allowed -eq $false) $health.simulated_allowed
    Assert-Check 'native classes are exactly litter' (
        (@($health.classes).Count -eq 1) -and ([string](@($health.classes)[0]) -eq 'litter')
    ) @($health.classes)
    Assert-Check 'manifest contract is strict' (
        [string]$health.manifest_contract -eq 'strict'
    ) $health.manifest_contract
    Assert-Check 'runtime model SHA-256 matches manifest' (
        ($health.sha256_match -eq $true) -and
        ([string]$health.sha256 -eq $modelSha)
    ) @{
        sha256 = $health.sha256
        sha256_match = $health.sha256_match
    }
    Assert-Check 'ONNX runtime backend is active' (
        ([string]$health.backend).StartsWith('onnxruntime:')
    ) $health.backend
    Assert-Check 'recognition input size is 640' ([int]$health.input_size -eq 640) $health.input_size

    $detectResponse = Invoke-WebRequestCompat `
        -Uri "$baseUrl/infer/detect" `
        -Method Post `
        -Form @{ file = Get-Item -LiteralPath $ImagePath } `
        -TimeoutSec 180
    $detect = $detectResponse.Content | ConvertFrom-Json
    Save-JsonFile $detectPath $detect

    Assert-Check 'AI detect HTTP status is 200' ($detectResponse.StatusCode -eq 200) $detectResponse.StatusCode
    Assert-Check 'AI detect business code is 0' ([int]$detect.code -eq 0) @{
        code = $detect.code
        message = $detect.message
    }
    $detections = @($detect.data.detections)
    Assert-Check 'AI detect mode is real' ([string]$detect.data.mode -eq 'real') $detect.data.mode
    Assert-Check 'AI detect output is not simulated' ($detect.data.simulated -eq $false) $detect.data.simulated
    Assert-Check 'AI detect SHA-256 matches model' (
        [string]$detect.data.sha256 -eq $modelSha
    ) $detect.data.sha256
    $foreignClasses = @(
        $detections |
            ForEach-Object { [string]$_.class } |
            Where-Object { $_ -ne 'litter' } |
            Select-Object -Unique
    )
    Assert-Check 'every returned detection class is litter' (
        $foreignClasses.Count -eq 0
    ) $foreignClasses
    Assert-Check 'designated smoke image produces at least one litter target' (
        $detections.Count -ge 1
    ) $detections.Count
    Assert-Check 'aggregate count matches detections' (
        ([int]$detect.data.aggregate.count -eq $detections.Count) -and
        ([int]$detect.data.aggregate.count -ge 1)
    ) @{
        aggregate_count = $detect.data.aggregate.count
        detection_count = $detections.Count
        zero_detection_allowed = $false
    }

    # Negative security contracts. These inspect the public AI service
    # directly; the backend proxy has its own auth and allowlist tests.
    $unauthorizedReload = Invoke-WebRequestCompat `
        -Uri "$baseUrl/infer/reload" `
        -Method Post `
        -Form @{ model_path = 'best.onnx' } `
        -TimeoutSec 30
    Assert-Check 'reload without control token is rejected' (
        $unauthorizedReload.StatusCode -eq 403
    ) $unauthorizedReload.StatusCode

    $escapeReload = Invoke-WebRequestCompat `
        -Uri "$baseUrl/infer/reload" `
        -Method Post `
        -Form @{ model_path = '../best.onnx' } `
        -Headers @{ 'X-AI-Control-Token' = $controlToken } `
        -TimeoutSec 30
    Assert-Check 'reload path traversal is rejected' (
        $escapeReload.StatusCode -eq 400
    ) $escapeReload.StatusCode

    $oversizeBytes = [byte[]]::new((10 * 1024 * 1024) + 1)
    $oversizeBytes[0] = 0xFF
    $oversizeBytes[1] = 0xD8
    $oversizeBytes[2] = 0xFF
    [System.IO.File]::WriteAllBytes($oversizeImagePath, $oversizeBytes)
    $oversizeUpload = Invoke-WebRequestCompat `
        -Uri "$baseUrl/infer/detect" `
        -Method Post `
        -Form @{ file = Get-Item -LiteralPath $oversizeImagePath } `
        -TimeoutSec 60
    Assert-Check 'image larger than 10 MiB is rejected' (
        $oversizeUpload.StatusCode -eq 413
    ) $oversizeUpload.StatusCode

    [System.IO.File]::WriteAllBytes($wrongMagicPath, [byte[]](1..32))
    $wrongMagicUpload = Invoke-WebRequestCompat `
        -Uri "$baseUrl/infer/detect" `
        -Method Post `
        -Form @{ file = Get-Item -LiteralPath $wrongMagicPath } `
        -TimeoutSec 30
    Assert-Check 'non-image magic bytes are rejected' (
        $wrongMagicUpload.StatusCode -eq 415
    ) $wrongMagicUpload.StatusCode

    $truncatedBytes = [byte[]](
        0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,
        0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
        0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01
    )
    [System.IO.File]::WriteAllBytes($truncatedImagePath, $truncatedBytes)
    $truncatedUpload = Invoke-WebRequestCompat `
        -Uri "$baseUrl/infer/detect" `
        -Method Post `
        -Form @{ file = Get-Item -LiteralPath $truncatedImagePath } `
        -TimeoutSec 30
    Assert-Check 'truncated image content is rejected' (
        $truncatedUpload.StatusCode -eq 400
    ) $truncatedUpload.StatusCode

    $negativeCases = [ordered]@{
        unauthorized_reload_http_status = $unauthorizedReload.StatusCode
        escape_reload_http_status = $escapeReload.StatusCode
        oversize_image_http_status = $oversizeUpload.StatusCode
        wrong_magic_http_status = $wrongMagicUpload.StatusCode
        truncated_image_http_status = $truncatedUpload.StatusCode
        responses = [ordered]@{
            unauthorized_reload = $unauthorizedReload.Content
            escape_reload = $escapeReload.Content
            oversize_image = $oversizeUpload.Content
            wrong_magic = $wrongMagicUpload.Content
            truncated_image = $truncatedUpload.Content
        }
    }
    Save-JsonFile $negativePath $negativeCases

    $publicResponseText = @(
        $healthResponse.Content,
        $detectResponse.Content,
        $unauthorizedReload.Content,
        $escapeReload.Content,
        $oversizeUpload.Content,
        $wrongMagicUpload.Content,
        $truncatedUpload.Content
    ) -join "`n"
    Assert-Check 'public responses do not expose the model path' (
        $publicResponseText -notlike "*$modelPath*"
    ) 'absolute model path absent'
    Assert-Check 'public responses do not expose the manifest path' (
        $publicResponseText -notlike "*$manifestPath*"
    ) 'absolute manifest path absent'
    Assert-Check 'public responses do not expose the model directory' (
        $publicResponseText -notlike "*$(Split-Path -Parent $modelPath)*"
    ) 'absolute model directory absent'
    Assert-Check 'public responses do not expose the reload token' (
        $publicResponseText -notlike "*$controlToken*"
    ) 'control token absent'

    $metadata = [pscustomobject]@{
        generated_at = [DateTimeOffset]::Now.ToString('o')
        service_started_at = $startedAt.ToString('o')
        command = "$pythonPath -m uvicorn app.services.ai.server:app --host 127.0.0.1 --port $Port --log-level info"
        working_directory = $backendPath
        base_url = $baseUrl
        environment = [ordered]@{
            AI_MODEL_PATH = $modelPath
            AI_MODEL_MANIFEST = $manifestPath
            AI_MODEL_DIR = (Split-Path -Parent $modelPath)
            AI_ALLOW_STUB = 'false'
            AI_RELOAD_TOKEN_CONFIGURED = $true
            AI_MODEL_VERSION = 'onnx640-seed0-20261121'
            AI_INPUT_SIZE = '640'
            PYTHONIOENCODING = 'utf-8'
        }
        model = [ordered]@{
            path = $modelPath
            size_bytes = (Get-Item -LiteralPath $modelPath).Length
            sha256 = $modelSha
            manifest_path = $manifestPath
            manifest_sha256 = (Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
            model_id = $manifest.model_id
            model_version = $manifest.version
            classes = @($manifest.classes)
            input = $manifest.input
            output = $manifest.output
        }
        image = [ordered]@{
            path = $ImagePath
            size_bytes = (Get-Item -LiteralPath $ImagePath).Length
            sha256 = $imageSha
            purpose = 'integration smoke sample only; not a model-accuracy sample'
        }
        runtime = $runtimeInfo
        request = [ordered]@{
            health_endpoint = "$baseUrl/infer/health"
            detect_endpoint = "$baseUrl/infer/detect"
            method = 'multipart/form-data'
            field_name = 'file'
        }
        evidence_level = 'E2 software integration: real ONNX artifact, real HTTP service, real CPU inference, negative security contracts'
        claim_boundary = 'Public benchmark inference evidence only; not a field-accuracy claim for Lianjiang or project hardware.'
    }
    Save-JsonFile $metadataPath $metadata

    if (-not $SkipBackendProxy) {
        Assert-Check 'backend proxy Python exists' (
            Test-Path -LiteralPath $analysisPythonPath -PathType Leaf
        ) $analysisPythonPath
        Assert-Check 'backend proxy validator exists' (
            Test-Path -LiteralPath $proxyScript -PathType Leaf
        ) $proxyScript

        if ($failures.Count -eq 0) {
            $previousErrorPreference = $ErrorActionPreference
            try {
                $ErrorActionPreference = 'Continue'
                $proxyOutput = & $analysisPythonPath $proxyScript 2>&1
                $proxyExitCode = $LASTEXITCODE
            } finally {
                $ErrorActionPreference = $previousErrorPreference
            }
            $proxyText = ($proxyOutput | Out-String).Trim()
            [System.IO.File]::WriteAllText(
                $proxyLogPath,
                $proxyText + [Environment]::NewLine,
                [System.Text.UTF8Encoding]::new($false)
            )
            if ($proxyText) {
                Write-Host $proxyText
            }
            Assert-Check 'backend model-status proxy validation passed' (
                $proxyExitCode -eq 0
            ) "exit_code=$proxyExitCode"
        }
    }
} catch {
    $message = $_.Exception.Message
    Write-Host "[FAIL] ONNX service validation aborted: $message" -ForegroundColor Red
    $failures.Add("validation aborted: $message")
} finally {
    if ($null -ne $script:process) {
        try {
            if (-not $script:process.HasExited) {
                Stop-Process -Id $script:process.Id -ErrorAction Stop
                Wait-Process -Id $script:process.Id -Timeout 15 -ErrorAction SilentlyContinue
            }
            if (-not $script:process.HasExited) {
                Stop-Process -Id $script:process.Id -Force -ErrorAction SilentlyContinue
            }
        } catch {
            Write-Host "[WARN] Failed to stop AI service process: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }

    if (Test-Path -LiteralPath $outputPath -PathType Container) {
        $stdoutText = if (Test-Path -LiteralPath $serviceStdoutPath) {
            Get-Content -Raw -LiteralPath $serviceStdoutPath
        } else {
            ''
        }
        $stderrText = if (Test-Path -LiteralPath $serviceStderrPath) {
            Get-Content -Raw -LiteralPath $serviceStderrPath
        } else {
            ''
        }
        $combinedLog = "=== stdout ===" + [Environment]::NewLine + $stdoutText +
            [Environment]::NewLine + "=== stderr ===" + [Environment]::NewLine + $stderrText
        [System.IO.File]::WriteAllText(
            $serviceLogPath,
            $combinedLog,
            [System.Text.UTF8Encoding]::new($false)
        )

        $summary = [ordered]@{
            generated_at = [DateTimeOffset]::Now.ToString('o')
            passed = ($failures.Count -eq 0)
            failure_count = $failures.Count
            failures = @($failures)
            mode = if ($null -ne $health) { [string]$health.mode } else { $null }
            simulated_allowed = if ($null -ne $health) { $health.simulated_allowed } else { $null }
            checks = @($checks)
            process_stopped = ($null -eq $script:process -or $script:process.HasExited)
            artifacts = @(
                $healthPath,
                $detectPath,
                $metadataPath,
                $serviceLogPath,
                $modelHashPath,
                $proxyLogPath,
                $negativePath
            )
        }
        Save-JsonFile $summaryPath $summary
    }

    foreach ($temporaryPath in @($oversizeImagePath, $wrongMagicPath, $truncatedImagePath)) {
        if (Test-Path -LiteralPath $temporaryPath -PathType Leaf) {
            Remove-Item -LiteralPath $temporaryPath -Force
        }
    }

    Restore-ProcessEnvironment
}

Write-Host ''
Write-Host "ONNX validation summary: $($failures.Count) failure(s), $($checks.Count) check(s)"
if ($failures.Count -gt 0) {
    exit 1
}
exit 0
