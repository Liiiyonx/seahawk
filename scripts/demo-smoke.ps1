[CmdletBinding()]
param(
    [string]$BaseUrl = 'http://127.0.0.1:8088',
    [int]$TimeoutSeconds = 180
)

$ErrorActionPreference = 'Stop'
$failures = [System.Collections.Generic.List[string]]::new()
$warnings = [System.Collections.Generic.List[string]]::new()

function Add-Pass([string]$Message) {
    Write-Host "[PASS] $Message" -ForegroundColor Green
}

function Add-Warn([string]$Message) {
    $script:warnings.Add($Message)
    Write-Host "[WARN] $Message" -ForegroundColor Yellow
}

function Add-Fail([string]$Message) {
    $script:failures.Add($Message)
    Write-Host "[FAIL] $Message" -ForegroundColor Red
}

function Invoke-Probe(
    [string]$Url,
    [string]$Method = 'Get',
    [hashtable]$Headers = @{},
    [string]$Body = $null
) {
    $request = $null
    $response = $null
    $responseStream = $null
    $reader = $null
    try {
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.Method = $Method.ToUpperInvariant()
        $request.Timeout = 20000
        $request.ReadWriteTimeout = 20000
        $request.Proxy = $null

        foreach ($key in $Headers.Keys) {
            $request.Headers.Add([string]$key, [string]$Headers[$key])
        }

        if ($PSBoundParameters.ContainsKey('Body') -and $null -ne $Body) {
            $bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($Body)
            $request.ContentType = 'application/json; charset=utf-8'
            $request.ContentLength = $bodyBytes.Length
            $requestStream = $request.GetRequestStream()
            try {
                $requestStream.Write($bodyBytes, 0, $bodyBytes.Length)
            } finally {
                $requestStream.Dispose()
            }
        }

        $response = $request.GetResponse()
        $responseStream = $response.GetResponseStream()
        $reader = [System.IO.StreamReader]::new($responseStream, [System.Text.Encoding]::UTF8)
        $content = $reader.ReadToEnd()
        return [pscustomobject]@{
            Ok = [int]$response.StatusCode -ge 200 -and [int]$response.StatusCode -lt 300
            Status = [int]$response.StatusCode
            Body = [string]$content
        }
    } catch [System.Net.WebException] {
        $webResponse = $_.Exception.Response
        if ($null -ne $webResponse) {
            try {
                $responseStream = $webResponse.GetResponseStream()
                $reader = [System.IO.StreamReader]::new(
                    $responseStream,
                    [System.Text.Encoding]::UTF8
                )
                $body = $reader.ReadToEnd()
            } catch {
                $body = $_.ErrorDetails.Message
            }
            return [pscustomobject]@{
                Ok = $false
                Status = [int]$webResponse.StatusCode
                Body = [string]$body
            }
        }
        return [pscustomobject]@{
            Ok = $false
            Status = 0
            Body = [string]$_.Exception.Message
        }
    } catch {
        return [pscustomobject]@{
            Ok = $false
            Status = 0
            Body = [string]$_.Exception.Message
        }
    } finally {
        if ($null -ne $reader) {
            $reader.Dispose()
        } elseif ($null -ne $responseStream) {
            $responseStream.Dispose()
        }
        if ($null -ne $response) {
            $response.Dispose()
        }
    }
}

Write-Host "Oceanus demonstration smoke test"
Write-Host "Base URL: $BaseUrl"

$front = Invoke-Probe $BaseUrl
if ($front.Ok -and $front.Status -eq 200) {
    Add-Pass "Production frontend responded with HTTP 200"
} else {
    Add-Fail "Production frontend probe failed: HTTP $($front.Status)"
}

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
do {
    $health = Invoke-Probe "$BaseUrl/health"
    if ($health.Ok -and $health.Status -eq 200) {
        break
    }
    Start-Sleep -Seconds 2
} while ((Get-Date) -lt $deadline)

if ($health.Ok -and $health.Status -eq 200) {
    Add-Pass "Backend health is reachable through nginx"
} else {
    Add-Fail "Backend health did not settle within $TimeoutSeconds seconds: HTTP $($health.Status)"
}

$backendState = (& docker inspect seasight-backend --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>$null | Out-String).Trim()
if ($LASTEXITCODE -eq 0 -and $backendState -eq 'healthy') {
    Add-Pass "Backend container health status is healthy"
} else {
    Add-Fail "Backend container health status is '$backendState'"
}

