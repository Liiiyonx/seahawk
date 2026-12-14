[CmdletBinding()]
param(
    [string]$ArchiveName = '2026-11-21_4C2027_整改终验_v3'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$archiveRoot = Join-Path $root '项目文档\存档'
$zipPath = Join-Path $archiveRoot "$ArchiveName.zip"
$shaPath = "$zipPath.sha256"
$verificationRoot = Join-Path $root 'artifacts\archive-verification'
$extractPath = Join-Path $verificationRoot "$ArchiveName-extracted"
$resultPath = Join-Path $verificationRoot 'v3-verification.json'
$pythonPath = Join-Path $root '.venv\Scripts\python.exe'

$resolvedVerificationRoot = [System.IO.Path]::GetFullPath($verificationRoot)
$resolvedExtract = [System.IO.Path]::GetFullPath($extractPath)
if ($ArchiveName -ne '2026-11-21_4C2027_整改终验_v3') {
    throw "Unexpected archive name: $ArchiveName"
}
if (-not $resolvedExtract.StartsWith($resolvedVerificationRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Extraction path escapes verification root: $resolvedExtract"
}
if (-not (Test-Path -LiteralPath $zipPath -PathType Leaf)) {
    throw "ZIP does not exist: $zipPath"
}
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Inference Python does not exist: $pythonPath"
}

New-Item -ItemType Directory -Path $verificationRoot -Force | Out-Null
if (Test-Path -LiteralPath $extractPath) {
    # Safety check repeated immediately before recursive cleanup.
    $cleanupTarget = [System.IO.Path]::GetFullPath($extractPath)
    if (-not $cleanupTarget.StartsWith($resolvedVerificationRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove extraction path outside verification root: $cleanupTarget"
    }
    Remove-Item -LiteralPath $extractPath -Recurse -Force
}
Expand-Archive -LiteralPath $zipPath -DestinationPath $extractPath

$extractedArchive = Join-Path $extractPath $ArchiveName
if (-not (Test-Path -LiteralPath $extractedArchive -PathType Container)) {
    throw "Expected top-level archive folder is missing after extraction"
}

$checks = [System.Collections.Generic.List[object]]::new()
$failures = [System.Collections.Generic.List[string]]::new()
function Add-Check {
    param([string]$Name, [bool]$Passed, [object]$Detail)
    $checks.Add([pscustomobject]@{ name = $Name; passed = $Passed; detail = $Detail })
    if ($Passed) {
        Write-Host "[PASS] $Name" -ForegroundColor Green
    } else {
        Write-Host "[FAIL] $Name : $Detail" -ForegroundColor Red
        $failures.Add("$Name : $Detail")
    }
}

$manifestPath = Join-Path $extractedArchive 'manifest.json'
$shaSumsPath = Join-Path $extractedArchive 'SHA256SUMS.txt'
$manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
$actualPayload = Get-ChildItem -LiteralPath $extractedArchive -Recurse -File |
    Where-Object { $_.Name -notin @('manifest.json', 'SHA256SUMS.txt') }
Add-Check 'payload file count matches manifest' (@($actualPayload).Count -eq [int]$manifest.file_count) @{
    actual = @($actualPayload).Count
    declared = [int]$manifest.file_count
}
Add-Check 'payload total bytes matches manifest' (
    ($actualPayload | Measure-Object Length -Sum).Sum -eq [long]$manifest.total_bytes
) @{
    actual = ($actualPayload | Measure-Object Length -Sum).Sum
    declared = [long]$manifest.total_bytes
}

$manifestHashFailures = [System.Collections.Generic.List[string]]::new()
foreach ($entry in @($manifest.files)) {
    $path = Join-Path $extractedArchive ([string]$entry.path).Replace('/', '\')
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        $manifestHashFailures.Add("missing: $($entry.path)")
        continue
    }
    $file = Get-Item -LiteralPath $path
    $sha = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($file.Length -ne [long]$entry.size_bytes -or $sha -ne [string]$entry.sha256) {
        $manifestHashFailures.Add("mismatch: $($entry.path)")
    }
}
Add-Check 'manifest file hashes all match' ($manifestHashFailures.Count -eq 0) @($manifestHashFailures)

$shaFileFailures = [System.Collections.Generic.List[string]]::new()
foreach ($line in Get-Content -LiteralPath $shaSumsPath) {
    if ([string]::IsNullOrWhiteSpace($line)) { continue }
    $parts = $line -split '  ', 2
    if ($parts.Count -ne 2) {
        $shaFileFailures.Add("malformed: $line")
        continue
    }
    $path = Join-Path $extractedArchive $parts[1].Replace('/', '\')
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        $shaFileFailures.Add("missing: $($parts[1])")
        continue
    }
    $sha = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($sha -ne $parts[0]) {
        $shaFileFailures.Add("mismatch: $($parts[1])")
    }
}
Add-Check 'SHA256SUMS entries all match' ($shaFileFailures.Count -eq 0) @($shaFileFailures)

$modelPath = Join-Path $extractedArchive '05_模型制品\best.onnx'
$model = Get-Item -LiteralPath $modelPath
$modelSha = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
Add-Check 'best.onnx size is correct' ($model.Length -eq 37927827) $model.Length
Add-Check 'best.onnx SHA is correct' (
    $modelSha -eq '1e737054e2208d9999c21ca5411e63f74712f7a10f6388245065ca61f2a9176d'
) $modelSha

$onnxLoad = & $pythonPath -c @'
import json
import onnxruntime as ort
path = r"__MODEL_PATH__"
session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
print(json.dumps({
    "providers": session.get_providers(),
    "inputs": [[i.name, i.shape, i.type] for i in session.get_inputs()],
    "outputs": [[o.name, o.shape, o.type] for o in session.get_outputs()],
}, ensure_ascii=False))
'@.Replace('__MODEL_PATH__', $modelPath)
$onnxInfo = $onnxLoad | ConvertFrom-Json
Add-Check 'best.onnx loads under CPU ONNX Runtime' (
    @($onnxInfo.providers) -contains 'CPUExecutionProvider' -and
    @($onnxInfo.inputs).Count -eq 1 -and
    @($onnxInfo.outputs).Count -eq 1
) $onnxInfo

$acceptance = Get-Content -Raw -LiteralPath (Join-Path $extractedArchive '02_自动化证据\model-validation\acceptance-summary.json') | ConvertFrom-Json
$passedChecks = @($acceptance.checks | Where-Object { $_.passed -eq $true }).Count
Add-Check 'acceptance summary is 25/25 passed' (
    $acceptance.passed -eq $true -and
    [int]$acceptance.failure_count -eq 0 -and
    @($acceptance.checks).Count -eq 25 -and
    $passedChecks -eq 25 -and
    $acceptance.process_stopped -eq $true
) @{
    passed = $acceptance.passed
    failures = $acceptance.failure_count
    checks = @($acceptance.checks).Count
    passed_checks = $passedChecks
    process_stopped = $acceptance.process_stopped
}

$reportPath = Join-Path $extractedArchive '06_指标\public_floatwaste_yolo11_onnx640_seed0_best.json'
$report = Get-Content -Raw -LiteralPath $reportPath | ConvertFrom-Json
Add-Check 'current metric report binds to delivered ONNX' (
    [string]$report.channel.weights_sha256 -eq $modelSha -and
    [int]$report.channel.imgsz -eq 640 -and
    [double]$report.metrics.headline.mAP50 -eq 0.4782 -and
    [double]$report.metrics.headline.mAP50_95 -eq 0.2995
) @{
    weights_sha256 = $report.channel.weights_sha256
    imgsz = $report.channel.imgsz
    map50 = $report.metrics.headline.mAP50
    map50_95 = $report.metrics.headline.mAP50_95
}

$forbidden = $actualPayload | Where-Object {
    $_.Name -match '\.pt$' -or
    $_.Name -match '^\.env' -or
    $_.Name -in @('admin-storage.json', 'viewer-storage.json', 'simulation-admin-state.json') -or
    $_.FullName -match '[\\/]node_modules[\\/]' -or
    $_.FullName -match '[\\/]\.demo[\\/]' -or
    $_.FullName -match '[\\/]__pycache__[\\/]' -or
    $_.Name -match '\.(pyc|pyo)$'
}
Add-Check 'forbidden payloads are absent' (@($forbidden).Count -eq 0) @($forbidden | ForEach-Object { $_.FullName })

$zipSha = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
$declaredZipSha = ((Get-Content -Raw -LiteralPath $shaPath) -split '\s+', 2)[0].ToLowerInvariant()
Add-Check 'external ZIP SHA matches sidecar' ($zipSha -eq $declaredZipSha) @{
    actual = $zipSha
    declared = $declaredZipSha
}

$result = [ordered]@{
    generated_at = [DateTimeOffset]::Now.ToString('o')
    archive = $archiveName
    zip_path = $zipPath
    zip_sha256 = $zipSha
    zip_size_bytes = (Get-Item -LiteralPath $zipPath).Length
    passed = ($failures.Count -eq 0)
    failure_count = $failures.Count
    failures = @($failures)
    checks = @($checks)
    file_count = @($actualPayload).Count
    model_sha256 = $modelSha
}
[System.IO.File]::WriteAllText(
    $resultPath,
    ($result | ConvertTo-Json -Depth 20) + [Environment]::NewLine,
    [System.Text.UTF8Encoding]::new($false)
)

if ($failures.Count -ne 0) {
    throw "Archive verification failed with $($failures.Count) failure(s). See $resultPath"
}

Write-Host "[PASS] Archive verification completed: $resultPath" -ForegroundColor Green
$result | ConvertTo-Json -Depth 5
