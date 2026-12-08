param([string]$Out, [int]$Seconds = 16)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$f = New-Object System.Windows.Forms.Form
$f.TopMost = $true; $f.Width = 760; $f.Height = 220; $f.StartPosition = 'Manual'; $f.Location = New-Object System.Drawing.Point(300, 300)
$f.Text = 'Voice Typing insert test (closes by itself)'
$t = New-Object System.Windows.Forms.TextBox
$t.Multiline = $true; $t.Dock = 'Fill'; $t.Font = New-Object System.Drawing.Font('Segoe UI', 14)
$f.Controls.Add($t)
$f.Add_Shown({ $f.Activate(); $t.Focus() })
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = $Seconds * 1000
$timer.Add_Tick({ [IO.File]::WriteAllText($Out, $t.Text, (New-Object System.Text.UTF8Encoding($false))); $f.Close() })
$timer.Start()
[void]$f.ShowDialog()
