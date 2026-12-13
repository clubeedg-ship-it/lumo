# Hermes <-> AutoCAD PoC setup. Run in PowerShell AS ADMINISTRATOR.
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$key = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINqm3fw3CdlsRUYkGMo6+sIFtMy6woqqQT6TFFjQPPrp hermeslocal-cadwin'

Write-Host '1/5 Tailscale install' -ForegroundColor Cyan
$ts = "$env:ProgramFiles\Tailscale\tailscale.exe"
if (-not (Test-Path $ts)) {
  $msi = "$env:TEMP\tailscale.msi"
  Invoke-WebRequest 'https://pkgs.tailscale.com/stable/tailscale-setup-latest-amd64.msi' -OutFile $msi -UseBasicParsing
  Start-Process msiexec.exe -ArgumentList "/i `"$msi`" /qn /norestart" -Wait
}

Write-Host '2/5 OpenSSH Server (can take a few minutes)' -ForegroundColor Cyan
$cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server*'
if ($cap.State -ne 'Installed') { Add-WindowsCapability -Online -Name $cap.Name | Out-Null }
Set-Service sshd -StartupType Automatic
Start-Service sshd
New-ItemProperty -Path 'HKLM:\SOFTWARE\OpenSSH' -Name DefaultShell -Value "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -PropertyType String -Force | Out-Null

Write-Host '3/5 Key + firewall (SSH allowed only from hermeslocal)' -ForegroundColor Cyan
$ak = "$env:ProgramData\ssh\administrators_authorized_keys"
if (-not (Select-String -Path $ak -SimpleMatch $key -Quiet -ErrorAction SilentlyContinue)) { Add-Content -Path $ak -Value $key }
icacls $ak /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F' | Out-Null
$ud = "$env:USERPROFILE\.ssh"; New-Item -ItemType Directory -Force $ud | Out-Null
if (-not (Select-String -Path "$ud\authorized_keys" -SimpleMatch $key -Quiet -ErrorAction SilentlyContinue)) { Add-Content -Path "$ud\authorized_keys" -Value $key }
Disable-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue
if (-not (Get-NetFirewallRule -Name 'hermes-ssh' -ErrorAction SilentlyContinue)) {
  New-NetFirewallRule -Name 'hermes-ssh' -DisplayName 'SSH from hermeslocal (Tailscale)' -Direction Inbound -Protocol TCP -LocalPort 22 -RemoteAddress 100.68.94.38 -Action Allow -Profile Any | Out-Null
}
Restart-Service sshd

Write-Host '4/5 Autodesk check' -ForegroundColor Cyan
Get-ChildItem "$env:ProgramFiles\Autodesk" -Directory -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name
Get-ChildItem "$env:ProgramFiles\Autodesk" -Recurse -Depth 2 -Filter accoreconsole.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName

Write-Host '5/5 Tailscale login: sign in with the SAME account as your iPhone' -ForegroundColor Cyan
& $ts up --unattended --hostname cad-win
& $ts ip -4
Write-Host "DONE  USER=$env:USERNAME  HOST=$env:COMPUTERNAME" -ForegroundColor Green
