[CmdletBinding()]
param(
    [string]$ArchiveName = '2026-11-21_4C2027_整改终验_v3'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$archiveRoot = Join-Path $root '项目文档\存档'
$target = Join-Path $archiveRoot $ArchiveName
$zipPath = Join-Path $archiveRoot "$ArchiveName.zip"
$zipHashPath = "$zipPath.sha256"
$v2 = Join-Path $archiveRoot '2026-11-21_4C2027_整改终验_v2'

$resolvedRoot = [System.IO.Path]::GetFullPath($archiveRoot)
$resolvedTarget = [System.IO.Path]::GetFullPath($target)
$resolvedZip = [System.IO.Path]::GetFullPath($zipPath)
if (-not $resolvedTarget.StartsWith($resolvedRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Target escapes archive root: $resolvedTarget"
}
if (-not $resolvedZip.StartsWith($resolvedRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "ZIP target escapes archive root: $resolvedZip"
}
if ($ArchiveName -ne '2026-11-21_4C2027_整改终验_v3') {
    throw "Unexpected archive name: $ArchiveName"
}
if (Test-Path -LiteralPath $zipPath) {
    throw "Refusing to overwrite existing ZIP: $zipPath"
}
if (-not (Test-Path -LiteralPath $target -PathType Container)) {
    throw "Target directory with archive README must exist first: $target"
}
if (-not (Test-Path -LiteralPath $v2 -PathType Container)) {
    throw "v2 evidence source is missing: $v2"
}

function Copy-One {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination
    )
    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
        throw "Required source file is missing: $Source"
    }
    $parent = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
}

function Copy-Tree {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination
    )
    if (-not (Test-Path -LiteralPath $Source -PathType Container)) {
        throw "Required source directory is missing: $Source"
    }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    Copy-Item -Path (Join-Path $Source '*') -Destination $Destination -Recurse -Force
}

# Current review documents.
$docs = @(
    @{ Name = '计算机设计大赛_软件开发_国一优化书.md'; Source = '项目文档\计算机设计大赛_软件开发_国一优化书.md' },
    @{ Name = '评委与产品经理双视角分析.md'; Source = '项目文档\评委与产品经理双视角分析.md' },
    @{ Name = '参赛证据总览.md'; Source = '项目文档\参赛证据总览.md' },
    @{ Name = '探海灵眸_产品完整性分析.md'; Source = '项目文档\探海灵眸_产品完整性分析.md' },
    @{ Name = '探海灵眸_治理智能体叙事基线.md'; Source = '项目文档\探海灵眸_治理智能体叙事基线.md' },
    @{ Name = '项目续接卡.md'; Source = '项目文档\项目续接卡.md' },
    @{ Name = 'public-floatwaste-benchmark.md'; Source = 'docs\competitions\public-floatwaste-benchmark.md' },
    @{ Name = 'deployment.md'; Source = 'docs\deployment.md' },
    @{ Name = 'software-design.md'; Source = 'docs\software-design.md' }
)
foreach ($doc in $docs) {
    Copy-One (Join-Path $root $doc.Source) (Join-Path $target "01_优化与评审\$($doc.Name)")
}

# Reuse the already-verified v2 evidence payload, then supersede model status with v3 evidence.
Copy-Tree (Join-Path $v2 '02_自动化证据') (Join-Path $target '02_自动化证据')
Copy-Tree (Join-Path $root 'artifacts\model-validation') (Join-Path $target '02_自动化证据\model-validation')

# Key scripts and the exact model integration surface.
$scripts = @(
    @{ Name = 'preflight.ps1'; Source = 'scripts\preflight.ps1' },
    @{ Name = 'validate_onnx_service.ps1'; Source = 'scripts\validate_onnx_service.ps1' },
    @{ Name = 'validate_ai_proxy.py'; Source = 'scripts\validate_ai_proxy.py' },
    @{ Name = 'export_onnx.py'; Source = 'ml\scripts\export_onnx.py' },
    @{ Name = 'evaluate_public_litter.py'; Source = 'ml\scripts\evaluate_public_litter.py' },
    @{ Name = 'test_ai_postprocess.py'; Source = 'backend\tests\test_ai_postprocess.py' },
    @{ Name = 'ai_server.py'; Source = 'backend\app\services\ai\server.py' },
    @{ Name = 'ai_api.py'; Source = 'backend\app\api\v1\ai.py' }
)
foreach ($script in $scripts) {
    Copy-One (Join-Path $root $script.Source) (Join-Path $target "03_关键脚本\$($script.Name)")
}

