param(
    [string]$Python,
    [string]$DataDir,
    [switch]$Demo,
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$backend = Join-Path $repo 'backend'
$manifest = Join-Path $repo 'desktop\src-tauri\Cargo.toml'
if (-not $Python) { $Python = Join-Path $repo '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw 'Create the Python environment described in desktop/README.md, or pass -Python.'
}
$pythonExe = (Resolve-Path -LiteralPath $Python).Path
if (-not $DataDir) {
    $space = if ($Demo) { 'Demo' } else { 'Desktop' }
    $DataDir = Join-Path $env:LOCALAPPDATA "LifeLens\$space"
}

if (-not $SkipBuild) {
    & pnpm --dir (Join-Path $repo 'frontend') build:desktop
    if ($LASTEXITCODE -ne 0) { throw 'Desktop static export failed.' }
    & cargo build --release --locked --manifest-path $manifest
    if ($LASTEXITCODE -ne 0) { throw 'Desktop host build failed.' }
}

$metadata = & cargo metadata --no-deps --format-version 1 --manifest-path $manifest
if ($LASTEXITCODE -ne 0) { throw 'Could not determine the Cargo build output.' }
$release = Join-Path (($metadata | ConvertFrom-Json).target_directory) 'release'
$exe = Join-Path $release 'lifelens-desktop.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    throw 'Desktop host is missing. Run the script once without -SkipBuild.'
}

$config = @{
    python = $pythonExe
    backend = $backend
    frontend = Join-Path $repo 'frontend\out'
    data_dir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDir)
    demo = $Demo.IsPresent
} | ConvertTo-Json
[IO.File]::WriteAllText(
    (Join-Path $release 'lifelens-source.json'), $config, [Text.UTF8Encoding]::new($false)
)
Write-Output 'LifeLens Desktop API health http://127.0.0.1:8223/health/ready'
& $exe
