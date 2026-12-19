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
      * invalid production configuration exits non-zero without leaking values,
        including the Step 2.8 TLS rules (CA file, rediss://, Redis password,
        TLS parameters in URLs, CA ownership and permissions, LLM_KEY);
      * production serves no API documentation (/docs, /redoc, /openapi.json);
      * offline Alembic SQL generation (no network);
      * SIGTERM while a request is in flight: the request completes, then the
        process exits 0.

    Uses throwaway secrets generated per run and unreachable dependency
    addresses (10.255.255.1, a non-routable address that drops packets). Never
    reads .env files and never contacts a real database or Redis. Starts only
    its own short-lived --rm containers named packly-verify-* and one Docker
    volume packly-verify-ca-* (a throwaway CA, generated inside a container,
    root-owned, mounted read-only), removed at the end.

    Runs on Windows PowerShell 5.1 and PowerShell 7 (Linux CI: pwsh).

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
$WorkDir = Join-Path ([IO.Path]::GetTempPath()) ('packly-verify-' + [guid]::NewGuid().ToString('N'))
$CaVolume = 'packly-verify-ca-' + [guid]::NewGuid().ToString('N').Substring(0, 12)
$CaMount = @('-v', "${CaVolume}:/ca:ro")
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

$EnvNames = @('APP_ENV', 'DATABASE_URL', 'REDIS_URL', 'JWT_SECRET_KEY', 'OTP_SECRET_KEY', 'FORWARDED_ALLOW_IPS',
    'EMAIL_PROVIDER', 'RESEND_API_KEY', 'EMAIL_FROM', 'AUTH_ALLOWED_ORIGINS', 'AUTH_COOKIE_SECURE',
    'DATABASE_SSL_ROOT_CERT', 'REDIS_SSL_CA_CERTS', 'IS_PRODUCTION', 'LLM_KEY', 'SCANNER_BACKEND', 'CLAMD_HOST',
    'RESEND_WEBHOOK_SECRET')
$SavedEnv = @{}
foreach ($n in $EnvNames) { $SavedEnv[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }

function Set-ProductionEnv {
    $env:APP_ENV = 'production'
    $env:JWT_SECRET_KEY = $script:Jwt
    $env:OTP_SECRET_KEY = $script:Otp
    $env:DATABASE_URL = "postgresql+asyncpg://packly:$($script:DummyPw)@${BlackHole}:5432/packly"
    $env:REDIS_URL = "rediss://:$($script:DummyPw)@${BlackHole}:6380/0"
    $env:FORWARDED_ALLOW_IPS = '10.0.0.1'
    $env:EMAIL_PROVIDER = 'resend'
    $env:RESEND_API_KEY = "re_verify_$($script:ResendKey)"
    $env:EMAIL_FROM = 'Packly <no-reply@example.invalid>'
    $env:AUTH_ALLOWED_ORIGINS = 'https://app.example.invalid'
    $env:AUTH_COOKIE_SECURE = 'true'
    $env:DATABASE_SSL_ROOT_CERT = '/ca/ca.pem'
    # Step 4.3: production refuses to start without the clamd scanner. The host
    # is never contacted here (/healthz does not depend on it).
    $env:SCANNER_BACKEND = 'clamd'
    $env:CLAMD_HOST = $BlackHole
    # Phase 7.2: production requires the signed delivery webhook's secret.
    $env:RESEND_WEBHOOK_SECRET = $script:WebhookSecret
    foreach ($n in @('IS_PRODUCTION', 'LLM_KEY', 'REDIS_SSL_CA_CERTS')) { Remove-Item "Env:$n" -ErrorAction SilentlyContinue }
}

$script:Jwt = New-Secret
$script:Otp = New-Secret
$script:DummyPw = New-Secret
$script:ResendKey = New-Secret
# A throwaway 'whsec_' + base64 signing secret, fresh for every run.
$whBytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($whBytes)
$script:WebhookSecret = 'whsec_' + [Convert]::ToBase64String($whBytes)
$Secrets = @($script:Jwt, $script:Otp, $script:DummyPw, $script:ResendKey, $script:WebhookSecret)
$EnvArgs = @('-e', 'APP_ENV', '-e', 'DATABASE_URL', '-e', 'REDIS_URL', '-e', 'JWT_SECRET_KEY',
    '-e', 'OTP_SECRET_KEY', '-e', 'FORWARDED_ALLOW_IPS', '-e', 'EMAIL_PROVIDER', '-e', 'RESEND_API_KEY',
    '-e', 'EMAIL_FROM', '-e', 'AUTH_ALLOWED_ORIGINS', '-e', 'AUTH_COOKIE_SECURE', '-e', 'DATABASE_SSL_ROOT_CERT',
    '-e', 'SCANNER_BACKEND', '-e', 'CLAMD_HOST', '-e', 'RESEND_WEBHOOK_SECRET')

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

    # ----- Throwaway CA volume (Step 2.8): generated and owned by root inside
    # Linux, so its ownership and modes are real Linux ones on every host. -----
    $r = Invoke-Docker @('volume', 'create', $CaVolume)
    if ($r.ExitCode -ne 0) { throw 'could not create the CA volume' }
    $caCode = @'
import datetime, os
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
key = ec.generate_private_key(ec.SECP256R1())
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "packly verify-image CA")])
now = datetime.datetime.now(datetime.UTC)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256()))
pem = cert.public_bytes(serialization.Encoding.PEM)
files = {"ca.pem": (pem, 0, 0o444), "app-owned.pem": (pem, 10001, 0o444),
         "group-writable.pem": (pem, 0, 0o664), "garbage.pem": (b"not a certificate", 0, 0o444)}
