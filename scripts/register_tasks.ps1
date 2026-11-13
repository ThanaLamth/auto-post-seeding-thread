$py = "C:\Users\admin\AppData\Local\Programs\Python\Python312\pythonw.exe"
$wd = "C:\Users\admin\kimq-growth"
$user = "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1) -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
function Reg($name, $arguments, $trigger) {
    $action = New-ScheduledTaskAction -Execute $py -Argument "-m kimq $arguments" -WorkingDirectory $wd
    Register-ScheduledTask -TaskName $name -TaskPath "\KimQ\" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    Write-Output "registered \KimQ\$name"
}
function Every($minutes) {
    New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Minutes $minutes)
}
$start = (Get-Date).Date.AddDays(1).AddHours(19).AddMinutes(30)
Reg "daily-post" "daily --live" (New-ScheduledTaskTrigger -Daily -At $start)
Reg "seed" "seed" (Every 10)
Reg "community" "community" (Every 30)
Reg "telegram" "telegram" (Every 2)
Reg "analyst" "analyst" (Every 180)
Reg "optimize" "optimize" (New-ScheduledTaskTrigger -Daily -At "21:00")
Reg "research" "research" (New-ScheduledTaskTrigger -Daily -At "06:00")
Reg "report" "report" (New-ScheduledTaskTrigger -Daily -At "22:00")