<#
Install Orca on a Windows PC and run it as a server for the local network. Run it on that PC, as the user who logs on
there, from an administrator session (an SSH session of an administrator is one):

  powershell -NoProfile -ExecutionPolicy Bypass -File orca-server-setup.ps1 -Address <IPv4 of this PC> -Version <x.y.z>

-Version is the version of the other Orca computers (`orca --version`). It installs Orca, writes serve.cmd, adds the logon
task `OrcaServer` and a firewall rule for the local subnet on private networks, and starts the server. When a server already
listens on the port, it only makes the desktop icon "Orca (<PC> server)" again. The user opens Orca there with that icon: the
normal Orca icon says that Orca is already open, because the server holds the profile. The icon holds a pairing code of this PC,
and the script does not print it.
#>
param(
  [Parameter(Mandatory)][string]$Address,
  [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
  [int]$Port = 6768
)
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'

$exe = "$env:LOCALAPPDATA\Programs\orca\resources\bin\orca.exe"
function Add-Icon {
  $r = & $exe pair --address $Address --json | Out-String | ConvertFrom-Json
  $url = if ($r.webClientUrl) { $r.webClientUrl } else { $r.result.webClientUrl }
  $edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
  if (-not $url -or -not (Test-Path -LiteralPath $edge)) { 'WARNING: no desktop icon made (no web address from Orca, or no Edge)'; return }
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) "Orca ($env:COMPUTERNAME server).lnk"))
  $s.TargetPath = $edge; $s.Arguments = "--user-data-dir=`"$env:LOCALAPPDATA\OrcaWebClient`" --app=`"$url`""
  $s.IconLocation = "$env:LOCALAPPDATA\Programs\orca\Orca.exe,0"; $s.Save()
  "desktop icon: Orca ($env:COMPUTERNAME server)"
}

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { "a server already listens on port ${Port}: only the icon is new"; Add-Icon; exit 0 }
if (-not (Get-NetIPAddress -IPAddress $Address -ErrorAction SilentlyContinue)) { "$Address is not an address of this PC: nothing changed"; exit 1 }
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { 'run it from an administrator session: the firewall rule needs it. Nothing changed'; exit 1 }

if (Test-Path -LiteralPath $exe) { "Orca is installed: $(& $exe --version)" } else {
  [Net.ServicePointManager]::SecurityProtocol = 'Tls12'
  $name = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'orca-windows-setup-arm64.exe' } else { 'orca-windows-setup.exe' }
  $asset = (Invoke-RestMethod "https://api.github.com/repos/stablyai/orca/releases/tags/v$Version").assets | Where-Object { $_.name -eq $name }
  if ($asset.digest -notmatch '^sha256:[0-9a-f]{64}$') { "release v$Version has no $name with a checksum"; exit 1 }
  $dir = Join-Path $env:TEMP "orca-setup-$Version"; New-Item -ItemType Directory -Force $dir | Out-Null
  $file = Join-Path $dir $name
  & curl.exe -sSL --fail -o $file $asset.browser_download_url
  if ($LASTEXITCODE) { "download failed: curl exit $LASTEXITCODE"; exit 1 }
  $sum = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
  $sign = (Get-AuthenticodeSignature -LiteralPath $file).Status
  if ("sha256:$sum" -ne $asset.digest -or $sign -ne 'Valid') { "the installer is not the published file (signature: $sign): not started. It is in $dir"; exit 1 }
  $p = Start-Process -FilePath $file -ArgumentList '/S' -PassThru; $p.WaitForExit()
  Remove-Item -LiteralPath $dir -Recurse -Force
  if ($p.ExitCode -or -not (Test-Path -LiteralPath $exe)) { "the installer failed: exit $($p.ExitCode)"; exit 1 }
  "installed Orca $(& $exe --version)"
}

$dir = "$env:LOCALAPPDATA\orca-server"; New-Item -ItemType Directory -Force $dir | Out-Null
[IO.File]::WriteAllText("$dir\serve.cmd", "@echo off`r`ncd /d %USERPROFILE%`r`n`"$exe`" serve --bind $Address --port $Port --pairing-address $Address --no-pairing > `"$dir\serve.log`" 2>&1`r`n")

$user = "$env:COMPUTERNAME\$env:USERNAME"
$task = @{
  Action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless cmd.exe /c `"$dir\serve.cmd`""
  Trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
  Principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
  Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
}
Register-ScheduledTask -TaskName 'OrcaServer' @task -Force | Out-Null
Get-NetFirewallRule -DisplayName 'Orca server (LAN)' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'Orca server (LAN)' -Direction Inbound -Protocol TCP -LocalPort $Port -Profile Private -RemoteAddress LocalSubnet -Action Allow | Out-Null
Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq 'Public' } | ForEach-Object { "WARNING: network $($_.InterfaceAlias) is Public, so the firewall rule does not open the port there" }

# The task runs in the desktop session of the user: with nobody logged on, it starts at the next logon.
Start-ScheduledTask -TaskName 'OrcaServer'
foreach ($i in 1..120) {  # the first start can take more than 40 s
  Start-Sleep 1
  if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { "the Orca server listens on ${Address}:$Port"; Add-Icon; exit 0 }
}
"no server on port $Port after 120 s: read $dir\serve.log"; exit 1
