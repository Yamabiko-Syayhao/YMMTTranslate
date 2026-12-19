param(
    [switch]$NoZip,
    [switch]$PrepareOnly
)
$ErrorActionPreference = "Stop"
$Workspace = Split-Path -Parent $PSScriptRoot
$Engine = Join-Path $Workspace "engine"
$Python = Join-Path $Engine "python.exe"
$Uv = Join-Path $PSScriptRoot "uv.exe"
if (-not (Test-Path -LiteralPath $Engine) -and -not (Test-Path -LiteralPath $Uv -PathType Leaf)) {
    $Uv = (Get-Command uv.exe -CommandType Application -ErrorAction Stop).Source
}

# Keep dependency caches, intermediate files and output outside the Git checkout.
Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath $Engine)) {
        $Build = Join-Path $Workspace ".build-engine"
        $BuildPython = Join-Path $Build "venv\Scripts\python.exe"
        $env:UV_CACHE_DIR = Join-Path $Build "cache"
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $Build "python"
        $env:UV_LINK_MODE = "copy"
        if (-not (Test-Path -LiteralPath $BuildPython -PathType Leaf)) {
            & $Uv venv --python 3.12.14 --managed-python (Join-Path $Build "venv")
            if ($LASTEXITCODE -ne 0) { throw "Unable to install managed CPython 3.12.14" }
        }
        & $Uv pip install --python $BuildPython -r requirements-portable.txt
        if ($LASTEXITCODE -ne 0) { throw "Portable dependency installation failed" }
        # Only the packaged ONNX asset is used, without torch or torchaudio.
        & $Uv pip install --python $BuildPython --no-deps "silero-vad==6.2.3"
        if ($LASTEXITCODE -ne 0) { throw "Silero model installation failed" }

        $Stage = Join-Path $Workspace (".engine-" + [guid]::NewGuid().ToString("N"))
        & $BuildPython -E -s -B .\prepare_engine.py $Stage
        if ($LASTEXITCODE -ne 0) { throw "Runtime staging failed" }
        if ((Split-Path -Parent ([IO.Path]::GetFullPath($Stage))) -ne $Workspace -or
            (Split-Path -Parent ([IO.Path]::GetFullPath($Engine))) -ne $Workspace) {
            throw "Runtime output must be under the workspace root"
        }
        [IO.Directory]::Move($Stage, $Engine)
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Engine ".ready") -PathType Leaf)) {
        throw "Existing engine is incomplete. Keep a backup and rebuild in a clean workspace."
    }
    $Options = @()
    if ($NoZip) { $Options += "--no-zip" }
    if ($PrepareOnly) { $Options += "--prepare-only" }
    & $Python -E -s -B .\build_release.py @Options @args
    if ($LASTEXITCODE -ne 0) { throw "Windows build failed" }
}
finally {
    Pop-Location
}

