# Waits for one message from you to the bot, saves the chat ID, and sends a test message.
$ErrorActionPreference = 'Stop'

$token = '9279721913:AAErLCnMtMdE8MOunuEfHl5iOWIA7Y2KPgg'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$path = Join-Path $scriptDir 'telegram.json'
$base = "https://api.telegram.org/bot$token"

for ($i = 0; $i -lt 720; $i++) {
    try {
        $res = Invoke-RestMethod -Uri "$base/getUpdates?timeout=20" -TimeoutSec 40
    }
    catch {
        Start-Sleep -Seconds 3
        continue
    }

    $msg = $res.result | Where-Object { $_.message } | Select-Object -Last 1
    if ($msg) {
        $chatId = $msg.message.chat.id
        $cfg = [ordered]@{ bot_token = $token; chat_id = "$chatId" }
        $cfg | ConvertTo-Json | Set-Content -Path $path -Encoding UTF8
        Write-Output "Saved chat_id=$chatId"

        $body = @{ chat_id = "$chatId"; text = 'Setup done. Your SIDUS report comes here every day at 6 pm.' } |
            ConvertTo-Json -Compress
        Invoke-RestMethod -Uri "$base/sendMessage" -Method Post -ContentType 'application/json' -Body $body | Out-Null
        Write-Output 'Test message sent.'
        exit 0
    }
}

Write-Output 'No message from you. Chat ID not saved.'
exit 1
