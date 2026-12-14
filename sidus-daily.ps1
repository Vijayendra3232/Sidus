<#
  SIDUS daily report.

  Logs in to SIDUS, reads the student's assessments, writes a report with the
  pending assessments for each subject, and shows a Windows notification.

  Run by hand:  powershell.exe -NoProfile -ExecutionPolicy Bypass -File sidus-daily.ps1
#>
[CmdletBinding()]
param(
    [string]$ReportDir = ''
)

$ErrorActionPreference = 'Stop'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $ReportDir) { $ReportDir = Join-Path $scriptDir 'reports' }
$apiBase = 'https://server.sidus.net/api'

function Get-Login {
    $path = Join-Path $scriptDir 'credentials.json'
    if (-not (Test-Path $path)) { throw "Missing credentials file: $path" }
    return (Get-Content -Raw -Path $path | ConvertFrom-Json)
}

function Send-WhatsApp {
    # Sends a short summary to WhatsApp through the Sent API.
    # Needs whatsapp.json with api_key, template_id and to.
    param([int]$Count, [string]$NextText)

    $path = Join-Path $scriptDir 'whatsapp.json'
    if (-not (Test-Path $path)) {
        Write-Output 'WhatsApp is not set up. Skipped.'
        return
    }

    $cfg = Get-Content -Raw -Path $path | ConvertFrom-Json
    if (-not $cfg.api_key -or -not $cfg.template_id -or -not $cfg.to) {
        Write-Output 'WhatsApp settings are incomplete. Skipped.'
        return
    }

    $channel = @('sent')
    if ($cfg.channel) { $channel = @($cfg.channel) }

    $payload = @{
        to       = @($cfg.to)
        channel  = $channel
        template = @{
            id         = $cfg.template_id
            parameters = @{ count = "$Count"; next = $NextText }
        }
    } | ConvertTo-Json -Depth 6 -Compress

    $base = 'https://api.sent.dm/v3'
    $headers = @{ 'x-api-key' = $cfg.api_key }

    try {
        $res = Invoke-RestMethod -Uri "$base/messages" -Method Post -Headers $headers `
            -ContentType 'application/json' -Body $payload

        $messageId = $res.data.recipients[0].message_id
        Start-Sleep -Seconds 3
        $status = Invoke-RestMethod -Uri "$base/messages/$messageId" -Headers $headers

        $state = $status.data.status
        $reason = ($status.data.events | Where-Object { $_.status -eq $state } | Select-Object -First 1).reason
        if ($reason) {
            Write-Output "Phone message: $state ($reason)"
        }
        else {
            Write-Output "Phone message: $state"
        }
    }
    catch {
        Write-Warning "Phone send failed: $($_.Exception.Message)"
    }
}

function Send-Telegram {
    # Sends the full report to Telegram. Free. Needs telegram.json with bot_token and chat_id.
    param([string]$Text)

    $path = Join-Path $scriptDir 'telegram.json'
    if (-not (Test-Path $path)) {
        Write-Output 'Telegram is not set up. Skipped.'
        return
    }

    $cfg = Get-Content -Raw -Path $path | ConvertFrom-Json
    if (-not $cfg.bot_token -or -not $cfg.chat_id) {
        Write-Output 'Telegram settings are incomplete. Skipped.'
        return
    }

    $payload = @{ chat_id = "$($cfg.chat_id)"; text = $Text; disable_web_page_preview = $true } |
        ConvertTo-Json -Compress

    try {
        Invoke-RestMethod -Uri "https://api.telegram.org/bot$($cfg.bot_token)/sendMessage" `
            -Method Post -ContentType 'application/json' -Body $payload | Out-Null
        Write-Output 'Telegram message sent.'
    }
    catch {
        Write-Warning "Telegram send failed: $($_.Exception.Message)"
    }
}