for name, (data, uid, mode) in files.items():
    open(f"/ca/{name}", "wb").write(data)
    os.chown(f"/ca/{name}", uid, 0)
    os.chmod(f"/ca/{name}", mode)
os.chown("/ca", 0, 0)
os.chmod("/ca", 0o755)
print("ok")
'@
    $r = Invoke-Docker @('run', '--rm', '-i', '--network', 'none', '--user', '0:0', '-v', "${CaVolume}:/ca",
        '--entrypoint', 'python', $Image, '-') $caCode
    Write-Check 'throwaway CA volume created (root-owned, generated in Linux)' ($r.ExitCode -eq 0 -and $r.Out.Trim() -eq 'ok')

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
    "dev": sorted(set(dists) & {"pytest", "pytest-asyncio", "pytest-cov", "mypy", "ruff", "pre-commit", "coverage", "uv"}),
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
    # httpx is a runtime dependency (Resend client, Phase 1), so it is not listed.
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
        @{ Name = 'missing APP_ENV'; Set = @{}; Drop = @('APP_ENV'); Expect = 'Field required' },
        # Step 2.8 (H1, H2, H5): verified TLS and Redis authentication, no bypass.
        @{ Name = 'LLM_KEY set'; Set = @{ LLM_KEY = $script:DummyPw }; Drop = @(); Expect = 'LLM_KEY is no longer supported' },
        @{ Name = 'missing DATABASE_SSL_ROOT_CERT'; Set = @{}; Drop = @('DATABASE_SSL_ROOT_CERT'); Expect = 'DATABASE_SSL_ROOT_CERT is required' },
        @{ Name = 'TLS parameter in DATABASE_URL'; Set = @{ DATABASE_URL = "postgresql+asyncpg://packly:$($script:DummyPw)@${BlackHole}:5432/packly?sslmode=disable" }; Drop = @(); Expect = 'DATABASE_URL must not contain TLS parameters' },
        @{ Name = 'unparseable CA file'; Set = @{ DATABASE_SSL_ROOT_CERT = '/ca/garbage.pem' }; Drop = @(); Expect = 'must contain PEM CA certificates' },
        @{ Name = 'CA file owned by UID 10001'; Set = @{ DATABASE_SSL_ROOT_CERT = '/ca/app-owned.pem' }; Drop = @(); Expect = 'must not be owned by the application user' },
        @{ Name = 'group-writable CA file'; Set = @{ DATABASE_SSL_ROOT_CERT = '/ca/group-writable.pem' }; Drop = @(); Expect = 'must not be group- or world-writable' },
        @{ Name = 'REDIS_URL redis://'; Set = @{ REDIS_URL = "redis://:$($script:DummyPw)@${BlackHole}:6379/0" }; Drop = @(); Expect = 'REDIS_URL must use rediss://' },
        @{ Name = 'rediss:// without password'; Set = @{ REDIS_URL = "rediss://${BlackHole}:6380/0" }; Drop = @(); Expect = 'REDIS_URL must include a password' },
        @{ Name = 'ssl_cert_reqs=none in REDIS_URL'; Set = @{ REDIS_URL = "rediss://:$($script:DummyPw)@${BlackHole}:6380/0?ssl_cert_reqs=none" }; Drop = @(); Expect = 'REDIS_URL must not contain query parameters' },
        @{ Name = 'SCANNER_BACKEND=none'; Set = @{ SCANNER_BACKEND = 'none' }; Drop = @(); Expect = "SCANNER_BACKEND must be 'clamd'" },
        @{ Name = 'missing CLAMD_HOST'; Set = @{}; Drop = @('CLAMD_HOST'); Expect = 'CLAMD_HOST is required' }
    )
    foreach ($case in $cases) {
        Set-ProductionEnv
        foreach ($k in $case.Set.Keys) { Set-Item -Path "Env:$k" -Value $case.Set[$k] }
        $caseEnv = @()
        foreach ($n in $EnvNames) {
            if ($case.Drop -notcontains $n -and [Environment]::GetEnvironmentVariable($n, 'Process')) { $caseEnv += @('-e', $n) }
        }
        $r = Invoke-Docker (@('run', '--rm', '--network', 'none') + $Hardening + $CaMount + $caseEnv + @($Image))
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
    $r = Invoke-Docker (@('run', '--rm', '--network', 'none') + $Hardening + $CaMount + $EnvArgs + @($Image, 'alembic', 'upgrade', 'head', '--sql'))
    $creates = ([regex]::Matches($r.Out, 'CREATE TABLE')).Count
    Write-Check 'alembic upgrade head --sql (no network)' ($r.ExitCode -eq 0 -and $creates -gt 0 -and $r.Out -match 'alembic_version') "exit=$($r.ExitCode), CREATE TABLE x$creates"
    $leak = Find-Leak ($r.Out + $r.Err) $Secrets @('postgresql+asyncpg://', 'redis://', $BlackHole, 'Traceback')
    Write-Check 'offline SQL output leaks nothing' (-not $leak) $leak

    # ----- Hardened API container -----
    $existing = (Invoke-Docker @('ps', '-a', '-q', '--filter', "name=^$ContainerName$")).Out.Trim()
    if ($existing) { throw "a container named $ContainerName already exists; not touching it" }
    $probe = New-Object System.Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $Port)
    $probe.Start(); $probe.Stop()

    $r = Invoke-Docker (@('run', '-d', '--rm', '--name', $ContainerName) + $Hardening + $CaMount +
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
    $mountList = @($mounts | ConvertFrom-Json)
    $onlyCa = ($mountList.Count -eq 1 -and $mountList[0].Destination -eq '/ca' -and -not $mountList[0].RW)
    Write-Check 'container: bridge network, only the read-only CA volume mounted' ($hostCfg.NetworkMode -eq 'bridge' -and $onlyCa) "network=$($hostCfg.NetworkMode)"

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

    foreach ($docPath in @('/docs', '/redoc', '/openapi.json')) {
        $doc = Get-Endpoint $docPath
        Write-Check "production serves no API documentation: $docPath" ($doc.Status -eq 404) "$($doc.Status)"
    }

    $caProbe = @'
import errno, json, os
out = {"read": len(open("/ca/ca.pem").read()) > 0, "w_ok": os.access("/ca/ca.pem", os.W_OK, effective_ids=True)}
try:
    open("/ca/ca.pem", "a").close(); out["append"] = "ok"
except OSError as e:
    out["append"] = errno.errorcode[e.errno]
print(json.dumps(out))
'@
    $r = Invoke-Docker @('exec', '-i', $ContainerName, 'python', '-') $caProbe
    $ca = $r.Out | ConvertFrom-Json
    Write-Check 'app (UID 10001) reads the mounted CA but cannot modify it' ($ca.read -and -not $ca.w_ok -and $ca.append -ne 'ok') "append=$($ca.append)"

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
    $null = Invoke-Docker @('volume', 'rm', '-f', $CaVolume)   # our own throwaway volume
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
