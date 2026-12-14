# Adds two more runs a day: 08:00 and 13:00 (after 12:50 pm). Keeps the 6 pm run.
$ErrorActionPreference = 'Stop'
Import-Module ScheduledTasks

$name = 'SIDUS Daily Report'
$task = Get-ScheduledTask -TaskName $name

$times = @('08:00', '13:00', '18:00')
$triggers = foreach ($t in $times) {
    $at = [datetime]::ParseExact($t, 'HH:mm', $null)
    New-ScheduledTaskTrigger -Daily -At $at
}

Set-ScheduledTask -TaskName $name -Trigger $triggers | Out-Null

$t = Get-ScheduledTask -TaskName $name
$t.Triggers | ForEach-Object { Write-Output ("Run at " + $_.StartBoundary) }
$t.Actions | ForEach-Object { Write-Output ("Action: " + $_.Execute + " " + $_.Arguments) }
Write-Output ("State: " + $t.State)
