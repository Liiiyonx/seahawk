[CmdletBinding()]
param(
    [string]$ArchiveName = '2026-11-22_4C2027_全链路优化_v4'
)

$ErrorActionPreference = 'Stop'

$expectedArchiveName = '2026-11-22_4C2027_全链路优化_v4'
$v3ArchiveName = '2026-11-21_4C2027_整改终验_v3'
$expectedV3Sha = '9d685396558ca55f744d03c9fcc831da33bbd99689313fb49d73a9fe5e178f3c'
$expectedModelSha = '1e737054e2208d9999c21ca5411e63f74712f7a10f6388245065ca61f2a9176d'

if ($ArchiveName -ne $expectedArchiveName) {
    throw "Unexpected archive name: $ArchiveName"
}

$root = Split-Path -Parent $PSScriptRoot
$archiveRoot = Join-Path $root '项目文档\存档'
$zipPath = Join-Path $archiveRoot "$ArchiveName.zip"
$zipShaPath = "$zipPath.sha256"
$v3Zip = Join-Path $archiveRoot "$v3ArchiveName.zip"
$v3ShaPath = "$v3Zip.sha256"
$verificationRoot = Join-Path $root 'artifacts\archive-verification'
$extractPath = Join-Path $verificationRoot "$ArchiveName-extracted"
$jsonResultPath = Join-Path $verificationRoot 'v4-verification.json'
$markdownResultPath = Join-Path $verificationRoot 'v4-verification.md'
$pythonPath = Join-Path $root '.venv\Scripts\python.exe'

function Assert-ChildPath {
    param(
        [Parameter(Mandatory = $true)][string]$Parent,
        [Parameter(Mandatory = $true)][string]$Child
    )
    $parentFull = [System.IO.Path]::GetFullPath($Parent).TrimEnd('\', '/')
    $childFull = [System.IO.Path]::GetFullPath($Child)
    if (-not $childFull.StartsWith($parentFull + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Path escapes expected parent: $childFull"
    }
}

function Get-ZipEntryNames {
    param([Parameter(Mandatory = $true)][string]$ZipPath)
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        return @($zip.Entries | ForEach-Object { $_.FullName } | Sort-Object)
    }
    finally {
        $zip.Dispose()
    }
}

function Get-StringSha256 {
    param([Parameter(Mandatory = $true)][string[]]$Values)
    $text = ($Values -join "`n") + "`n"
    $bytes = [System.Text.UTF8Encoding]::new($false).GetBytes($text)
    $hash = [System.Security.Cryptography.SHA256]::HashData($bytes)
    return [System.Convert]::ToHexString($hash).ToLowerInvariant()
}

function Test-ArchiveMetadataRelativePath {
    param([string]$RelativePath)
    $normalized = $RelativePath.Replace('\', '/')
    return $normalized -in @('manifest.json', 'SHA256SUMS.txt')
}

if (-not (Test-Path -LiteralPath $zipPath -PathType Leaf)) {
    throw "v4 ZIP does not exist: $zipPath"
}
if (-not (Test-Path -LiteralPath $zipShaPath -PathType Leaf)) {
    throw "v4 ZIP SHA sidecar does not exist: $zipShaPath"
}
if (-not (Test-Path -LiteralPath $v3Zip -PathType Leaf)) {
    throw "v3 ZIP is missing: $v3Zip"
}
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Inference Python is missing: $pythonPath"
}

New-Item -ItemType Directory -Path $verificationRoot -Force | Out-Null
Assert-ChildPath $verificationRoot $extractPath
if (Test-Path -LiteralPath $extractPath) {
    $cleanupTarget = [System.IO.Path]::GetFullPath($extractPath)
    Assert-ChildPath $verificationRoot $cleanupTarget
    Remove-Item -LiteralPath $cleanupTarget -Recurse -Force
}
Expand-Archive -LiteralPath $zipPath -DestinationPath $extractPath

$extractedArchive = Join-Path $extractPath $ArchiveName
$checks = [System.Collections.Generic.List[object]]::new()
$failures = [System.Collections.Generic.List[string]]::new()

function Add-Check {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][bool]$Passed,
        [object]$Detail = $null
    )
    $checks.Add([pscustomobject]@{
        name = $Name
        passed = $Passed
        detail = $Detail
    })
    if ($Passed) {
        Write-Host "[PASS] $Name" -ForegroundColor Green
    }
    else {
        Write-Host "[FAIL] $Name : $Detail" -ForegroundColor Red
        $failures.Add("$Name : $Detail")
    }
}