$published = @(
    & docker ps `
        --filter 'label=com.docker.compose.project=seasight' `
        --format '{{.Names}}|{{.Ports}}'
)
$unexpectedPorts = @(
    $published | Where-Object {
        $_ -match '\|.*->' -and $_ -notmatch '^seasight-frontend-prod\|'
    }
)
if ($unexpectedPorts.Count -eq 0) {
    Add-Pass "Only frontend-prod publishes a host port"
} else {
    Add-Fail "Unexpected host port publication: $($unexpectedPorts -join '; ')"
}

$frontendPort = $published | Where-Object { $_ -match '^seasight-frontend-prod\|' }
if ($frontendPort -and $frontendPort -match ':8088->80/tcp') {
    Add-Pass "Production frontend is published on host port 8088"
} else {
    Add-Fail "Production frontend port mapping is missing: $frontendPort"
}

try {
    $aiRaw = (& docker exec seasight-ai curl -sS http://127.0.0.1:8081/infer/health 2>&1 | Out-String).Trim()
    $aiExit = $LASTEXITCODE
} catch {
    $aiRaw = $_.Exception.Message
    $aiExit = 1
}

if ($aiExit -ne 0) {
    Add-Fail "AI container health endpoint is unreachable: $aiRaw"
} else {
    try {
        $ai = $aiRaw | ConvertFrom-Json
        $mode = [string]$ai.mode
        $reason = [string]$ai.reason
        Add-Pass "AI service is reachable (mode=$mode)"
        if ($mode -eq 'real') {
            Add-Pass "AI service reports a loaded primary model"
        } elseif ($mode -eq 'degraded') {
            Add-Warn "AI is using a fallback real model: $reason"
        } elseif ($mode -eq 'stub') {
            Add-Warn "AI is in explicit stub mode. Results are simulated and cannot support accuracy claims."
        } else {
            Add-Warn "AI model is unavailable. The service is reachable, but detection is intentionally disabled: $reason"
        }
    } catch {
        Add-Fail "AI health response is not valid JSON: $aiRaw"
    }
}

$modelProbe = Invoke-Probe "$BaseUrl/api/v1/ai/model-status"
if ($modelProbe.Status -eq 401 -or $modelProbe.Status -eq 403) {
    Add-Pass "Model-status route is protected by authentication (HTTP $($modelProbe.Status))"
} else {
    Add-Fail "Unauthenticated model-status probe returned HTTP $($modelProbe.Status)"
}

$loginBody = '{"username":"admin","password":"admin123456"}'
$login = Invoke-Probe "$BaseUrl/api/v1/auth/login" -Method Post -Body $loginBody
if ($login.Ok -and $login.Status -eq 200) {
    try {
        $loginJson = $login.Body | ConvertFrom-Json
        $token = [string]$loginJson.data.access_token
        if ($token) {
            Add-Pass "Demo admin login succeeded through production nginx"
        } else {
            Add-Fail "Login response did not contain data.access_token"
        }
    } catch {
        Add-Fail "Login response is not valid JSON"
    }
} else {
    Add-Fail "Demo admin login failed: HTTP $($login.Status)"
}

if ($token) {
    $authModelProbe = Invoke-Probe `
        "$BaseUrl/api/v1/ai/model-status" `
        -Headers @{ Authorization = "Bearer $token" }
    if ($authModelProbe.Ok -and $authModelProbe.Status -eq 200) {
        try {
            $modelJson = $authModelProbe.Body | ConvertFrom-Json
            $modelMode = [string]$modelJson.data.mode
            $modelReason = [string]$modelJson.data.reason
            if ($modelMode -eq 'real') {
                Add-Pass "Authenticated model-status reports a real model"
                if (-not $modelJson.data.sha256) {
                    Add-Warn "Real model status does not expose a runtime SHA-256 digest"
                }
            } elseif ($modelMode -eq 'unavailable') {
                Add-Warn "Authenticated model-status confirms unavailable mode: $modelReason"
            } elseif ($modelMode -eq 'stub') {
                Add-Warn "Authenticated model-status is stub; outputs are simulated"
            } else {
                Add-Warn "Authenticated model-status returned unexpected mode '$modelMode'"
            }
        } catch {
            Add-Fail "Authenticated model-status response is not valid JSON"
        }
    } else {
        Add-Fail "Authenticated model-status probe failed: HTTP $($authModelProbe.Status)"
    }
}

Write-Host ""
Write-Host "Summary: $($failures.Count) failure(s), $($warnings.Count) warning(s)"

if ($failures.Count -gt 0) {
    exit 1
}

exit 0
