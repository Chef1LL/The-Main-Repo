# Installs the free tools this needs, then connects them to Claude. Safe to run again.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Install-IfMissing($command, $package) {
    if (Get-Command $command -ErrorAction SilentlyContinue) { return }
    Write-Host "Installing $package..."
    winget install --id $package --exact --source winget --accept-source-agreements --accept-package-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
        throw "$package was installed but $command can't be found yet. Close this window, open a new one and run setup again."
    }
}

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "winget is missing. Install 'App Installer' from the Microsoft Store, then run setup again."
}
Install-IfMissing "uv" "astral-sh.uv"
Install-IfMissing "ffmpeg" "Gyan.FFmpeg"
Install-IfMissing "npx" "OpenJS.NodeJS.LTS"

uv sync --no-dev
if ($LASTEXITCODE) { throw "Could not install the Python packages." }
uv run --no-sync resolve-editor-setup @args
exit $LASTEXITCODE
