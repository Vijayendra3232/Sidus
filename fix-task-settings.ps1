# Lets the 6 pm task run late when the laptop was off at 6 pm.
$ErrorActionPreference = 'Stop'
Import-Module ScheduledTasks

$name = 'SIDUS Daily Report'
$task = Get-ScheduledTask -TaskName $name

$task.Settings.StartWhenAvailable = $true
$task.Settings.DisallowStartIfOnBatteries = $false
$task.Settings.StopIfGoingOnBatteries = $false
$task.Settings.WakeToRun = $true

Set-ScheduledTask -TaskName $name -Settings $task.Settings | Out-Null

$t = Get-ScheduledTask -TaskName $name
$i = Get-ScheduledTaskInfo -TaskName $name
Write-Output "StartWhenAvailable=$($t.Settings.StartWhenAvailable)"
Write-Output "DisallowStartIfOnBatteries=$($t.Settings.DisallowStartIfOnBatteries)"
Write-Output "WakeToRun=$($t.Settings.WakeToRun)"
Write-Output "State=$($t.State)"
Write-Output "NextRunTime=$($i.NextRunTime)"
