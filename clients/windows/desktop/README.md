# Freefall Desktop for Windows x64

This optional WPF front end uses the Windows runtime from the Freefall MSI.
It supports English and Chinese according to the Windows display language.
It previews tasks only. It does not install a service, alter PATH, or replace
the Windows command line client.

![Offline demo with the Chinese UI](preview.png)

## Build and run

Use a trusted, writable runtime directory. With the verified release MSI in
your current directory, the following PowerShell commands extract its files
without registering a machine-wide installation. Run from the repository root.
The build uses the Windows .NET Framework 4.x compiler and WPF assemblies.

```powershell
$msi = (Resolve-Path .\Freefall-windows-x64.msi).Path
$layout = Join-Path $env:LOCALAPPDATA FreefallPreview
$install = Start-Process msiexec.exe -ArgumentList "/a `"$msi`" TARGETDIR=`"$layout`" /qn" -Wait -PassThru
if ($install.ExitCode) { throw "Extraction failed with $($install.ExitCode)" }
$runtime = Join-Path $layout 'PFiles64\Freefall'
.\clients\windows\desktop\build.ps1 -Runtime $runtime
& "$runtime\FreefallDesk.exe"
```

The build adds FreefallDesk.exe, Window.xaml and bridge.py to the runtime.
The Python worker imports the **bundled** Freefall package. Rebuild the
runtime to test changes in src/freefall. The v0.2.0 x64 layout was tested.

## First preview

1. Choose **Offline demo** and **Run preview** for a scripted example.
   This uses the native client's fake backend without any screen capture.
2. For **ChatGPT · Codex**, first sign in with `codex login`. Selecting
   this profile checks the account and lists models via the local CLI.
   Test refreshes the list. The worker accepts the signed OpenAI Windows x64
   binary in the default global npm installation under %APPDATA%. Custom npm
   prefixes, Store installations and unsigned binaries are unsupported.
   It uses Freefall's restricted Codex app-server session. It never reads
   the CLI's credential files.
3. For other profiles, enter a vision model ID and a trusted Base URL.
   OpenAI compatible uses Chat Completions, so include the API prefix
   (typically /v1). Remote endpoints require HTTPS. Test sends a small
   text request that may incur charges. It does not verify vision support.
4. Save before switching providers to keep edits. Saved profiles including
   keys are encrypted using current-user DPAPI in
   `%LOCALAPPDATA%\FreefallDesk\profiles.dat`. Delete that file with the app
   closed to forget saved profiles. Editing a URL clears the key.
5. Choose a visible application by executable name or the entire primary
   display. Check the destination and scope in the confirmation dialog.
   The selected provider may receive screen images, UI text and the task.
   Full display capture can include the desktop window and earlier activity.
   Clear activity before sharing sensitive screens. Use **Stop** or Esc twice
   to stop a task. Closing the window ends its worker and child processes.

## Offline tests

```powershell
& "$runtime\brain\python\python.exe" -I -B -X utf8 .\clients\windows\desktop\test_desktop.py -v
```

These tests use synthetic frames, a loopback HTTP fixture and mocked Codex
responses. For a GUI smoke test, switch providers, save a dummy key, restart,
check the profile, edit its URL and verify that the password field clears.
Run the offline demo and verify that planned commands appear in Activity.