function Send-Toast {
    param([string]$Title, [string]$Text)
    try {
        [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
        $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
            [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
        $nodes = $template.GetElementsByTagName('text')
        $nodes.Item(0).AppendChild($template.CreateTextNode($Title)) | Out-Null
        $nodes.Item(1).AppendChild($template.CreateTextNode($Text)) | Out-Null
        $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Windows PowerShell').Show($toast)
    }
    catch {
        Write-Warning "Could not show the notification: $($_.Exception.Message)"
    }
}

$login = Get-Login
$body = @{ email = $login.email; password = $login.password } | ConvertTo-Json -Compress

try {
    Invoke-WebRequest -Uri "$apiBase/auth/login" -Method Post -Body $body `
        -ContentType 'application/json' -SessionVariable session -UseBasicParsing | Out-Null
}
catch {
    Send-Toast -Title 'SIDUS report failed' -Text 'Sign-in failed. Check the login details.'
    throw "Sign-in failed: $($_.Exception.Message)"
}

$response = Invoke-WebRequest -Uri "$apiBase/v1/student-portal/me/assessments" -WebSession $session -UseBasicParsing
$all = ($response.Content | ConvertFrom-Json).data

# ACTIVE means the submission window is open and nothing is submitted yet.
$pending = @($all | Where-Object { $_.computedStatus -eq 'ACTIVE' })

$today = (Get-Date).Date
$stamp = Get-Date -Format 'yyyy-MM-dd'
$lines = New-Object System.Collections.Generic.List[string]

$header = 'SIDUS pending assessments'
$when = (Get-Date).ToString('ddd, dd MMM yyyy, h:mm tt')
$lines.Add($header)
$lines.Add('')
$lines.Add("Time: $when")
$lines.Add("Pending: $($pending.Count)")

if ($pending.Count -eq 0) {
    $lines.Add('')
    $lines.Add('Nothing is pending.')
}
else {
    $lines.Add('')
    $lines.Add('By subject:')

    $groups = $pending | Group-Object { $_.subject.code } | Sort-Object {
        ($_.Group | Measure-Object -Property dueDate -Minimum).Minimum
    }

    foreach ($group in $groups) {
        $subject = $group.Group[0].subject
        $lines.Add('')
        $lines.Add("$($subject.code) - $($subject.name) ($($group.Count))")

        foreach ($item in ($group.Group | Sort-Object dueDate)) {
            $dueText = 'no due date'
            if ($item.dueDate) {
                $due = ([datetime]$item.dueDate).Date
                $dueText = 'due ' + $due.ToString('dd MMM')
                if ($due -eq $today) { $dueText = 'due TODAY' }
                elseif ($due -eq $today.AddDays(1)) { $dueText = 'due TOMORROW' }
            }
            $method = ($item.method -replace '_', ' ').ToLower()
            $lines.Add("  - $($item.title) [$method] - $dueText")
        }
    }

    $dueToday = @($pending | Where-Object { $_.dueDate -and ([datetime]$_.dueDate).Date -eq $today })
    if ($dueToday.Count -gt 0) {
        $lines.Add('')
        $lines.Add("Due today: $($dueToday.Count)")
        foreach ($item in $dueToday) {
            $lines.Add("  - $($item.subject.code) $($item.title)")
        }
    }
}

$lines.Add('')
$lines.Add('Source: sidus.net, Assessments module.')

if (-not (Test-Path $ReportDir)) { New-Item -ItemType Directory -Path $ReportDir | Out-Null }
$reportPath = Join-Path $ReportDir "sidus-$stamp.txt"
$lines | Set-Content -Path $reportPath -Encoding UTF8
$lines | Set-Content -Path (Join-Path $ReportDir 'latest.txt') -Encoding UTF8

$report = $lines -join [Environment]::NewLine
Write-Output $report
Write-Output ''
Write-Output "Saved: $reportPath"

$firstDue = @($pending | Where-Object { $_.dueDate } | Sort-Object dueDate | Select-Object -First 1)
$nextText = 'nothing due'
if ($firstDue.Count -gt 0) {
    $nextText = "$($firstDue[0].subject.code) $($firstDue[0].title), due " + ([datetime]$firstDue[0].dueDate).ToString('dd MMM')
}

$toastText = "$($pending.Count) assessment(s) pending. Next: $nextText."
Send-Toast -Title 'SIDUS daily report' -Text $toastText
Send-Telegram -Text $report
Send-WhatsApp -Count $pending.Count -NextText $nextText
