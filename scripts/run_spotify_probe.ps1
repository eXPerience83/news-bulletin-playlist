param(
    [Parameter(Mandatory = $true)]
    [string]$ClientId,

    [switch]$Write
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$pythonCommand = $null
$pythonArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonCommand = "py"
    $pythonArgs = @("-3.14")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonCommand = "python"
} else {
    throw "Python 3.14 was not found. Install Python 3.14 and run this script again."
}

$pythonVersion = & $pythonCommand @pythonArgs -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0) {
    throw "Could not inspect the selected Python interpreter."
}
if ($pythonVersion.Trim() -ne "3.14") {
    throw "Python 3.14 is required; found Python $pythonVersion."
}
$pythonExecutable = & $pythonCommand @pythonArgs -c "import sys; print(sys.executable)"
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($pythonExecutable)) {
    throw "Could not resolve the selected Python 3.14 executable."
}

$uvCommand = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvCommand) {
    throw "The repository-pinned uv version is required. Install the official Windows distribution and add it to PATH."
}
$pinVersion = & $pythonCommand @pythonArgs (Join-Path $PSScriptRoot "read_uv_pin.py") version
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($pinVersion)) {
    throw "Could not read the repository uv version pin."
}
$uvVersionOutput = & uv --version
if ($LASTEXITCODE -ne 0 -or $uvVersionOutput -notmatch '^uv ([^ ]+) \(') {
    throw "The uv command returned an invalid version; found $uvVersionOutput."
}
if ($Matches[1] -ne $pinVersion.Trim()) {
    throw "uv $($pinVersion.Trim()) is required; found $uvVersionOutput."
}

$venvPath = Join-Path $repoRoot ".venv-spotify-probe"
$venvPython = Join-Path $venvPath "Scripts\python.exe"

if (Test-Path $venvPath) {
    if (-not (Test-Path $venvPython)) {
        throw "The existing probe environment is incomplete. Remove .venv-spotify-probe deliberately and retry."
    }
    $existingVersion = & $venvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $existingVersion.Trim() -ne "3.14") {
        throw "The existing probe environment does not use Python 3.14. Remove .venv-spotify-probe deliberately and retry."
    }
} else {
    Write-Host "Creating local virtual environment with Python 3.14..."
    & uv venv --python $pythonExecutable $venvPath
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
        throw "uv could not create the Python 3.14 probe environment."
    }
}

Write-Host "Installing the local project..."
& uv pip install --python $venvPython -e .
if ($LASTEXITCODE -ne 0) {
    throw "uv could not install the project into the probe environment. OAuth was not started."
}

$env:SPOTIFY_CLIENT_ID = $ClientId
try {
    $probeArgs = @(
        "-m",
        "news_bulletin_playlist.spotify.oauth_probe",
        "--callback-mode",
        "local"
    )
    if ($Write) {
        $probeArgs += "--write"
    }

    Write-Host "Starting Spotify PKCE authorization in the default browser..."
    & $venvPython @probeArgs
    exit $LASTEXITCODE
} finally {
    Remove-Item Env:SPOTIFY_CLIENT_ID -ErrorAction SilentlyContinue
}
