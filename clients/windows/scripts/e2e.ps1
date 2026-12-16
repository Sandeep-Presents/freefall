# The Windows end-to-end tests on this desktop: capture, UI Automation,
# background input, drive input and the low-level hooks against the Win32
# fixture app and the real brain with a scripted fake model.
#
#   pwsh clients/windows/scripts/e2e.ps1
#   pwsh clients/windows/scripts/e2e.ps1 -Python C:\path\to\python.exe
#
# One process per test: win::init and its COM apartment run once per process
# (src/lib.rs), so the tests cannot share one. FREEFALL_PYTHON must be a Python
# with the brain installed; the repo's .venv is used when it exists.
#
# The hook test sends Esc to the foreground window, and the drive test
# briefly holds Shift. Use a Windows desktop you can dedicate to the tests.
# Screen captures are processed locally using the fake model.
param([string]$Python = "")

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$manifest = Join-Path $root "clients\Cargo.toml"

if (-not $Python) {
    $venv = Join-Path $root ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venv) { $Python = $venv }
}
if ($Python) {
    $env:FREEFALL_PYTHON = (Resolve-Path -LiteralPath $Python).Path
} elseif (-not $env:FREEFALL_PYTHON) {
    throw "pass -Python (a Python with the brain installed), or create the repo's .venv"
}
$env:FREEFALL_WINDOWS_E2E = "1"

$rustup = (Get-Command rustup -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $rustup) {
    $rustup = Join-Path $env:USERPROFILE ".cargo\bin\rustup.exe"
    if (-not (Test-Path -LiteralPath $rustup -PathType Leaf)) {
        throw "install rustup to run the Windows tests"
    }
}

# Match the toolchain pinned in CI even when a GNU Cargo is first on PATH.
$toolchain = "1.98.1-x86_64-pc-windows-msvc"
$cargoArgs = @("run", $toolchain, "cargo", "test", "--locked", "--manifest-path", $manifest,
    "-p", "freefall-windows", "--test", "e2e_windows")

# The test names, as the test binary lists them.
$listed = & $rustup @cargoArgs '--' --list --format terse
if ($LASTEXITCODE -ne 0) {
    throw "the Windows e2e tests failed to build or list (exit $LASTEXITCODE); see the output above"
}
$names = @($listed | ForEach-Object { if ($_ -match "^(.+): test$") { $Matches[1] } })
if (-not $names) { throw "the Windows e2e test binary listed no tests" }

$failed = @()
foreach ($name in $names) {
    Write-Host "== $name"
    & $rustup @cargoArgs '--' --exact $name --test-threads=1 --nocapture
    if ($LASTEXITCODE -ne 0) { $failed += $name }
}
if ($failed) { throw "failed: $($failed -join ', ')" }
Write-Host "all $($names.Count) end-to-end tests passed"
