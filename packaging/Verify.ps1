# Fresh per-user installation only. Refuse to touch an existing installation or shortcuts.
$ErrorActionPreference="Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$key='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{4202F56E-75B6-4931-A034-B0F4E36D7FD8}_is1'
if ((Test-Path $key) -or (Test-Path "$env:LOCALAPPDATA\Programs\InvoiceImport\InvoiceImport.exe")){throw "Existing installation"}
$check=New-Item -ItemType Directory -Path "build\Verify-$([guid]::NewGuid().ToString('N').Substring(0,8))"
$dir=Join-Path $check.FullName 'App'
function Invoke-VerifiedProcess([string]$file,[string]$parameters){
    $proc=Start-Process -FilePath $file -ArgumentList $parameters -WorkingDirectory $check.FullName -WindowStyle Hidden -PassThru
    if(!$proc.WaitForExit(120000)){throw "Timeout $file"}
    if($proc.ExitCode -ne 0){throw "$file returned $($proc.ExitCode)"}
}
$setup=(Resolve-Path dist\InvoiceImport-Setup.exe).Path
$flags='/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOICONS /TASKS="" /DIR="'+$dir+'"'
Write-Output $check.FullName
$baseline=(Resolve-Path build/Baseline-1.0.exe).Path
if ((Get-FileHash $baseline).Hash -ne '907005E7F41FE1AE15AF41C4FA059707745435AD49BD920020AA8B7BE7024191'){throw "Unexpected baseline"}
$exe=Join-Path $dir "InvoiceImport.exe"
$settings=Join-Path $check.FullName 'Fixture'
New-Item -Path $settings -ItemType Directory | Out-Null
Set-Content -LiteralPath "$settings/settings.ini" -Value "[General]`nlanguage=UA`ncents=1250`nroot=$($settings.Replace('\','/'))"
Set-Content -LiteralPath "$settings/document.txt" -Value "synthetic 1.0"
Set-Content -LiteralPath "$settings/gemini.dpapi" -Value "synthetic marker"
$before=(Get-FileHash "$settings/*").Hash
function Confirm-Fixture {
    if(Compare-Object $before (Get-FileHash "$settings/*").Hash){throw "Fixture changed"}
}
function Confirm-Installed {
    if((Get-Item $exe).VersionInfo.ProductVersion -ne "1.1.6"){throw "Expected 1.1.6"}
    $env:QT_QPA_PLATFORM="offscreen"
    $env:PYTHONPATH=""
    $env:PYTHONHOME=""
    $oldPath=$env:PATH
    $env:PATH="$env:SystemRoot\System32;$env:SystemRoot"
    try {Invoke-VerifiedProcess $exe '--self-check'} finally {$env:PATH=$oldPath}
    $run=Get-ChildItem -LiteralPath $check.FullName -Directory -Filter 'InvoiceImport-11-*' | Sort-Object LastWriteTime | Select-Object -Last 1
    if(!$run -or !(Test-Path "$($run.FullName)/PASS")){throw "Installed check failed"}
    if((Get-ChildItem $run.FullName -Filter '*.png').Count -ne 8){throw "Missing screenshots"}
    Confirm-Fixture
}
function Remove-TestApplication {
    $uninstall=(Resolve-Path "$dir\unins000.exe").Path
    if ($uninstall -ne (Join-Path $dir 'unins000.exe')){throw "Unexpected uninstall path"}
    Invoke-VerifiedProcess $uninstall "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
    if(Test-Path $exe){throw "Uninstall"}
    Confirm-Fixture
}
try {
    Invoke-VerifiedProcess $baseline $flags
    if((Get-Item $exe).VersionInfo.ProductVersion -ne "1.0.0"){throw "Expected 1.0.0"}
    Invoke-VerifiedProcess $setup $flags
    Confirm-Installed
    Remove-TestApplication
    Invoke-VerifiedProcess $setup $flags
    Confirm-Installed
} finally {
    if(Test-Path "$dir\unins000.exe"){Remove-TestApplication}
}
Write-Output "PASS 1.0 to 1.1, clean install, DPAPI PL UA FHD QHD analytics Excel logout uninstall"