function Test-ForbiddenRelativePath {
    param([string]$RelativePath)
    $normalized = $RelativePath.Replace('/', '\')
    return (
        $normalized -match '(^|\\)\.env($|\.)' -or
        $normalized -match '\.pt$' -or
        $normalized -match '(^|\\)node_modules(\\|$)' -or
        $normalized -match '(^|\\)__pycache__(\\|$)' -or
        $normalized -match '(^|\\)\.demo(\\|$)' -or
        $normalized -match '(^|\\)cache(\\|$)' -or
        $normalized -match '(^|\\)\.cache(\\|$)' -or
        $normalized -match '(^|\\)admin-storage\.json$' -or
        $normalized -match '(^|\\)viewer-storage\.json$' -or
        $normalized -match '(^|\\)simulation-admin-state\.json$' -or
        $normalized -match '\.(pyc|pyo)$' -or
        $normalized -match '2026-11-21_4C2027_整改终验_v3\.zip$'
    )
}

$zipSha = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
$declaredZipSha = ((Get-Content -Raw -LiteralPath $zipShaPath) -split '\s+', 2)[0].ToLowerInvariant()
Add-Check 'external ZIP SHA matches sidecar' ($zipSha -eq $declaredZipSha) @{
    actual = $zipSha
    declared = $declaredZipSha
}

$manifestPath = Join-Path $extractedArchive 'manifest.json'
$shaSumsPath = Join-Path $extractedArchive 'SHA256SUMS.txt'
Add-Check 'manifest and SHA256SUMS exist' (
    (Test-Path -LiteralPath $manifestPath -PathType Leaf) -and
    (Test-Path -LiteralPath $shaSumsPath -PathType Leaf)
) $extractedArchive

$manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
Add-Check 'manifest identifies the expected archive' (
    [string]$manifest.archive_name -eq $ArchiveName -and
    [string]$manifest.schema_version -eq '1.0' -and
    [string]$manifest.branch -eq 'huawei-ict-2026' -and
    [string]$manifest.head -match '^[0-9a-f]{40}$'
) @{
    archive_name = $manifest.archive_name
    schema_version = $manifest.schema_version
    branch = $manifest.branch
    head = $manifest.head
}
Add-Check 'manifest explicitly marks non-release snapshot' (
    $manifest.release -eq $false -and
    [string]$manifest.snapshot_type -eq 'worktree_snapshot_over_head'
) @{
    release = $manifest.release
    release_commit = $manifest.release_commit
    snapshot_type = $manifest.snapshot_type
}

$actualPayload = Get-ChildItem -LiteralPath $extractedArchive -Recurse -File -Force |
    Where-Object {
        $relative = [System.IO.Path]::GetRelativePath($extractedArchive, $_.FullName)
        -not (Test-ArchiveMetadataRelativePath $relative)
    } |
    Sort-Object FullName
$actualRelative = @($actualPayload | ForEach-Object {
    [System.IO.Path]::GetRelativePath($extractedArchive, $_.FullName).Replace('\', '/')
})
$manifestRelative = @($manifest.files | ForEach-Object { [string]$_.path })
$setDifference = @(Compare-Object -ReferenceObject $manifestRelative -DifferenceObject $actualRelative)
Add-Check 'complete file set matches manifest' (
    $setDifference.Count -eq 0 -and
    @($manifestRelative | Select-Object -Unique).Count -eq $manifestRelative.Count
) @{
    manifest_entries = $manifestRelative.Count
    actual_files = $actualRelative.Count
    differences = $setDifference
}
Add-Check 'payload file count and total bytes match manifest' (
    $actualPayload.Count -eq [int]$manifest.file_count -and
    [long](($actualPayload | Measure-Object Length -Sum).Sum) -eq [long]$manifest.total_bytes
) @{
    actual_files = $actualPayload.Count
    declared_files = [int]$manifest.file_count
    actual_bytes = [long](($actualPayload | Measure-Object Length -Sum).Sum)
    declared_bytes = [long]$manifest.total_bytes
}

$manifestHashFailures = [System.Collections.Generic.List[string]]::new()
$manifestMap = @{}
foreach ($entry in @($manifest.files)) {
    $manifestMap[[string]$entry.path] = $entry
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
Add-Check 'all manifest file hashes match' ($manifestHashFailures.Count -eq 0) @($manifestHashFailures)

$shaSumsCount = 0
$shaFileFailures = [System.Collections.Generic.List[string]]::new()
foreach ($line in Get-Content -LiteralPath $shaSumsPath) {
    if ([string]::IsNullOrWhiteSpace($line)) {
        continue
    }
    $shaSumsCount++
    $parts = $line -split '  ', 2
    if ($parts.Count -ne 2) {
        $shaFileFailures.Add("malformed: $line")
        continue
    }
    if (-not $manifestMap.ContainsKey($parts[1])) {
        $shaFileFailures.Add("not in manifest: $($parts[1])")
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
Add-Check 'SHA256SUMS is complete and every hash matches' (
    $shaSumsCount -eq $manifestRelative.Count -and
    $shaFileFailures.Count -eq 0
) @{
    entries = $shaSumsCount
    failures = @($shaFileFailures)
}

$forbidden = $actualRelative | Where-Object { Test-ForbiddenRelativePath $_ }
Add-Check 'forbidden files and credentials are absent' (@($forbidden).Count -eq 0) @($forbidden)

$modelPath = Join-Path $extractedArchive '06_模型制品\best.onnx'
$modelManifestPath = Join-Path $extractedArchive '06_模型制品\model_manifest.json'
$mappingPath = Join-Path $extractedArchive '06_模型制品\class_mapping.json'
$model = Get-Item -LiteralPath $modelPath
$modelSha = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
$modelManifest = Get-Content -Raw -LiteralPath $modelManifestPath | ConvertFrom-Json
$mapping = Get-Content -Raw -LiteralPath $mappingPath | ConvertFrom-Json
Add-Check 'best.onnx size and SHA match frozen contract' (
    $model.Length -eq 37927827 -and
    $modelSha -eq $expectedModelSha -and
    [string]$modelManifest.artifact.sha256 -eq $modelSha -and
    [string]$manifest.model.sha256 -eq $modelSha
) @{
    size_bytes = $model.Length
    sha256 = $modelSha
    manifest_sha256 = $modelManifest.artifact.sha256
}
Add-Check 'model manifest shape and native class are exact' (
    @($modelManifest.input.shape) -join ',' -eq '1,3,640,640' -and
    @($modelManifest.output.shape) -join ',' -eq '1,5,8400' -and
    @($modelManifest.classes) -join ',' -eq 'litter'
) @{
    input = @($modelManifest.input.shape)
    output = @($modelManifest.output.shape)
    classes = @($modelManifest.classes)
}

$onnxLoad = & $pythonPath -c @'
import json
import onnxruntime as ort
path = r"__MODEL_PATH__"
session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
print(json.dumps({
    "providers": session.get_providers(),
    "inputs": [[i.name, [int(d) if isinstance(d, int) else str(d) for d in i.shape], i.type] for i in session.get_inputs()],
    "outputs": [[o.name, [int(d) if isinstance(d, int) else str(d) for d in o.shape], o.type] for o in session.get_outputs()],
}, ensure_ascii=False))
'@.Replace('__MODEL_PATH__', $modelPath)
$onnxInfo = $onnxLoad | ConvertFrom-Json
$runtimeInputShape = @($onnxInfo.inputs[0][1]) -join ','
$runtimeOutputShape = @($onnxInfo.outputs[0][1]) -join ','
Add-Check 'CPU ONNX Runtime loads exact input and output shapes' (
    @($onnxInfo.providers) -contains 'CPUExecutionProvider' -and
    $runtimeInputShape -eq '1,3,640,640' -and
    $runtimeOutputShape -eq '1,5,8400'
) @{
    providers = @($onnxInfo.providers)
    input_shape = $runtimeInputShape
    output_shape = $runtimeOutputShape
}

$acceptance = Get-Content -Raw -LiteralPath (Join-Path $extractedArchive '02_自动化证据\model-validation\acceptance-summary.json') | ConvertFrom-Json
$acceptanceChecks = @($acceptance.checks)
$acceptancePassed = @($acceptanceChecks | Where-Object { $_.passed -eq $true }).Count
Add-Check 'ONNX acceptance is 35/35 with process stopped' (
    $acceptance.passed -eq $true -and
    [int]$acceptance.failure_count -eq 0 -and
    [string]$acceptance.mode -eq 'real' -and
    $acceptance.simulated_allowed -eq $false -and
    $acceptanceChecks.Count -eq 35 -and
    $acceptancePassed -eq 35 -and
    $acceptance.process_stopped -eq $true -and
    [int]$manifest.runtime_validation.checks -eq 35 -and
    $manifest.runtime_validation.process_stopped -eq $true
) @{
    passed = $acceptance.passed
    failures = $acceptance.failure_count
    mode = $acceptance.mode
    simulated_allowed = $acceptance.simulated_allowed
    checks = $acceptanceChecks.Count
    passed_checks = $acceptancePassed
    process_stopped = $acceptance.process_stopped
}

Add-Check 'class mapping requires review and fails closed' (
    [string]$mapping.mapping_version -eq '1' -and
    [string]$mapping.unknown_class_policy -eq 'fail_closed' -and
    @($mapping.rules).Count -eq 1 -and
    [string]$mapping.rules[0].model_class -eq 'litter' -and
    [string]$mapping.rules[0].contract_class -eq 'other' -and
    [string]$mapping.rules[0].mapping_rule -eq 'litter_to_other_review_required' -and
    $mapping.rules[0].review_required -eq $true -and
    [string]$modelManifest.contract.mapping_manifest.path -eq 'class_mapping.json' -and
    [string]$modelManifest.contract.mapping_manifest.mapping_version -eq '1' -and
    [string]$modelManifest.contract.mapping_manifest.mapping_rule -eq 'litter_to_other_review_required' -and
    $modelManifest.contract.mapping_manifest.review_required -eq $true -and
    [string]$manifest.class_mapping.mapping_version -eq '1' -and
    [string]$manifest.class_mapping.mapping_rule -eq 'litter_to_other_review_required' -and
    $manifest.class_mapping.review_required -eq $true
) @{
    mapping_version = $mapping.mapping_version
    model_class = $mapping.rules[0].model_class
    contract_class = $mapping.rules[0].contract_class
    review_required = $mapping.rules[0].review_required
    unknown_class_policy = $mapping.unknown_class_policy
}

$junit = [xml](Get-Content -Raw -LiteralPath (Join-Path $extractedArchive '02_自动化证据\v4-regression\backend-pytest.xml'))
$suite = $junit.testsuites.testsuite
$junitTests = [int]$suite.tests
$junitSkipped = [int]$suite.skipped
$junitFailures = [int]$suite.failures
$junitErrors = [int]$suite.errors
$junitPassed = $junitTests - $junitSkipped - $junitFailures - $junitErrors
Add-Check 'v4 backend JUnit is 1181/1164/17/0/0' (
    $junitTests -eq 1181 -and
    $junitPassed -eq 1164 -and
    $junitSkipped -eq 17 -and
    $junitFailures -eq 0 -and
    $junitErrors -eq 0 -and
    [int]$manifest.backend_tests.current_v4_local.collected -eq 1181 -and
    [int]$manifest.backend_tests.current_v4_local.passed -eq 1164 -and
    [int]$manifest.backend_tests.current_v4_local.skipped -eq 17 -and
    [int]$manifest.backend_tests.historical_real_database.passed -eq 1137 -and
    [int]$manifest.backend_tests.historical_real_database.skipped -eq 0
) @{
    collected = $junitTests
    passed = $junitPassed
    skipped = $junitSkipped
    failures = $junitFailures
    errors = $junitErrors
    duration_seconds = [double]$suite.time
}

$frontendLint = Get-Content -Raw -LiteralPath (Join-Path $extractedArchive '02_自动化证据\v4-regression\frontend-lint.log')
$frontendBuild = Get-Content -Raw -LiteralPath (Join-Path $extractedArchive '02_自动化证据\v4-regression\frontend-build.log')
Add-Check 'frontend lint and production build evidence passed' (
    -not [string]::IsNullOrWhiteSpace($frontendLint) -and
    $frontendBuild -match 'built in' -and
    $frontendBuild -match '3,?861 modules' -and
    $manifest.frontend_validation.lint_passed -eq $true -and
    $manifest.frontend_validation.production_build_passed -eq $true
) @{
    lint_chars = $frontendLint.Length
    build_has_built_in = ($frontendBuild -match 'built in')
    build_has_3861_modules = ($frontendBuild -match '3,?861 modules')
}

$contractSelftest = Get-Content -Raw -LiteralPath (Join-Path $extractedArchive '02_自动化证据\contract-selftest\selftest_result.txt')
Add-Check 'contract defect-injection self-test caught 12/12' (
    $contractSelftest -match '注入项总数\s*:\s*12' -and
    $contractSelftest -match '成功捕获\s*:\s*12' -and
    $contractSelftest -match '未被捕获\s*:\s*0' -and
    $contractSelftest -match '锚点失效\s*:\s*0' -and
    [int]$manifest.contract_selftest.injected_defects -eq 12 -and
    [int]$manifest.contract_selftest.caught -eq 12 -and
    [int]$manifest.contract_selftest.missed -eq 0
) @{
    injected = 12
    caught = 12
    missed = 0
    anchor_failures = 0
}

$metricPath = Join-Path $extractedArchive '07_指标\public_floatwaste_yolo11_onnx640_seed0_best.json'
$metric = Get-Content -Raw -LiteralPath $metricPath | ConvertFrom-Json
$metricSha = (Get-FileHash -LiteralPath $metricPath -Algorithm SHA256).Hash.ToLowerInvariant()
Add-Check 'current metric report binds to delivered ONNX' (
    [string]$metric.channel.weights_sha256 -eq $modelSha -and
    [int]$metric.channel.imgsz -eq 640 -and
    [double]$metric.metrics.headline.mAP50 -eq 0.4782 -and
    [double]$metric.metrics.headline.mAP50_95 -eq 0.2995 -and
    $metricSha -eq 'd7a4b18b425500e78452a4a989cc79ca9225722bb623622364fa0e0c1623363f'
) @{
    weights_sha256 = $metric.channel.weights_sha256
    imgsz = $metric.channel.imgsz
    map50 = $metric.metrics.headline.mAP50
    map50_95 = $metric.metrics.headline.mAP50_95
    report_sha256 = $metricSha
}

$v3Sha = (Get-FileHash -LiteralPath $v3Zip -Algorithm SHA256).Hash.ToLowerInvariant()
$v3Sidecar = ((Get-Content -Raw -LiteralPath $v3ShaPath) -split '\s+', 2)[0].ToLowerInvariant()
$v3Entries = @(Get-ZipEntryNames $v3Zip)
$v3EntriesSha = Get-StringSha256 $v3Entries
Add-Check 'v3 archive is unchanged and preserved' (
    $v3Sha -eq $expectedV3Sha -and
    $v3Sidecar -eq $expectedV3Sha -and
    [string]$manifest.v3_preservation.zip_entry_names_sha256_before -eq $v3EntriesSha -and
    $manifest.v3_preservation.unchanged -eq $true
) @{
    sha256 = $v3Sha
    entry_count = $v3Entries.Count
    entry_names_sha256 = $v3EntriesSha
}

$passed = $failures.Count -eq 0
$result = [ordered]@{
    generated_at = [DateTimeOffset]::Now.ToString('o')
    generated_timezone = 'Asia/Shanghai'
    archive_name = $ArchiveName
    zip_path = $zipPath
    zip_sha256 = $zipSha
    zip_size_bytes = (Get-Item -LiteralPath $zipPath).Length
    passed = $passed
    failure_count = $failures.Count
    failures = @($failures)
    check_count = $checks.Count
    passed_check_count = @($checks | Where-Object { $_.passed -eq $true }).Count
    checks = @($checks)
    manifest_file_count = [int]$manifest.file_count
    extracted_file_count = $actualPayload.Count
    model_sha256 = $modelSha
    backend_tests = @{
        collected = $junitTests
        passed = $junitPassed
        skipped = $junitSkipped
        failures = $junitFailures
        errors = $junitErrors
    }
    onnx_acceptance = @{
        checks = $acceptanceChecks.Count
        passed_checks = $acceptancePassed
        failures = [int]$acceptance.failure_count
        process_stopped = $acceptance.process_stopped
    }
    mapping = @{
        mapping_version = [string]$mapping.mapping_version
        rule = [string]$mapping.rules[0].mapping_rule
        review_required = $mapping.rules[0].review_required
        unknown_class_policy = [string]$mapping.unknown_class_policy
    }
    v3_sha256 = $v3Sha
    v3_unchanged = $true
}

$markdownLines = @(
    '# v4 存档独立验收报告',
    '',
    "- 验收时间：$($result.generated_at)",
    "- 存档：``$ArchiveName.zip``",
    "- ZIP SHA-256：``$zipSha``",
    "- ZIP 大小：$($result.zip_size_bytes) bytes",
    "- 结果：**$($checks.Count - $failures.Count)/$($checks.Count) checks passed**",
    "- 失败数：$($failures.Count)",
    "- 模型 SHA-256：``$modelSha``",
    "- ONNX 验收：$acceptancePassed/$($acceptanceChecks.Count) passed，process_stopped=$($acceptance.process_stopped)",
    "- 后端回归：$junitTests collected / $junitPassed passed / $junitSkipped skipped / $junitFailures failed / $junitErrors errors",
    "- 映射：version=$($mapping.mapping_version)，rule=$($mapping.rules[0].mapping_rule)，review_required=$($mapping.rules[0].review_required)",
    "- v3 SHA-256：``$v3Sha``，未改动=$true",
    '',
    '## 检查明细',
    '',
    '| 检查 | 结果 | 详情 |',
    '| --- | --- | --- |'
)
foreach ($check in $checks) {
    $detailJson = ConvertTo-Json -InputObject $check.detail -Compress -Depth 8
    $detail = ([string]$detailJson).Replace('|', '\|').Replace("`r", ' ').Replace("`n", ' ')
    $status = if ($check.passed) { 'PASS' } else { 'FAIL' }
    $markdownLines += "| $($check.name.Replace('|', '\|')) | $status | $detail |"
}
$markdownLines += @(
    '',
    '## 声明边界',
    '',
    '本报告只验证存档完整性、模型可加载、契约一致性、回归证据和映射失败关闭。它不证明四类原生模型、真实设备视频、真机弱网、连江现场精度、外部试点、正式许可或获奖结果。'
)

try {
    [System.IO.File]::WriteAllText(
        $jsonResultPath,
        ($result | ConvertTo-Json -Depth 30) + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )
    [System.IO.File]::WriteAllText(
        $markdownResultPath,
        ($markdownLines -join [Environment]::NewLine) + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )
}
finally {
    if (Test-Path -LiteralPath $extractPath) {
        $cleanupTarget = [System.IO.Path]::GetFullPath($extractPath)
        Assert-ChildPath $verificationRoot $cleanupTarget
        Remove-Item -LiteralPath $cleanupTarget -Recurse -Force
    }
}

if (-not $passed) {
    throw "v4 archive verification failed with $($failures.Count) failure(s). See $jsonResultPath"
}

Write-Host "[PASS] v4 archive verification completed: $jsonResultPath" -ForegroundColor Green
$result | ConvertTo-Json -Depth 8
