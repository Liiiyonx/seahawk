[CmdletBinding()]
param(
    [string]$ArchiveName = '2026-11-22_4C2027_全链路优化_v4',
    [switch]$ReplaceExisting
)

$ErrorActionPreference = 'Stop'

$expectedArchiveName = '2026-11-22_4C2027_全链路优化_v4'
$v3ArchiveName = '2026-11-21_4C2027_整改终验_v3'
$expectedV3Sha = '9d685396558ca55f744d03c9fcc831da33bbd99689313fb49d73a9fe5e178f3c'
$expectedModelSha = '1e737054e2208d9999c21ca5411e63f74712f7a10f6388245065ca61f2a9176d'

$root = Split-Path -Parent $PSScriptRoot
$archiveRoot = Join-Path $root '项目文档\存档'
$v3Zip = Join-Path $archiveRoot "$v3ArchiveName.zip"
$v3ShaPath = "$v3Zip.sha256"
$zipPath = Join-Path $archiveRoot "$ArchiveName.zip"
$zipShaPath = "$zipPath.sha256"
$buildRoot = Join-Path $root 'artifacts\archive-build'
$stageRoot = Join-Path $buildRoot $ArchiveName
$tempZipPath = Join-Path $buildRoot "$ArchiveName.prebuild.zip"

if ($ArchiveName -ne $expectedArchiveName) {
    throw "Unexpected archive name: $ArchiveName"
}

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

