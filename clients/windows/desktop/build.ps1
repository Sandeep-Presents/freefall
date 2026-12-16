param([Parameter(Mandatory)][string]$Runtime)
$ErrorActionPreference = 'Stop'
$Runtime = (Resolve-Path -LiteralPath $Runtime).Path
foreach ($file in 'brain\python\python.exe','bin\freefall-windows.exe') {
    if (!(Test-Path -LiteralPath (Join-Path $Runtime $file))) { throw "Missing $file in $Runtime" }
}
$fx = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319'
$refs = 'PresentationFramework','PresentationCore','WindowsBase' | ForEach-Object { "/reference:$fx\WPF\$_.dll" }
& "$fx\csc.exe" /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ "/out:$Runtime\FreefallDesk.exe" @refs /reference:System.Xaml.dll /reference:System.Web.Extensions.dll /reference:System.Security.dll "$PSScriptRoot\Desktop.cs" "$PSScriptRoot\Runner.cs"
if ($LASTEXITCODE) { throw "C# build failed" }
Copy-Item -LiteralPath "$PSScriptRoot\Window.xaml","$PSScriptRoot\bridge.py" -Destination $Runtime -Force
