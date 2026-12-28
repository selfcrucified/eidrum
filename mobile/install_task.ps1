# Run after successful deployment and validation of Cloudflare secrets.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if(!(Test-Path "$root\data\mobile-bridge.json")){throw 'Missing bridge configuration.'}
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if(!(Test-Path $python)){throw 'Missing Python virtual environment.'}
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$task = 'HX Bureau EIDRUM Mobile'
if(Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue){throw 'Mobile task already exists; inspect before replacing.'}
$action = New-ScheduledTaskAction -Execute $python -Argument '-m mobile.host' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
Start-ScheduledTask -TaskName $task
Write-Output 'Task started. Verify bridge connection and desktop client.'