function Test-ExcludedPath {
    param([string]$RelativePath)
    $normalized = $RelativePath.Replace('/', '\')
    return (
        $normalized -match '(^|\\)\.env($|\.)' -or
        $normalized -match '(^|\\)best\.pt$' -or
        $normalized -match '\.pt$' -or
        $normalized -match '(^|\\)node_modules(\\|$)' -or
        $normalized -match '(^|\\)__pycache__(\\|$)' -or
        $normalized -match '(^|\\)\.demo(\\|$)' -or
        $normalized -match '(^|\\)\.cache(\\|$)' -or
        $normalized -match '(^|\\)cache(\\|$)' -or
        $normalized -match '(^|\\)\.pytest_cache(\\|$)' -or
        $normalized -match '(^|\\)dist(\\|$)' -or
        $normalized -match '(^|\\)coverage(\\|$)' -or
        $normalized -match '(^|\\)admin-storage\.json$' -or
        $normalized -match '(^|\\)viewer-storage\.json$' -or
        $normalized -match '(^|\\)simulation-admin-state\.json$' -or
        $normalized -match '\.(pyc|pyo|pyd|tmp|temp|log\.tmp)$'
    )
}

function Test-ArchiveMetadataRelativePath {
    param([string]$RelativePath)
    $normalized = $RelativePath.Replace('\', '/')
    return $normalized -in @('manifest.json', 'SHA256SUMS.txt')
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

function Copy-FilteredTree {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination
    )
    if (-not (Test-Path -LiteralPath $Source -PathType Container)) {
        throw "Required source directory is missing: $Source"
    }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    $sourceFull = [System.IO.Path]::GetFullPath($Source)
    foreach ($file in Get-ChildItem -LiteralPath $Source -Recurse -File -Force) {
        $relative = [System.IO.Path]::GetRelativePath($sourceFull, $file.FullName)
        if (Test-ExcludedPath $relative) {
            continue
        }
        $target = Join-Path $Destination $relative
        $parent = Split-Path -Parent $target
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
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

if (-not (Test-Path -LiteralPath $v3Zip -PathType Leaf)) {
    throw "Required v3 ZIP is missing: $v3Zip"
}
if (-not (Test-Path -LiteralPath $v3ShaPath -PathType Leaf)) {
    throw "Required v3 ZIP SHA sidecar is missing: $v3ShaPath"
}

$resolvedArchiveRoot = [System.IO.Path]::GetFullPath($archiveRoot)
$existingOutputs = @($zipPath, $zipShaPath) | Where-Object { Test-Path -LiteralPath $_ }
if ($existingOutputs.Count -gt 0) {
    if (-not $ReplaceExisting) {
        throw "Refusing to overwrite generated v4 outputs without -ReplaceExisting: $($existingOutputs -join '; ')"
    }
    foreach ($existingOutput in $existingOutputs) {
        Assert-ChildPath $resolvedArchiveRoot $existingOutput
        if (-not (Test-Path -LiteralPath $existingOutput -PathType Leaf)) {
            throw "Expected generated v4 output is not a file: $existingOutput"
        }
        Remove-Item -LiteralPath $existingOutput -Force
    }
}

$v3ShaBefore = (Get-FileHash -LiteralPath $v3Zip -Algorithm SHA256).Hash.ToLowerInvariant()
$v3SidecarBefore = ((Get-Content -Raw -LiteralPath $v3ShaPath) -split '\s+', 2)[0].ToLowerInvariant()
$v3EntriesBefore = @(Get-ZipEntryNames $v3Zip)
$v3EntriesShaBefore = Get-StringSha256 $v3EntriesBefore
if ($v3ShaBefore -ne $expectedV3Sha -or $v3SidecarBefore -ne $expectedV3Sha) {
    throw "v3 ZIP is not the frozen verifier baseline"
}

Assert-ChildPath $buildRoot $stageRoot
New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
if (Test-Path -LiteralPath $stageRoot) {
    $cleanupTarget = [System.IO.Path]::GetFullPath($stageRoot)
    Assert-ChildPath $buildRoot $cleanupTarget
    Remove-Item -LiteralPath $cleanupTarget -Recurse -Force
}
New-Item -ItemType Directory -Path $stageRoot -Force | Out-Null

try {
    $docs = @(
        @{ Source = '项目文档\计算机设计大赛_软件开发_国一优化书.md'; Destination = '01_优化与评审\计算机设计大赛_软件开发_国一优化书.md' },
        @{ Source = '项目文档\评委与产品经理双视角分析.md'; Destination = '01_优化与评审\评委与产品经理双视角分析.md' },
        @{ Source = '项目文档\参赛证据总览.md'; Destination = '01_优化与评审\参赛证据总览.md' },
        @{ Source = '项目文档\项目续接卡.md'; Destination = '01_优化与评审\项目续接卡.md' },
        @{ Source = '项目文档\探海灵眸_产品完整性分析.md'; Destination = '01_优化与评审\探海灵眸_产品完整性分析.md' },
        @{ Source = '项目文档\探海灵眸_治理智能体叙事基线.md'; Destination = '01_优化与评审\探海灵眸_治理智能体叙事基线.md' },
        @{ Source = '项目文档\4C2027-申报书素材包.docx'; Destination = '01_优化与评审\4C2027-申报书素材包.docx' },
        @{ Source = 'README.md'; Destination = '01_优化与评审\README.md' },
        @{ Source = 'docs\api.md'; Destination = '01_优化与评审\docs-api.md' },
        @{ Source = 'docs\architecture.md'; Destination = '01_优化与评审\docs-architecture.md' },
        @{ Source = 'docs\deployment.md'; Destination = '01_优化与评审\docs-deployment.md' },
        @{ Source = 'docs\software-design.md'; Destination = '01_优化与评审\docs-software-design.md' },
        @{ Source = 'docs\interface-authority.md'; Destination = '01_优化与评审\docs-interface-authority.md' },
        @{ Source = 'docs\competitions\public-floatwaste-benchmark.md'; Destination = '01_优化与评审\public-floatwaste-benchmark.md' }
    )
    foreach ($doc in $docs) {
        Copy-One (Join-Path $root $doc.Source) (Join-Path $stageRoot $doc.Destination)
    }

    Copy-FilteredTree (Join-Path $root 'artifacts\v4-regression') (Join-Path $stageRoot '02_自动化证据\v4-regression')
    Copy-FilteredTree (Join-Path $root 'artifacts\model-validation') (Join-Path $stageRoot '02_自动化证据\model-validation')

    $evidenceFiles = @(
        @{ Source = 'artifacts\backend-db-real\full-suite-with-db-pytest.xml'; Destination = '02_自动化证据\backend-db-real\full-suite-with-db-pytest.xml' },
        @{ Source = 'artifacts\backend-db-real\full-suite-with-db.log'; Destination = '02_自动化证据\backend-db-real\full-suite-with-db.log' },
        @{ Source = 'artifacts\browser-acceptance\latest.json'; Destination = '02_自动化证据\browser-acceptance\latest.json' },
        @{ Source = 'artifacts\browser-acceptance\reports-export.csv'; Destination = '02_自动化证据\browser-acceptance\reports-export.csv' },
        @{ Source = 'artifacts\browser-acceptance\tasks-export.csv'; Destination = '02_自动化证据\browser-acceptance\tasks-export.csv' },
        @{ Source = 'artifacts\ui-responsive\latest.json'; Destination = '02_自动化证据\ui-responsive\latest.json' },
        @{ Source = 'artifacts\mobile-viewport\latest.json'; Destination = '02_自动化证据\mobile-viewport\latest.json' },
        @{ Source = 'artifacts\governance-workflow\latest.json'; Destination = '02_自动化证据\governance-workflow\latest.json' },
        @{ Source = 'artifacts\governance-workflow\task-tsk_20261121_68e0f5-detail.png'; Destination = '02_自动化证据\governance-workflow\task-tsk_20261121_68e0f5-detail.png' },
        @{ Source = 'artifacts\governance-workflow\tasks-tsk_20261121_68e0f5.csv'; Destination = '02_自动化证据\governance-workflow\tasks-tsk_20261121_68e0f5.csv' },
        @{ Source = 'artifacts\approval-workflow\latest.json'; Destination = '02_自动化证据\approval-workflow\latest.json' },
        @{ Source = 'scripts\selftest_result.txt'; Destination = '02_自动化证据\contract-selftest\selftest_result.txt' }
    )
    foreach ($journal in $evidenceFiles) {
        Copy-One (Join-Path $root $journal.Source) (Join-Path $stageRoot $journal.Destination)
    }

    $scripts = @(
        'scripts\preflight.ps1',
        'scripts\validate_onnx_service.ps1',
        'scripts\validate_ai_proxy.py',
        'scripts\check_contract_drift.py',
        'scripts\selftest_contract_drift.py',
        'scripts\build_v4_archive.ps1',
        'scripts\verify_v4_archive.ps1',
        'ml\scripts\export_onnx.py',
        'ml\scripts\evaluate_public_litter.py',
        'backend\tests\test_model_class_mapping_manifest.py',
        'backend\tests\test_ai_proxy_api.py',
        'backend\tests\test_ai_postprocess.py'
    )
    foreach ($script in $scripts) {
        Copy-One (Join-Path $root $script) (Join-Path $stageRoot ('03_关键脚本\' + (Split-Path -Leaf $script)))
    }

    Copy-FilteredTree (Join-Path $root 'backend\app') (Join-Path $stageRoot '04_关键代码\backend\app')
    Copy-FilteredTree (Join-Path $root 'backend\tests') (Join-Path $stageRoot '04_关键代码\backend\tests')
    Copy-FilteredTree (Join-Path $root 'backend\db\init') (Join-Path $stageRoot '04_关键代码\backend\db\init')
    Copy-FilteredTree (Join-Path $root 'backend\alembic\versions') (Join-Path $stageRoot '04_关键代码\backend\alembic\versions')
    Copy-FilteredTree (Join-Path $root 'frontend\src') (Join-Path $stageRoot '04_关键代码\frontend\src')

    $backendRuntimeFiles = @(
        'backend\requirements.txt',
        'backend\requirements-ai.txt',
        'backend\Dockerfile',
        'backend\Dockerfile.ai'
    )
    foreach ($file in $backendRuntimeFiles) {
        if (Test-Path -LiteralPath (Join-Path $root $file) -PathType Leaf) {
            Copy-One (Join-Path $root $file) (Join-Path $stageRoot ('04_关键代码\' + $file))
        }
    }

    $frontendRuntimeFiles = @(
        'frontend\package.json',
        'frontend\package-lock.json',
        'frontend\vite.config.js',
        'frontend\eslint.config.js',
        'frontend\index.html',
        'frontend\nginx.conf',
        'frontend\Dockerfile'
    )
    foreach ($file in $frontendRuntimeFiles) {
        if (Test-Path -LiteralPath (Join-Path $root $file) -PathType Leaf) {
            Copy-One (Join-Path $root $file) (Join-Path $stageRoot ('04_关键代码\' + $file))
        }
    }

    $composeFiles = @(
        'docker-compose.yml',
        'docker-compose.prod.yml',
        'docker-compose.demo.yml'
    )
    foreach ($file in $composeFiles) {
        Copy-One (Join-Path $root $file) (Join-Path $stageRoot "05_Demo_Compose\$file")
    }

    Copy-One (Join-Path $root 'ml\models\best.onnx') (Join-Path $stageRoot '06_模型制品\best.onnx')
    Copy-One (Join-Path $root 'ml\models\model_manifest.json') (Join-Path $stageRoot '06_模型制品\model_manifest.json')
    Copy-One (Join-Path $root 'ml\models\class_mapping.json') (Join-Path $stageRoot '06_模型制品\class_mapping.json')
    Copy-One (Join-Path $root 'ml\models\README.md') (Join-Path $stageRoot '06_模型制品\README.md')
    if (Test-Path -LiteralPath (Join-Path $root 'ml\models\best.onnx.sha256') -PathType Leaf) {
        Copy-One (Join-Path $root 'ml\models\best.onnx.sha256') (Join-Path $stageRoot '06_模型制品\best.onnx.sha256')
    }

    $metricFiles = @(
        'public_floatwaste_yolo11_onnx640_seed0_best.json',
        'public_floatwaste_yolo11_test_seed0_best.json',
        'public_floatwaste_yolo11_test_seed1_best.json',
        'public_floatwaste_yolo11_test_seed2_best.json',
        'seed_repeat_summary.json',
        'public_floatwaste_world_test_imgsz960.json'
    )
    foreach ($file in $metricFiles) {
        Copy-One (Join-Path $root "artifacts\metrics\$file") (Join-Path $stageRoot "07_指标\$file")
    }

    $readmeText = @"
# 探海灵眸 Oceanus v4 全链路优化存档

本存档对应中国大学生计算机设计大赛软件开发赛道内部整改与证据复核。

- 快照性质：HEAD 之上的工作树快照，不是正式 release。
- 当前判断：具备较强国二竞争力，具备冲击国一的基础，不构成获奖承诺。
- 模型：真实单类 ONNX `litter`，CPU Runtime 验收 35/35 passed。
- 映射：`mapping_version=1`，`litter -> other`，强制人工复核，未知类别失败关闭。
- 回归：v4 本机 1181 collected / 1164 passed / 17 skipped / 0 failed；
  另保留 2026-11-21 真实数据库 1137 passed / 0 skipped 历史基线。
- 边界：四类原生模型、真实设备视频、真机弱网、现场精度、外部试点和正式许可复核仍未完成。

先阅读 `manifest.json`、`SHA256SUMS.txt` 和 `01_优化与评审/计算机设计大赛_软件开发_国一优化书.md` 第 16 章。
"@
    [System.IO.File]::WriteAllText(
        (Join-Path $stageRoot '00_README.md'),
        $readmeText + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )

    $forbidden = Get-ChildItem -LiteralPath $stageRoot -Recurse -File -Force | Where-Object {
        Test-ExcludedPath ([System.IO.Path]::GetRelativePath($stageRoot, $_.FullName))
    }
    if ($forbidden) {
        throw "Forbidden archive payload found: $(($forbidden | ForEach-Object FullName) -join '; ')"
    }

    $modelPath = Join-Path $stageRoot '06_模型制品\best.onnx'
    $model = Get-Item -LiteralPath $modelPath
    $modelSha = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $modelManifest = Get-Content -Raw -LiteralPath (Join-Path $stageRoot '06_模型制品\model_manifest.json') | ConvertFrom-Json
    $mapping = Get-Content -Raw -LiteralPath (Join-Path $stageRoot '06_模型制品\class_mapping.json') | ConvertFrom-Json
    if ($model.Length -ne 37927827 -or $modelSha -ne $expectedModelSha) {
        throw "ONNX artifact does not match the frozen model contract"
    }
    if ([string]$modelManifest.artifact.sha256 -ne $modelSha) {
        throw "model_manifest.json SHA does not match best.onnx"
    }
    if (@($modelManifest.classes) -join ',' -ne 'litter') {
        throw "Unexpected native model classes"
    }
    if (@($modelManifest.input.shape) -join ',' -ne '1,3,640,640' -or @($modelManifest.output.shape) -join ',' -ne '1,5,8400') {
        throw "Unexpected model input/output shape"
    }
    if ([string]$modelManifest.contract.mapping_manifest.path -ne 'class_mapping.json' -or
        [string]$modelManifest.contract.mapping_manifest.mapping_version -ne '1' -or
        [string]$modelManifest.contract.mapping_manifest.mapping_rule -ne 'litter_to_other_review_required' -or
        $modelManifest.contract.mapping_manifest.review_required -ne $true) {
        throw "model_manifest.json embedded mapping contract is inconsistent"
    }
    if ([string]$mapping.mapping_version -ne '1' -or
        [string]$mapping.unknown_class_policy -ne 'fail_closed' -or
        @($mapping.rules).Count -ne 1 -or
        [string]$mapping.rules[0].mapping_rule -ne 'litter_to_other_review_required' -or
        [string]$mapping.rules[0].model_class -ne 'litter' -or
        [string]$mapping.rules[0].contract_class -ne 'other' -or
        $mapping.rules[0].review_required -ne $true) {
        throw "class_mapping.json does not match the reviewed v4 mapping contract"
    }

    $acceptance = Get-Content -Raw -LiteralPath (Join-Path $stageRoot '02_自动化证据\model-validation\acceptance-summary.json') | ConvertFrom-Json
    $acceptanceChecks = @($acceptance.checks)
    $acceptancePassed = @($acceptanceChecks | Where-Object { $_.passed -eq $true }).Count
    if ($acceptance.passed -ne $true -or
        [int]$acceptance.failure_count -ne 0 -or
        [string]$acceptance.mode -ne 'real' -or
        $acceptance.simulated_allowed -ne $false -or
        $acceptanceChecks.Count -ne 35 -or
        $acceptancePassed -ne 35 -or
        $acceptance.process_stopped -ne $true) {
        throw "ONNX acceptance summary is not real-mode 35/35 passed with simulation disabled and process_stopped=true"
    }

    $junit = [xml](Get-Content -Raw -LiteralPath (Join-Path $stageRoot '02_自动化证据\v4-regression\backend-pytest.xml'))
    $suite = $junit.testsuites.testsuite
    $junitTests = [int]$suite.tests
    $junitSkipped = [int]$suite.skipped
    $junitFailures = [int]$suite.failures
    $junitErrors = [int]$suite.errors
    $junitPassed = $junitTests - $junitSkipped - $junitFailures - $junitErrors
    if ($junitTests -ne 1181 -or $junitPassed -ne 1164 -or $junitSkipped -ne 17 -or $junitFailures -ne 0 -or $junitErrors -ne 0) {
        throw "v4 backend JUnit does not match 1181/1164/17/0/0"
    }

    $frontendLint = Get-Content -Raw -LiteralPath (Join-Path $stageRoot '02_自动化证据\v4-regression\frontend-lint.log')
    $frontendBuild = Get-Content -Raw -LiteralPath (Join-Path $stageRoot '02_自动化证据\v4-regression\frontend-build.log')
    if ([string]::IsNullOrWhiteSpace($frontendLint) -or
        $frontendBuild -notmatch 'built in' -or
        $frontendBuild -notmatch '3,?861 modules') {
        throw "Frontend lint/build evidence is incomplete"
    }

    $contractSelftest = Get-Content -Raw -LiteralPath (Join-Path $stageRoot '02_自动化证据\contract-selftest\selftest_result.txt')
    if ($contractSelftest -notmatch '注入项总数\s*:\s*12' -or
        $contractSelftest -notmatch '成功捕获\s*:\s*12' -or
        $contractSelftest -notmatch '未被捕获\s*:\s*0' -or
        $contractSelftest -notmatch '锚点失效\s*:\s*0') {
        throw "Contract drift self-test evidence is incomplete"
    }

    Assert-ChildPath $resolvedArchiveRoot $zipPath

    $payloadFiles = Get-ChildItem -LiteralPath $stageRoot -Recurse -File -Force |
        Where-Object {
            $relative = [System.IO.Path]::GetRelativePath($stageRoot, $_.FullName)
            -not (Test-ArchiveMetadataRelativePath $relative)
        } |
        Sort-Object FullName
    $fileEntries = foreach ($file in $payloadFiles) {
        $relative = [System.IO.Path]::GetRelativePath($stageRoot, $file.FullName).Replace('\', '/')
        [ordered]@{
            path = $relative
            size_bytes = $file.Length
            sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }

    $head = (& git -C $root rev-parse HEAD).Trim()
    $headShort = (& git -C $root rev-parse --short=7 HEAD).Trim()
    $branch = (& git -C $root branch --show-current).Trim()
    $workingTreeFiles = @(& git -C $root status --porcelain)
    $manifest = [ordered]@{
        schema_version = '1.0'
        archive_name = $ArchiveName
        generated_at = [DateTimeOffset]::Now.ToString('o')
        generated_timezone = 'Asia/Shanghai'
        project = '探海灵眸 Oceanus'
        competition = '中国大学生计算机设计大赛 - 软件开发赛道'
        branch = $branch
        head = $head
        head_short = $headShort
        snapshot_type = 'worktree_snapshot_over_head'
        release = $false
        release_commit = $null
        working_tree_status_entry_count = $workingTreeFiles.Count
        archive_kind = 'full_chain_optimization_v4_verification'
        contains_source_scope = 'backend app/tests/db, frontend src/runtime config, ML integration, docs, evidence, model'
        score = [ordered]@{
            internal_simulation = '89-90/100'
            midpoint = 90
            official = $false
            award_guarantee = $false
            claim = 'strong national-second competitiveness and a national-first foundation'
        }
        evidence_level = 'E1'
        backend_tests = [ordered]@{
            current_v4_local = [ordered]@{
                environment = 'local_without_postgresql_postgis'
                collected = $junitTests
                passed = $junitPassed
                skipped = $junitSkipped
                failures = $junitFailures
                errors = $junitErrors
                duration_seconds = [double]$suite.time
                timestamp = [string]$suite.timestamp
                evidence = '02_自动化证据/v4-regression/backend-pytest.xml'
            }
            historical_real_database = [ordered]@{
                environment = 'real_postgresql_postgis'
                date = '2026-11-21'
                passed = 1137
                skipped = 0
                failures = 0
                errors = 0
                duration_seconds = 143.614
                evidence = '02_自动化证据/backend-db-real/full-suite-with-db-pytest.xml'
                boundary = 'historical_baseline_not_current_v4_local_run'
            }
        }
        frontend_validation = [ordered]@{
            lint_passed = $true
            production_build_passed = $true
            vite_version = '6.4.3'
            modules_transformed = 3861
            build_seconds = 9.71
            lint_evidence = '02_自动化证据/v4-regression/frontend-lint.log'
            build_evidence = '02_自动化证据/v4-regression/frontend-build.log'
        }
        contract_selftest = [ordered]@{
            injected_defects = 12
            caught = 12
            missed = 0
            anchor_failures = 0
            byte_level_restore_sha256_match = $true
            evidence = '02_自动化证据/contract-selftest/selftest_result.txt'
        }
        model = [ordered]@{
            path = '06_模型制品/best.onnx'
            size_bytes = $model.Length
            sha256 = $modelSha
            manifest_path = '06_模型制品/model_manifest.json'
            mapping_manifest_path = '06_模型制品/class_mapping.json'
            native_classes = @('litter')
            input_shape = @(1, 3, 640, 640)
            output_shape = @(1, 5, 8400)
            mode = 'real'
            simulated_allowed = $false
            runtime = 'onnxruntime:CPUExecutionProvider'
        }
        class_mapping = [ordered]@{
            mapping_version = '1'
            model_class = 'litter'
            contract_class = 'other'
            mapping_rule = 'litter_to_other_review_required'
            review_required = $true
            unknown_class_policy = 'fail_closed'
            evidence = '06_模型制品/class_mapping.json'
        }
        runtime_validation = [ordered]@{
            passed = $acceptance.passed
            checks = $acceptanceChecks.Count
            passed_checks = $acceptancePassed
            failures = [int]$acceptance.failure_count
            process_stopped = $acceptance.process_stopped
            mode = 'real'
            simulated_allowed = $false
            evidence = '02_自动化证据/model-validation/acceptance-summary.json'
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
                report = '07_指标/public_floatwaste_yolo11_onnx640_seed0_best.json'
                report_sha256 = 'd7a4b18b425500e78452a4a989cc79ca9225722bb623622364fa0e0c1623363f'
                boundary = 'public_dataset_only_not_field_or_device_accuracy'
            }
            historical_pytorch_1280 = [ordered]@{
                map50 = 0.482
                map50_95 = 0.3181
                best_f1 = 0.5161
                boundary = 'historical_only'
            }
        }
        v3_preservation = [ordered]@{
            archive_name = $v3ArchiveName
            sha256_before = $v3ShaBefore
            sha256_after = $null
            zip_entry_count_before = $v3EntriesBefore.Count
            zip_entry_count_after = $null
            zip_entry_names_sha256_before = $v3EntriesShaBefore
            zip_entry_names_sha256_after = $null
            unchanged = $null
        }
        limitations = @(
            '受控单类映射已完成，但真实事件链路尚未完成端到端验收',
            '原生四类模型与 foam/plastic/fishing_gear 分材质精度尚未验收',
            '缺真实摄像头、RTSP 视频、无人船和嵌入式设备精度验收',
            '缺连江现场、真实海域、真机弱网和外部业务单位确认',
            '缺 clean release、第二台环境复跑、秘密扫描、依赖漏洞扫描和许可复核',
            '当前模型上游 Ultralytics/YOLO11s 默认涉及 AGPL-3.0，正式分发前必须完成许可复核'
        )
        exclusions = @(
            'best.pt',
            'training-data',
            '.env*',
            '.demo',
            'browser-storage',
            'node_modules',
            'cache',
            '__pycache__',
            'v3-archive'
        )
        file_count = @($fileEntries).Count
        total_bytes = [long](($payloadFiles | Measure-Object Length -Sum).Sum)
        files = @($fileEntries)
    }

    $manifestJson = $manifest | ConvertTo-Json -Depth 50
    [System.IO.File]::WriteAllText(
        (Join-Path $stageRoot 'manifest.json'),
        $manifestJson + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )

    $shaLines = foreach ($entry in $fileEntries) {
        "$($entry.sha256)  $($entry.path)"
    }
    [System.IO.File]::WriteAllText(
        (Join-Path $stageRoot 'SHA256SUMS.txt'),
        ($shaLines -join [Environment]::NewLine) + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )

    $v3ShaBeforeCompress = (Get-FileHash -LiteralPath $v3Zip -Algorithm SHA256).Hash.ToLowerInvariant()
    $v3EntriesBeforeCompress = @(Get-ZipEntryNames $v3Zip)
    $v3EntriesShaBeforeCompress = Get-StringSha256 $v3EntriesBeforeCompress
    if ($v3ShaBeforeCompress -ne $v3ShaBefore -or $v3EntriesShaBeforeCompress -ne $v3EntriesShaBefore) {
        throw "v3 changed before v4 compression"
    }

    Assert-ChildPath $buildRoot $tempZipPath
    if (Test-Path -LiteralPath $tempZipPath) {
        Remove-Item -LiteralPath $tempZipPath -Force
    }

    # First pass proves v3 preservation before finalizing the manifest.
    Compress-Archive -LiteralPath $stageRoot -DestinationPath $tempZipPath -CompressionLevel Optimal

    $v3ShaAfterPrebuild = (Get-FileHash -LiteralPath $v3Zip -Algorithm SHA256).Hash.ToLowerInvariant()
    $v3EntriesAfterPrebuild = @(Get-ZipEntryNames $v3Zip)
    $v3EntriesShaAfterPrebuild = Get-StringSha256 $v3EntriesAfterPrebuild
    $v3UnchangedAfterPrebuild = (
        $v3ShaAfterPrebuild -eq $expectedV3Sha -and
        $v3EntriesAfterPrebuild.Count -eq $v3EntriesBefore.Count -and
        $v3EntriesShaAfterPrebuild -eq $v3EntriesShaBefore
    )
    if (-not $v3UnchangedAfterPrebuild) {
        throw "v3 changed during the v4 prebuild compression"
    }

    $manifest.v3_preservation.sha256_after = $v3ShaAfterPrebuild
    $manifest.v3_preservation.zip_entry_count_after = $v3EntriesAfterPrebuild.Count
    $manifest.v3_preservation.zip_entry_names_sha256_after = $v3EntriesShaAfterPrebuild
    $manifest.v3_preservation.unchanged = $true
    [System.IO.File]::WriteAllText(
        (Join-Path $stageRoot 'manifest.json'),
        (($manifest | ConvertTo-Json -Depth 50) + [Environment]::NewLine),
        [System.Text.UTF8Encoding]::new($false)
    )

    Remove-Item -LiteralPath $tempZipPath -Force
    Compress-Archive -LiteralPath $stageRoot -DestinationPath $zipPath -CompressionLevel Optimal

    $v3ShaAfter = (Get-FileHash -LiteralPath $v3Zip -Algorithm SHA256).Hash.ToLowerInvariant()
    $v3EntriesAfter = @(Get-ZipEntryNames $v3Zip)
    $v3EntriesShaAfter = Get-StringSha256 $v3EntriesAfter
    $v3Unchanged = (
        $v3ShaAfter -eq $expectedV3Sha -and
        $v3EntriesAfter.Count -eq $v3EntriesBefore.Count -and
        $v3EntriesShaAfter -eq $v3EntriesShaBefore
    )
    if (-not $v3Unchanged) {
        throw "v3 changed during final v4 compression"
    }

    $zipSha = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    [System.IO.File]::WriteAllText(
        $zipShaPath,
        "$zipSha  $ArchiveName.zip" + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )

    [pscustomobject]@{
        archive_name = $ArchiveName
        zip_path = $zipPath
        zip_size_bytes = (Get-Item -LiteralPath $zipPath).Length
        zip_sha256 = $zipSha
        payload_file_count = @($fileEntries).Count
        payload_total_bytes = [long](($payloadFiles | Measure-Object Length -Sum).Sum)
        model_sha256 = $modelSha
        backend_tests = '1181 collected / 1164 passed / 17 skipped / 0 failed / 0 errors'
        onnx_checks = '35/35 passed'
        v3_sha256 = $v3ShaAfter
        v3_unchanged = $v3Unchanged
    } | ConvertTo-Json -Depth 8
}
finally {
    if (Test-Path -LiteralPath $tempZipPath) {
        $cleanupTemp = [System.IO.Path]::GetFullPath($tempZipPath)
        Assert-ChildPath $buildRoot $cleanupTemp
        Remove-Item -LiteralPath $cleanupTemp -Force
    }
    if (Test-Path -LiteralPath $stageRoot) {
        $cleanupTarget = [System.IO.Path]::GetFullPath($stageRoot)
        Assert-ChildPath $buildRoot $cleanupTarget
        Remove-Item -LiteralPath $cleanupTarget -Recurse -Force
    }
}