$composeFiles = @('docker-compose.demo.yml', 'docker-compose.prod.yml', 'docker-compose.yml')
foreach ($file in $composeFiles) {
    Copy-One (Join-Path $root $file) (Join-Path $target "04_Demo_Compose\$file")
}

# The actual model is mandatory. Never substitute a manifest-only package.
Copy-One (Join-Path $root 'ml\models\best.onnx') (Join-Path $target '05_模型制品\best.onnx')
Copy-One (Join-Path $root 'ml\models\model_manifest.json') (Join-Path $target '05_模型制品\model_manifest.json')
Copy-One (Join-Path $root 'ml\models\README.md') (Join-Path $target '05_模型制品\README.md')

$metricFiles = @(
    'public_floatwaste_yolo11_onnx640_seed0_best.json',
    'public_floatwaste_yolo11_test_seed0_best.json',
    'public_floatwaste_yolo11_test_seed1_best.json',
    'public_floatwaste_yolo11_test_seed2_best.json',
    'seed_repeat_summary.json',
    'public_floatwaste_world_test_imgsz960.json'
)
foreach ($file in $metricFiles) {
    Copy-One (Join-Path $root "artifacts\metrics\$file") (Join-Path $target "06_指标\$file")
}

$forbidden = Get-ChildItem -LiteralPath $target -Recurse -Force | Where-Object {
    -not $_.PSIsContainer -and (
        $_.Name -match '\.pt$' -or
        $_.Name -match '^\.env' -or
        $_.Name -in @('admin-storage.json', 'viewer-storage.json', 'simulation-admin-state.json') -or
        $_.FullName -match '[\\/]node_modules[\\/]' -or
        $_.FullName -match '[\\/]\.demo[\\/]' -or
        $_.FullName -match '[\\/]__pycache__[\\/]' -or
        $_.Name -match '\.(pyc|pyo)$'
    )
}
if ($forbidden) {
    $paths = ($forbidden | Select-Object -ExpandProperty FullName) -join "`n"
    throw "Forbidden archive payload found:`n$paths"
}

