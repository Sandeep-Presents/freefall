param([ValidateSet('debug','release')] [string]$Configuration = 'debug')
$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$out = Join-Path $PSScriptRoot "..\..\target\$Configuration"
if (!(Test-Path "$out\freefall-windows.exe")) { throw 'Build the Rust client first.' }
$exe = Join-Path $out 'FreefallPanel.exe'
$refs = 'WindowsBase','PresentationCore','PresentationFramework','System.Speech' |
    ForEach-Object { "/reference:$framework\WPF\$_.dll" }
& "$framework\csc.exe" /nologo /reference:System.Xaml.dll /codepage:65001 /target:winexe /platform:x64 /warnaserror "/out:$exe" $refs "$PSScriptRoot\Panel.cs"
if ($LASTEXITCODE) { throw 'Panel build failed.' }
Copy-Item "$PSScriptRoot\App.config" "$exe.config"
$test = Start-Process -FilePath $exe -ArgumentList '--self-test' -Wait -PassThru -WindowStyle Hidden
if ($test.ExitCode) { throw "Panel self-test failed: $($test.ExitCode)" }
Write-Output "Built and tested $exe"
