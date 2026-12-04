#Requires -Version 5.1
<#
.SYNOPSIS
    Verifies the Packly production image (Phase 0B.3 gates).

.DESCRIPTION
    Checks, against a locally built image:
      * image configuration and contents (non-root user, no .env, tests, source
        tree, uv, pip or development tools; Alembic files present);
      * runtime hardening (read-only root, no capabilities, no-new-privileges,
        UID/GID 10001, nothing writable);
      * /healthz 200, /readyz 503 without leaking details, Docker HEALTHCHECK;
      * invalid production configuration exits non-zero without leaking values;
      * offline Alembic SQL generation (no network);
      * SIGTERM while a request is in flight: the request completes, then the
        process exits 0.

    Uses throwaway secrets generated per run and unreachable dependency
    addresses (10.255.255.1, a non-routable address that drops packets). Never
    reads .env files and never contacts a real database or Redis. Starts only
    its own short-lived --rm containers named packly-verify-*.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\verify-image.ps1 -Image packly:0b3-local
#>
param(
    [string]$Image = 'packly:0b3-local',
    [int]$Port = 18080
)

$ErrorActionPreference = 'Continue'
Set-StrictMode -Version 3.0
Add-Type -AssemblyName System.Net.Http

$script:Failures = 0
$ContainerName = 'packly-verify-api'
$BlackHole = '10.255.255.1'
$Hardening = @('--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges')
$WorkDir = Join-Path $env:TEMP ('packly-verify-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $WorkDir | Out-Null

function Write-Check([string]$Name, [bool]$Ok, [string]$Detail = '') {
    $tag = if ($Ok) { 'PASS' } else { 'FAIL' }
    if (-not $Ok) { $script:Failures++ }
    Write-Output ("[{0}] {1}{2}" -f $tag, $Name, $(if ($Detail) { " - $Detail" } else { '' }))
}

function Invoke-Docker([string[]]$DockerArgs, [string]$InputText = '') {
    # System.Diagnostics.Process avoids Windows PowerShell 5.1 native-stderr and
    # quoting pitfalls; Python code is always passed on stdin, never as an argument.
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'docker'
    $psi.Arguments = ($DockerArgs | ForEach-Object {
            if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
        }) -join ' '
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    if ($InputText) { $p.StandardInput.Write($InputText) }
    $p.StandardInput.Close()
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    $p.WaitForExit()
    [pscustomobject]@{ ExitCode = $p.ExitCode; Out = $out.Result; Err = $err.Result }
}

function New-Secret {
    # Random, >= 32 characters, and free of the placeholder words the settings reject.
    $markers = 'change|example|placeholder|dummy|your|replace|secret|password|test|ci-|default|sample|insecure'
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    while ($true) {
        $bytes = New-Object byte[] 48
        $rng.GetBytes($bytes)
        $value = [Convert]::ToBase64String($bytes) -replace '[+/=]', ''
        if ($value.Length -ge 40 -and $value -notmatch $markers) { return $value }
    }
}

function Find-Leak([string]$Text, [string[]]$Secrets, [string[]]$Markers) {
    # Returns a description of the first leak found, or '' when there is none.
    # Secret values are never echoed: only their position in the list is named.
    for ($i = 0; $i -lt $Secrets.Count; $i++) {
        if ($Text.Contains($Secrets[$i])) { return "secret #$i" }
    }
    foreach ($m in $Markers) { if ($Text.Contains($m)) { return "marker '$m'" } }
    return ''
}

$EnvNames = @('APP_ENV', 'DATABASE_URL', 'REDIS_URL', 'JWT_SECRET_KEY', 'OTP_SECRET_KEY', 'FORWARDED_ALLOW_IPS', 'IS_PRODUCTION')
$SavedEnv = @{}
foreach ($n in $EnvNames) { $SavedEnv[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }

function Set-ProductionEnv {
    $env:APP_ENV = 'production'
    $env:JWT_SECRET_KEY = $script:Jwt
    $env:OTP_SECRET_KEY = $script:Otp
    $env:DATABASE_URL = "postgresql+asyncpg://packly:$($script:DummyPw)@${BlackHole}:5432/packly"
    $env:REDIS_URL = "redis://:$($script:DummyPw)@${BlackHole}:6379/0"
    $env:FORWARDED_ALLOW_IPS = '10.0.0.1'
    Remove-Item Env:IS_PRODUCTION -ErrorAction SilentlyContinue
}

$script:Jwt = New-Secret
$script:Otp = New-Secret
$script:DummyPw = New-Secret
$Secrets = @($script:Jwt, $script:Otp, $script:DummyPw)
$EnvArgs = @('-e', 'APP_ENV', '-e', 'DATABASE_URL', '-e', 'REDIS_URL', '-e', 'JWT_SECRET_KEY',
    '-e', 'OTP_SECRET_KEY', '-e', 'FORWARDED_ALLOW_IPS')

$Handler = New-Object System.Net.Http.HttpClientHandler
$Handler.UseProxy = $false
$Http = New-Object System.Net.Http.HttpClient($Handler)
$Http.Timeout = [TimeSpan]::FromSeconds(30)
function Get-Endpoint([string]$Path) {
    $r = $Http.GetAsync("http://127.0.0.1:$Port$Path").GetAwaiter().GetResult()
    [pscustomobject]@{
        Status  = [int]$r.StatusCode
        Body    = $r.Content.ReadAsStringAsync().GetAwaiter().GetResult()
        Headers = $r.Headers.ToString() + $r.Content.Headers.ToString()
    }
}

$LogProc = $null
$WaitProc = $null
try {
    Write-Output "Image: $Image"
    $inspect = Invoke-Docker @('image', 'inspect', '--format', '{{.Id}}', $Image)
    if ($inspect.ExitCode -ne 0) { throw "image $Image not found" }
    Write-Output "Image ID: $($inspect.Out.Trim())"

    # ----- Image configuration -----
    $config = (Invoke-Docker @('image', 'inspect', '--format', '{{json .Config}}', $Image)).Out | ConvertFrom-Json
    Write-Check 'image user is 10001:10001' ($config.User -eq '10001:10001') $config.User
    $hc = ($config.Healthcheck.Test -join ' ')
    Write-Check 'HEALTHCHECK probes /healthz only' ($hc -match '/healthz' -and $hc -notmatch '/readyz')
    $envNamesInImage = $config.Env | ForEach-Object { ($_ -split '=', 2)[0] }
    # GPG_KEY is inherited from the official python image: the public ID of the
    # key that signs the Python release. Every other name is still checked.
    $publicBaseEnv = @('GPG_KEY')
    $baked = @($envNamesInImage | Where-Object {
            $_ -match 'SECRET|PASSWORD|TOKEN|DATABASE|REDIS|APP_ENV|FORWARDED|_KEY$' -and $publicBaseEnv -notcontains $_ })
    Write-Check 'no secret or deployment ENV baked into the image' ($baked.Count -eq 0) ($baked -join ',')
    $cmd = $config.Cmd -join ' '
    Write-Check 'CMD: lifespan on, no --forwarded-allow-ips, no --workers' (
        $cmd -match '--lifespan on' -and $cmd -notmatch 'forwarded-allow-ips' -and $cmd -notmatch '--workers')

    # ----- Image contents -----
    $contentsCode = @'
import importlib.metadata as md, importlib.util as u, json, os, shutil
dists = sorted({d.metadata["Name"].lower().replace("_", "-") for d in md.distributions()})
env_files, test_dirs = [], []
for root, dirs, files in os.walk("/"):
    if root.startswith(("/proc", "/sys", "/dev")):
        dirs[:] = []
        continue
    env_files += [os.path.join(root, f) for f in files if f == ".env" or f.startswith(".env.")]
    test_dirs += [os.path.join(root, d) for d in dirs if d == "tests" and "packly" in os.path.join(root, d)]
spec = u.find_spec("packly")
print(json.dumps({
    "app": sorted(os.listdir("/app")),
    "dev": sorted(set(dists) & {"pytest", "pytest-asyncio", "pytest-cov", "mypy", "ruff", "pre-commit", "httpx", "coverage", "uv"}),
    "exes": sorted(e for e in ("uv", "uvx", "pip", "pip3", "pytest", "mypy", "ruff", "pre-commit", "gcc", "cc", "git", "curl", "wget") if shutil.which(e)),
    "pip_importable": u.find_spec("pip") is not None,
    "env_files": env_files, "test_dirs": test_dirs,
    "source_tree": [p for p in ("/app/src", "/app/tests", "/app/pyproject.toml", "/app/uv.lock") if os.path.exists(p)],
    "packly": spec.origin if spec else None,
    "migrations": len([f for f in os.listdir("/app/migrations/versions") if f.endswith(".py")]),
}))
'@
    $r = Invoke-Docker (@('run', '--rm', '-i', '--network', 'none') + $Hardening + @('--entrypoint', 'python', $Image, '-')) $contentsCode
    $c = $r.Out | ConvertFrom-Json
    Write-Check '/app holds only .venv, alembic.ini, migrations' (($c.app -join ',') -eq '.venv,alembic.ini,migrations') ($c.app -join ',')
    Write-Check 'no development packages installed' ($c.dev.Count -eq 0) ($c.dev -join ',')
    Write-Check 'no uv, pip, test, lint, compiler or fetch tools on PATH' ($c.exes.Count -eq 0) ($c.exes -join ',')
    Write-Check 'system pip not importable' (-not $c.pip_importable)
    Write-Check 'no .env files anywhere' ($c.env_files.Count -eq 0) ($c.env_files -join ',')
    Write-Check 'no test suite or project source tree' ($c.test_dirs.Count -eq 0 -and $c.source_tree.Count -eq 0)
    Write-Check 'packly installed in /app/.venv site-packages' ([string]$c.packly -like '/app/.venv/lib/python3.13/site-packages/packly/*') ([string]$c.packly)
    Write-Check 'Alembic migrations present' ($c.migrations -gt 0) "$($c.migrations) revision files"

    # ----- Invalid production configuration -----
    $cases = @(
        @{ Name = 'short JWT secret'; Set = @{ JWT_SECRET_KEY = 'Sh0rtXq9' }; Drop = @(); Expect = 'JWT_SECRET_KEY must be at least 32' },
        @{ Name = 'identical secrets'; Set = @{ OTP_SECRET_KEY = $script:Jwt }; Drop = @(); Expect = 'must be different' },
        @{ Name = 'missing FORWARDED_ALLOW_IPS'; Set = @{}; Drop = @('FORWARDED_ALLOW_IPS'); Expect = 'FORWARDED_ALLOW_IPS is required' },
        @{ Name = "FORWARDED_ALLOW_IPS='*'"; Set = @{ FORWARDED_ALLOW_IPS = '*' }; Drop = @(); Expect = "must not be '\*'" },
        @{ Name = 'legacy IS_PRODUCTION'; Set = @{ IS_PRODUCTION = 'false' }; Drop = @(); Expect = 'IS_PRODUCTION is no longer supported' },
        @{ Name = 'missing APP_ENV'; Set = @{}; Drop = @('APP_ENV'); Expect = 'Field required' }
    )
    foreach ($case in $cases) {
        Set-ProductionEnv
        foreach ($k in $case.Set.Keys) { Set-Item -Path "Env:$k" -Value $case.Set[$k] }
        $caseEnv = @()
        foreach ($n in $EnvNames) {
            if ($case.Drop -notcontains $n -and [Environment]::GetEnvironmentVariable($n, 'Process')) { $caseEnv += @('-e', $n) }
        }
        $r = Invoke-Docker (@('run', '--rm', '--network', 'none') + $Hardening + $caseEnv + @($Image))
        $text = $r.Out + $r.Err
        Write-Check "invalid config exits non-zero: $($case.Name)" ($r.ExitCode -ne 0 -and $text -match $case.Expect) "exit=$($r.ExitCode)"
        # A fatal startup error is reported as a Python traceback on stderr (frames
        # and the fixed ConfigError message). What must never appear is a value:
        # secrets, connection URLs or dependency hosts.
        $leak = Find-Leak $text ($Secrets + @('Sh0rtXq9')) @('postgresql+asyncpg://', 'redis://', $BlackHole)
        Write-Check "invalid config leaks nothing: $($case.Name)" (-not $leak) $leak
    }
    Set-ProductionEnv

    # ----- Offline Alembic -----
    $r = Invoke-Docker (@('run', '--rm', '--network', 'none') + $Hardening + @($Image, 'alembic', '--help'))
    Write-Check 'alembic --help' ($r.ExitCode -eq 0 -and $r.Out -match 'usage: alembic')
    $r = Invoke-Docker (@('run', '--rm', '--network', 'none') + $Hardening + $EnvArgs + @($Image, 'alembic', 'upgrade', 'head', '--sql'))
    $creates = ([regex]::Matches($r.Out, 'CREATE TABLE')).Count
    Write-Check 'alembic upgrade head --sql (no network)' ($r.ExitCode -eq 0 -and $creates -gt 0 -and $r.Out -match 'alembic_version') "exit=$($r.ExitCode), CREATE TABLE x$creates"
    $leak = Find-Leak ($r.Out + $r.Err) $Secrets @('postgresql+asyncpg://', 'redis://', $BlackHole, 'Traceback')
    Write-Check 'offline SQL output leaks nothing' (-not $leak) $leak

    # ----- Hardened API container -----
    $existing = (Invoke-Docker @('ps', '-a', '-q', '--filter', "name=^$ContainerName$")).Out.Trim()
    if ($existing) { throw "a container named $ContainerName already exists; not touching it" }
    $probe = New-Object System.Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $Port)
    $probe.Start(); $probe.Stop()

    $r = Invoke-Docker (@('run', '-d', '--rm', '--name', $ContainerName) + $Hardening +
        @('-p', "127.0.0.1:${Port}:8000") + $EnvArgs + @($Image))
    if ($r.ExitCode -ne 0) { throw "container did not start: $($r.Err)" }
    $LogProc = Start-Process docker -ArgumentList @('logs', '-f', $ContainerName) -NoNewWindow -PassThru `
        -RedirectStandardOutput (Join-Path $WorkDir 'out.log') -RedirectStandardError (Join-Path $WorkDir 'err.log')
    $WaitProc = Start-Process docker -ArgumentList @('wait', $ContainerName) -NoNewWindow -PassThru `
        -RedirectStandardOutput (Join-Path $WorkDir 'exit.txt') -RedirectStandardError (Join-Path $WorkDir 'wait-err.txt')

    $live = $null
    for ($i = 0; $i -lt 100 -and -not $live; $i++) {
        try { $live = Get-Endpoint '/healthz' } catch { Start-Sleep -Milliseconds 200 }
    }
    Write-Check '/healthz returns 200 with dependencies unreachable' ($live -and $live.Status -eq 200 -and $live.Body -eq '{"status":"ok"}')
    Write-Check 'no Server header' ($live -and $live.Headers -notmatch '(?m)^Server:')

    $hostCfg = (Invoke-Docker @('inspect', '--format', '{{json .HostConfig}}', $ContainerName)).Out | ConvertFrom-Json
    $mounts = (Invoke-Docker @('inspect', '--format', '{{json .Mounts}}', $ContainerName)).Out.Trim()
    Write-Check 'container: read-only root, CapDrop ALL, no-new-privileges, not privileged' (
        $hostCfg.ReadonlyRootfs -and ($hostCfg.CapDrop -contains 'ALL') -and ($hostCfg.SecurityOpt -contains 'no-new-privileges') -and -not $hostCfg.Privileged)
    Write-Check 'container: bridge network, no mounts' ($hostCfg.NetworkMode -eq 'bridge' -and $mounts -eq '[]') "network=$($hostCfg.NetworkMode) mounts=$mounts"

    $procCode = @'
import json, os
status = {}
for line in open("/proc/1/status"):
    key, _, value = line.partition(":")
    if key in ("Uid", "Gid", "CapEff", "CapPrm", "CapBnd", "NoNewPrivs"):
        status[key] = value.split()
writable = []
for path in ("/app/probe", "/app/.venv/probe", "/tmp/probe", "/var/tmp/probe", "/probe"):
    try:
        open(path, "w").close()
        writable.append(path)
    except OSError:
        pass
print(json.dumps({"status": status, "writable": writable, "cmd": open("/proc/1/cmdline").read().split("\0")[:3]}))
'@
    $r = Invoke-Docker @('exec', '-i', $ContainerName, 'python', '-') $procCode
    $p = $r.Out | ConvertFrom-Json
    Write-Check 'PID 1 runs as UID/GID 10001' ((($p.status.Uid | Select-Object -Unique) -join '') -eq '10001' -and (($p.status.Gid | Select-Object -Unique) -join '') -eq '10001')
    Write-Check 'PID 1 has no capabilities and NoNewPrivs=1' ($p.status.CapEff[0] -eq '0000000000000000' -and $p.status.CapBnd[0] -eq '0000000000000000' -and $p.status.NoNewPrivs[0] -eq '1')
    Write-Check 'root filesystem paths not writable' ($p.writable.Count -eq 0) ($p.writable -join ',')

    $ready = Get-Endpoint '/readyz'
    $expected = '{"status":"not_ready","checks":{"database":"unavailable","redis":"unavailable"}}'
    Write-Check '/readyz returns 503 with dependencies unreachable' ($ready.Status -eq 503 -and $ready.Body -eq $expected) "$($ready.Status) $($ready.Body)"
    $leak = Find-Leak ($ready.Body + $ready.Headers) $Secrets @('postgresql+asyncpg://', 'redis://', $BlackHole, 'Traceback')
    Write-Check '/readyz response leaks nothing' (-not $leak) $leak

    $health = ''
    for ($i = 0; $i -lt 90 -and $health -ne 'healthy'; $i++) {
        $health = (Invoke-Docker @('inspect', '--format', '{{.State.Health.Status}}', $ContainerName)).Out.Trim()
        if ($health -ne 'healthy') { Start-Sleep -Seconds 1 }
    }
    Write-Check 'Docker HEALTHCHECK becomes healthy' ($health -eq 'healthy') $health

    # ----- SIGTERM with a request in flight -----
    Start-Sleep -Milliseconds 1500   # let the 1 s readiness cache expire: next /readyz really checks
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $inflight = $Http.GetAsync("http://127.0.0.1:$Port/readyz")   # held ~2 s by the black-hole checks
    Start-Sleep -Milliseconds 500
    $tSigterm = $clock.Elapsed.TotalSeconds
    $stillRunning = -not $inflight.IsCompleted
    $null = Invoke-Docker @('kill', '--signal', 'SIGTERM', $ContainerName)
    $response = $null
    try { $response = $inflight.GetAwaiter().GetResult() } catch { $response = $null }
    $tResponse = $clock.Elapsed.TotalSeconds
    $WaitProc.WaitForExit(30000) | Out-Null
    $tExit = $clock.Elapsed.TotalSeconds
    $exitCode = (Get-Content (Join-Path $WorkDir 'exit.txt') -Raw).Trim()
    $LogProc.WaitForExit(10000) | Out-Null
    $logs = (Get-Content (Join-Path $WorkDir 'out.log') -Raw) + (Get-Content (Join-Path $WorkDir 'err.log') -Raw)
    $detail = 'SIGTERM at {0:N2}s, response at {1:N2}s, container exit at {2:N2}s' -f $tSigterm, $tResponse, $tExit
    Write-Output "    in-flight timing: $detail"
    Write-Check 'request was still in flight when SIGTERM was sent' $stillRunning
    Write-Check 'in-flight request completed with its normal response' ($response -and [int]$response.StatusCode -eq 503 -and $tResponse -gt $tSigterm) $detail
    Write-Check 'container exited after the response, with exit code 0' ($exitCode -eq '0' -and $tExit -ge $tResponse) "exit=$exitCode"
    Write-Check 'uvicorn waited for the open connection' ($logs -match 'Waiting for connections to close')
    Write-Check 'no request was cancelled by the graceful-shutdown timeout' ($logs -notmatch 'timeout graceful shutdown exceeded')
    Write-Check 'lifespan shutdown completed' ($logs -match 'shutdown_complete' -and $logs -match 'Finished server process')
    $leak = Find-Leak $logs $Secrets @('postgresql+asyncpg://', 'redis://', $BlackHole, 'Traceback')
    Write-Check 'container logs leak nothing' (-not $leak) $leak
}
catch {
    Write-Check "unexpected error: $($_.Exception.Message)" $false
}
finally {
    $running = (Invoke-Docker @('ps', '-q', '--filter', "name=^$ContainerName$")).Out.Trim()
    if ($running) { $null = Invoke-Docker @('stop', $ContainerName) }   # our own --rm container
    foreach ($proc in @($LogProc, $WaitProc)) { if ($proc -and -not $proc.HasExited) { $proc.Kill() } }
    foreach ($n in $EnvNames) { [Environment]::SetEnvironmentVariable($n, $SavedEnv[$n], 'Process') }
    $Http.Dispose()
    Remove-Item -Recurse -Force $WorkDir -ErrorAction SilentlyContinue
}

if ($script:Failures -gt 0) {
    Write-Output "RESULT: FAIL ($($script:Failures) check(s) failed)"
    exit 1
}
Write-Output 'RESULT: PASS (all checks passed)'
exit 0
