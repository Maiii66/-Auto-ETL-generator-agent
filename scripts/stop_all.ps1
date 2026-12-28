$titles = @("Auto ETL - Worker", "Auto ETL - Watchers", "Auto ETL - UI")

foreach ($title in $titles) {
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.Name -eq "powershell.exe" -or $_.Name -eq "pwsh.exe"
        } |
        Where-Object {
            $_.CommandLine -match [regex]::Escape($title)
        } |
        ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force
        }
}

Write-Host "Stopped Auto ETL windows."
