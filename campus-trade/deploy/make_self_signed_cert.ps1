# Generate a self-signed certificate for local / course use only.
# The private key stays under deploy/certs/ (git-ignored). Never commit it.
# Usage (from the campus-trade directory):
#   powershell -ExecutionPolicy Bypass -File deploy\make_self_signed_cert.ps1
# Requires OpenSSL on PATH (Git for Windows, macOS and Linux ship one).
param(
    [string]$OutDir = "deploy/certs",
    [int]$Days = 365
)

$ErrorActionPreference = "Stop"
$cert = Join-Path $OutDir "cert.pem"
$key = Join-Path $OutDir "key.pem"
# A minimal config passed with -config, so the result does not depend on the
# default openssl.cnf location (which differs between OpenSSL builds).
$conf = Join-Path $OutDir "openssl.cnf"

if ((Test-Path $cert) -and (Test-Path $key)) {
    Write-Output "Certificate already exists: $cert (delete deploy/certs to regenerate)"
    exit 0
}

New-Item -ItemType Directory -Force $OutDir | Out-Null
$confText = @(
    "[req]",
    "distinguished_name = dn",
    "x509_extensions = v3",
    "prompt = no",
    "[dn]",
    "CN = localhost",
    "[v3]",
    "basicConstraints = CA:TRUE",
    "keyUsage = digitalSignature, keyEncipherment",
    "extendedKeyUsage = serverAuth",
    "subjectAltName = DNS:localhost,IP:127.0.0.1"
) -join "`n"
Set-Content -Path $conf -Value $confText -Encoding Ascii

$opensslArgs = @(
    "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "$Days",
    "-config", $conf,
    "-keyout", $key, "-out", $cert
)
# Windows PowerShell 5.1 turns native stderr lines (OpenSSL's progress dots)
# into error records, so relax the preference while OpenSSL runs and judge by exit code.
$previousPreference = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    & openssl @opensslArgs
    $opensslExit = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $previousPreference
    Remove-Item $conf -Force -ErrorAction SilentlyContinue
}
if ($opensslExit -ne 0) { throw "openssl failed to generate the certificate (exit $opensslExit)" }

Write-Output "Generated self-signed certificate: $cert"
Write-Output "Private key (keep it local, never commit): $key"
