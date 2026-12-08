# Registers the monthly "VoiceTyping Model Scout" task (run it yourself once: right-click > Run with PowerShell).
# Every 4 weeks, Saturday 04:00 (or at the next start if the PC was off): model_scout.py --notify
#   - looks for new Arabic/Iraqi Whisper models, measures them on your checked recordings, switches only if
#     >= 2 points better; keeps faster-whisper / ctranslate2 current (tested, with rollback); then a notification.
# Undo: Unregister-ScheduledTask -TaskName "VoiceTyping Model Scout" -Confirm:$false
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$act = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\pythonw.exe" -Argument "`"$dir\model_scout.py`" --notify" -WorkingDirectory $dir
$trg = New-ScheduledTaskTrigger -Weekly -WeeksInterval 4 -DaysOfWeek Saturday -At 4am
$set = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "VoiceTyping Model Scout" -Action $act -Trigger $trg -Settings $set -Force `
    -Description "Monthly Arabic/Iraqi model + library check for Voice Typing (model_scout.py)" | Out-Null
$next = (Get-ScheduledTask -TaskName "VoiceTyping Model Scout" | Get-ScheduledTaskInfo).NextRunTime
Write-Host "Done. Next run: $next"
Read-Host "Press Enter to close"