$model = Get-Item -LiteralPath (Join-Path $target '05_模型制品\best.onnx')
$manifestData = Get-Content -Raw -LiteralPath (Join-Path $target '05_模型制品\model_manifest.json') | ConvertFrom-Json
if ($model.Length -ne 37927827) {
    throw "Unexpected ONNX size: $($model.Length)"
}
$modelSha = (Get-FileHash -LiteralPath $model.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
if ($modelSha -ne [string]$manifestData.artifact.sha256) {
    throw "ONNX SHA does not match manifest"
}

$acceptancePath = Join-Path $target '02_自动化证据\model-validation\acceptance-summary.json'
$acceptance = Get-Content -Raw -LiteralPath $acceptancePath | ConvertFrom-Json
$passedChecks = @($acceptance.checks | Where-Object { $_.passed -eq $true }).Count
if ($acceptance.passed -ne $true -or [int]$acceptance.failure_count -ne 0 -or @($acceptance.checks).Count -ne 25 -or $passedChecks -ne 25) {
    throw "Model acceptance summary is not 25/25 passed"
}

$payloadFiles = Get-ChildItem -LiteralPath $target -Recurse -File |
    Where-Object { $_.Name -notin @('manifest.json', 'SHA256SUMS.txt') } |
    Sort-Object FullName

$fileEntries = foreach ($file in $payloadFiles) {
    $relative = [System.IO.Path]::GetRelativePath($target, $file.FullName).Replace('\', '/')
    [ordered]@{
        path = $relative
        size_bytes = $file.Length
        sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}

$head = (& git -C $root rev-parse HEAD).Trim()
$branch = (& git -C $root branch --show-current).Trim()
$manifest = [ordered]@{
    archive_name = $ArchiveName
    generated_at = [DateTimeOffset]::Now.ToString('o')
    generated_timezone = 'Asia/Shanghai'
    project = '探海灵眸 Oceanus'
    competition = '中国大学生计算机设计大赛 - 软件开发赛道'
    branch = $branch
    head = $head
    snapshot_type = 'worktree_snapshot_over_head'
    release_commit = $false
    archive_kind = 'review_verification_and_real_onnx_evidence_v3'
    contains_full_source = $false
    score = [ordered]@{
        internal_simulation = '89-90/100'
        midpoint = 90
        official = $false
        award_guarantee = $false
    }
    evidence_level = 'E1'
    model = [ordered]@{
        path = '05_模型制品/best.onnx'
        size_bytes = $model.Length
        sha256 = $modelSha
        manifest_path = '05_模型制品/model_manifest.json'
        native_classes = @('litter')
        input_shape = @(1, 3, 640, 640)
        output_shape = @(1, 5, 8400)
        mode = 'real'
        simulated_allowed = $false
    }
    metrics = [ordered]@{
        current_onnx_640 = [ordered]@{
            dataset = 'SC-FloatWaste official val subset'
            images = 400
            boxes = 1490
            map50 = 0.4782
            map50_95 = 0.2995
            best_f1 = 0.5174
            best_f1_confidence = 0.4486
            precision = 0.5778
            recall = 0.4685
            report = '06_指标/public_floatwaste_yolo11_onnx640_seed0_best.json'
            report_sha256 = 'd7a4b18b425500e78452a4a989cc79ca9225722bb623622364fa0e0c1623363f'
        }
        historical_pytorch_1280 = [ordered]@{
            map50 = 0.482
            map50_95 = 0.3181
            best_f1 = 0.5161
            boundary = 'historical_only'
        }
        three_seed_research = [ordered]@{
            map50 = 0.4913
            map50_std = 0.0121
            map50_95 = 0.3276
            map50_95_std = 0.0171
            best_f1 = 0.5281
            best_f1_std = 0.016
            boundary = 'research_summary_not_current_artifact'
        }
    }
    runtime_validation = [ordered]@{
        passed = $true
        checks = 25
        failures = 0
        mode = 'real'
        simulated_allowed = $false
        manifest_contract = 'strict'
        backend = 'onnxruntime:CPUExecutionProvider'
        backend_proxy_reachable = $true
        process_stopped = $true
        evidence = '02_自动化证据/model-validation/acceptance-summary.json'
    }
    limitations = @(
        '原生模型仅单类 litter，四类业务映射未完成端到端验收',
        '缺真实摄像头、RTSP 视频、无人船和嵌入式设备精度验收',
        '缺连江现场、真实海域、真机弱网和外部业务单位确认',
        '缺 clean release、第二台环境复跑、秘密扫描、依赖漏洞扫描和许可复核'
    )
    exclusions = @(
        'best.pt',
        'training-data',
        '.env',
        '.demo',
        'browser-storage',
        'node_modules',
        'cache'
    )
    file_count = @($fileEntries).Count
    total_bytes = ($payloadFiles | Measure-Object Length -Sum).Sum
    files = @($fileEntries)
}

$manifestJson = $manifest | ConvertTo-Json -Depth 40
[System.IO.File]::WriteAllText(
    (Join-Path $target 'manifest.json'),
    $manifestJson + [Environment]::NewLine,
    [System.Text.UTF8Encoding]::new($false)
)

$shaLines = foreach ($entry in $fileEntries) {
    "$($entry.sha256)  $($entry.path)"
}
[System.IO.File]::WriteAllText(
    (Join-Path $target 'SHA256SUMS.txt'),
    ($shaLines -join [Environment]::NewLine) + [Environment]::NewLine,
    [System.Text.UTF8Encoding]::new($false)
)

Compress-Archive -LiteralPath $target -DestinationPath $zipPath -CompressionLevel Optimal
$zipSha = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText(
    $zipHashPath,
    "$zipSha  $ArchiveName.zip" + [Environment]::NewLine,
    [System.Text.UTF8Encoding]::new($false)
)

[pscustomobject]@{
    archive = $target
    zip = $zipPath
    file_count = @($fileEntries).Count
    total_bytes = ($payloadFiles | Measure-Object Length -Sum).Sum
    zip_size_bytes = (Get-Item -LiteralPath $zipPath).Length
    zip_sha256 = $zipSha
    model_sha256 = $modelSha
} | ConvertTo-Json -Depth 5
