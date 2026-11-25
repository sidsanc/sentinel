# Bootstrap the M1 cluster: k3d + pinned OpenTelemetry demo.
# Tools: k3d and helm on PATH, or %LOCALAPPDATA%\sentinel-tools.
$ErrorActionPreference = "Stop"

$tools = Join-Path $env:LOCALAPPDATA "sentinel-tools"
if (Test-Path $tools) {
    $env:PATH = "$tools;$env:PATH"
}

function Require-Cmd([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "$Name is not on PATH. Install it, or put the binary in $tools"
    }
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][scriptblock]$Command,
        [Parameter(Mandatory = $true)][string]$Fail
    )
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw $Fail
    }
}

Require-Cmd k3d
Require-Cmd helm
Require-Cmd kubectl
Require-Cmd docker

$dockerServer = docker version --format "{{.Server.Version}}" 2>$null
if (-not $dockerServer) {
    throw "Docker is not running. Start Docker Desktop and retry."
}

$config = Join-Path $PSScriptRoot "k3d.yaml"
$cluster = "sentinel"
$expectedContext = "k3d-$cluster"
$ns = "otel-demo"
$chartVersion = "0.42.6"
$release = "otel-demo"

# The M1 overrides (load generator off, flagd cpu limit, flagd-ui removed,
# opensearch limit raised). Installing without these silently reverts to chart
# defaults, which is the bug this file had: it passed no values at all, so the
# load generator came up ON although PLAN M1 requires it off. Absent file is
# fatal on purpose -- a quiet fallback to defaults is what we are fixing.
$valuesFile = Join-Path $PSScriptRoot "values-m1.yaml"
if (-not (Test-Path $valuesFile)) {
    throw "missing $valuesFile. The demo must not be installed with chart defaults; see docs/PLAN.md M1."
}

$rawList = k3d cluster list --output json 2>$null
$existing = @()
if ($rawList) {
    $existing = @($rawList | ConvertFrom-Json)
}

if (-not ($existing | Where-Object { $_.name -eq $cluster })) {
    Write-Host "pre-pulling k3d node images so cluster create is not racing the first pull"
    Invoke-Native { docker pull rancher/k3s:v1.35.5-k3s1 } "failed to pull k3s image"
    Invoke-Native { docker pull ghcr.io/k3d-io/k3d-tools:5.9.0 } "failed to pull k3d-tools image"
    Invoke-Native { docker pull ghcr.io/k3d-io/k3d-proxy:5.9.0 } "failed to pull k3d-proxy image"
    Write-Host "creating k3d cluster $cluster"
    Invoke-Native { k3d cluster create --config $config } "k3d cluster create failed"
}

# --kubeconfig-merge-default is load-bearing. Without it k3d writes to its own
# ~/.config/k3d/kubeconfig-<cluster>.yaml and --kubeconfig-switch-context switches the
# context *in that file*, leaving the default kubeconfig untouched -- so the guard below
# saw 'docker-desktop' and refused. `k3d cluster create` merges and switches by itself,
# which is why this only ever broke on a RE-RUN against an existing cluster, and why it
# went unnoticed: this script had never been run twice. Found 2026-11-24.
Invoke-Native {
    k3d kubeconfig merge $cluster --kubeconfig-merge-default --kubeconfig-switch-context
} "failed to switch kubectl to k3d-$cluster"

$ctx = (kubectl config current-context).Trim()
if ($ctx -ne $expectedContext) {
    throw "kubectl context is '$ctx', expected '$expectedContext'. Refusing to install the demo."
}

# k3d on Docker Desktop often writes host.docker.internal. That name can resolve
# to a LAN address the mapped API port is not reachable on. Prefer loopback.
$server = (kubectl config view --minify -o jsonpath="{.clusters[0].cluster.server}").Trim()
if ($server -match "^https://host\.docker\.internal(:\d+)?$") {
    $portPart = $Matches[1]
    if (-not $portPart) { $portPart = ":6443" }
    $loopback = "https://127.0.0.1$portPart"
    Write-Host "rewriting kubeconfig server $server -> $loopback"
    Invoke-Native {
        kubectl config set-cluster $expectedContext --server=$loopback
    } "failed to rewrite kubeconfig server to loopback"
}

Write-Host "waiting for kubernetes API"
$deadline = (Get-Date).AddSeconds(120)
$apiReady = $false
do {
    kubectl get --raw=/readyz --request-timeout=5s 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $apiReady = $true
        break
    }
    Start-Sleep -Seconds 2
} while ((Get-Date) -lt $deadline)
if (-not $apiReady) {
    throw "kubernetes API on $expectedContext did not become ready"
}

# helm repo add exits 0 when the repo already exists with the same URL.
Invoke-Native {
    helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
} "helm repo add failed"
Invoke-Native { helm repo update open-telemetry } "helm repo update failed"

kubectl create namespace $ns --dry-run=client -o yaml | kubectl apply -f - | Out-Host
if ($LASTEXITCODE -ne 0) {
    throw "failed to apply namespace $ns"
}

Write-Host "installing open-telemetry/opentelemetry-demo $chartVersion into $ns on $ctx"
Write-Host "values: $valuesFile"
Invoke-Native {
    helm upgrade --install $release open-telemetry/opentelemetry-demo `
        --namespace $ns `
        --version $chartVersion `
        --values $valuesFile `
        --wait --timeout 40m
} "helm install of the OpenTelemetry demo failed"

Write-Host ""
Write-Host "cluster ready on context $ctx"
Write-Host "Next: make probe-route   (the oracle's route; do NOT use make shop-forward to measure)"
Write-Host "then: make probe-check   and: make flags"
Write-Host ""
Write-Host "flagd-ui is intentionally not installed, so /feature returns 503."
Write-Host "Read flag state with make flags (OFREP, read-only). Flip a flag by editing"
Write-Host "configmap/flagd-config then: kubectl -n otel-demo rollout restart deploy/flagd"
Write-Host "-- verified 2026-11-24: the ConfigMap edit alone does NOT propagate."
