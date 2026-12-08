# Makes Voice Typing start automatically when you sign in to Windows, with its round bubble open
# (adds "Voice Typing.lnk" to your Startup folder). Run once:
#   powershell -ExecutionPolicy Bypass -File install_startup.ps1
# To undo: delete "Voice Typing.lnk" from  shell:startup  (or switch it off in Task Manager > Startup apps).
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "Voice Typing.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = Join-Path $dir ".venv\Scripts\pythonw.exe"
$s.Arguments = "voice_typing.py --show"
$s.WorkingDirectory = $dir
$s.IconLocation = Join-Path $dir "assets\voice_typing.ico"
$s.Description = "Voice Typing (F1)"
$s.Save()
Write-Host "Added: $lnk"
Write-Host "Exists: $(Test-Path -LiteralPath $lnk)"
Write-Host "Target: $($sh.CreateShortcut($lnk).TargetPath) $($sh.CreateShortcut($lnk).Arguments)"
