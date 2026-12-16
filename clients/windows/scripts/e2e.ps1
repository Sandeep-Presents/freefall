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
# It injects input into the fixture window only (and holds Shift for a moment
# in the drive test) and captures the screen in-process; nothing leaves the
# machine. Use the MSVC toolchain: the GNU one has no working dlltool here.
param([string]$Python = "")

$ErrorActionPreference = "Stop"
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

$cargo = Get-Command cargo -ErrorAction Stop
if ((& $cargo --version) -match "gnu") {
    Write-Warning "this cargo targets windows-gnu; use the MSVC toolchain (rustup default stable-x86_64-pc-windows-msvc)"
}

# The test names, as the test binary lists them.
$listed = & cargo test --locked --manifest-path $manifest -p freefall-windows --test e2e_windows -- --list --format terse 2>$null
$names = @($listed | ForEach-Object { if ($_ -match "^(.+): test$") { $Matches[1] } })
if (-not $names) { throw "the e2e_windows tests did not build or list" }

$failed = @()
foreach ($name in $names) {
    Write-Host "== $name"
    & cargo test --locked --manifest-path $manifest -p freefall-windows --test e2e_windows -- --exact $name --test-threads=1 --nocapture
    if ($LASTEXITCODE -ne 0) { $failed += $name }
}
if ($failed) { throw "failed: $($failed -join ', ')" }
Write-Host "all $($names.Count) end-to-end tests passed"
