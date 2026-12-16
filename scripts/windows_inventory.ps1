$ErrorActionPreference = 'Continue'
$projectRoot = Split-Path -Parent $PSScriptRoot
$resultDir = Join-Path $projectRoot 'results\hardware'
New-Item -ItemType Directory -Path $resultDir -Force | Out-Null
$logPath = Join-Path $resultDir 'usb_devices.txt'
if (Test-Path -LiteralPath $logPath) {
    $logPath = Join-Path $resultDir ("usb_devices_{0}.txt" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
}
& {
    "Windows hardware inventory: $(Get-Date -Format o)"
    "Computer: $env:COMPUTERNAME"
    '=== PRESENT USB, AUDIO AND CAMERA DEVICES ==='
    Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '^USB' -or $_.Class -in @('AudioEndpoint','Sound','MEDIA','Camera','Image') } |
        Select-Object Status,Class,FriendlyName,InstanceId | Format-List
    '=== PRESENT DEVICE ERRORS ==='
    Get-CimInstance Win32_PnPEntity | Where-Object { $_.Present -and $_.ConfigManagerErrorCode -ne 0 } |
        Select-Object Name,PNPDeviceID,ConfigManagerErrorCode,Status,StatusInfo | Format-List
    '=== MATCHED USB CAMERA AND MICARRAY PROPERTIES ==='
    $matched = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match 'VID_359F&PID_3400|VID_2B7E&PID_B888|VID_0BDA&PID_5823' }
    foreach ($device in $matched) {
        "--- $($device.InstanceId) ---"
        Get-PnpDeviceProperty -InstanceId $device.InstanceId -ErrorAction Continue |
            Where-Object { $_.KeyName -match 'Problem|Driver|Service|Manufacturer|Location|Parent|BusReportedDeviceDesc|HardwareIds' } |
            Select-Object KeyName,Type,Data | Format-List
    }
    '=== SIGNED DRIVERS ==='
    Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DeviceID -match 'VID_359F&PID_3400|VID_2B7E&PID_B888|VID_0BDA&PID_5823' } |
        Select-Object DeviceName,DeviceID,Manufacturer,DriverProviderName,DriverVersion,InfName,DriverDate,IsSigned | Format-List
    '=== SOUND DEVICES ==='
    Get-CimInstance Win32_SoundDevice | Select-Object Name,Status,PNPDeviceID,Manufacturer | Format-List
} 2>&1 | Out-File -LiteralPath $logPath -Encoding utf8 -Width 240
Write-Output "Saved: $logPath"
