# Test only a disposable installation, with local parts and an offline restart.
$ErrorActionPreference="Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$compiler="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$work=(New-Item -ItemType Directory "build\update-$([guid]::NewGuid())").FullName
$app="$work\App"
$exe="$app\InvoiceImport.exe"
& $compiler /nologo /resource:packaging\release.xml,release.xml /main:TestUpdates "/out:$work\Test.exe" packaging\Updater.cs tests\TestUpdates.cs
if($LASTEXITCODE){throw "Compile tests"}
& "$work\Test.exe"
if($LASTEXITCODE){throw "Verification"}
# Separate setup identity, no registration or shortcuts, same release tree.
$iss=(Get-Content packaging/InvoiceImport.iss -Raw).Replace('4202F56E-75B6-4931-A034-B0F4E36D7FD8',[guid]::NewGuid().ToString())
$iss=$iss.Replace('[Setup]',"[Setup]`nUninstallable=no`nUsePreviousAppDir=no").Replace('..\src\',"$PWD\src\").Replace('..\build\',"$PWD\build\")
$iss=$iss.Substring(0,$iss.IndexOf('[Tasks]'))
Set-Content "$work\Test.iss" $iss
& build/tools/IS/ISCC.exe /Q "/O$work" "$work\Test.iss"
if($LASTEXITCODE){throw "Isolated installer"}
New-Item $app -ItemType Directory | Out-Null
Set-Content "$work\Old.cs" '[assembly:System.Reflection.AssemblyInformationalVersion("1.1.4")] class Old { static void Main(){} }'
& $compiler /nologo "/out:$exe" "$work\Old.cs"
if($LASTEXITCODE){throw "Baseline stub"}
Set-Content "$app\fixture.txt" "synthetic"
$parts=(Resolve-Path dist/updates).Path
# Give the fixture its own application and installer mutexes even if production is open.
$testName="InvoiceImport-Test-$([guid]::NewGuid())"
$env:TEST_ENTRY="$work/start.py"
(Get-Content packaging/start.py -Raw).Replace('InvoiceImport-4202F56E',$testName) | Set-Content $env:TEST_ENTRY -Encoding utf8
$source=(Get-Content packaging/Updater.cs -Raw).Replace('InvoiceImport-4202F56E',$testName).Replace('current,Fetch,setup',('current,n=>File.OpenRead(@"'+$parts+'/"+n),setup')).Replace('--after-update','--after-update --self-check')
$source=$source.Replace('Install(setup,Path',('Install(@"'+$work+'\InvoiceImport-Setup.exe",Path'))
$source=$source.Replace('window.Show();','window.Opacity=0;')
if(!$source.Contains('current,n=>File.OpenRead') -or !$source.Contains('--self-check') -or $source.Contains('Install(setup,')){throw "Missing mocks"}
$source=$source.Replace('catch (Exception) {','catch (Exception error) { File.WriteAllText("failure.txt",error.ToString());').Replace('throw new IOException();','throw new IOException("update failed");').Replace('/VERYSILENT','/LOG=setup.log /VERYSILENT')
Set-Content "$work\Mock.cs" $source -Encoding utf8BOM
& $compiler /nologo /resource:packaging\release.xml,release.xml "/out:$app\Updater.exe" "$work\Mock.cs"
if($LASTEXITCODE){throw "Compile mock"}
$env:QT_QPA_PLATFORM='offscreen'
$env:TEST_APP=$exe
$python=(Resolve-Path build/venv/Scripts/python.exe).Path
Push-Location $work
try {
    & $python -c "import os,sys,runpy; entry=runpy.run_path(os.environ['TEST_ENTRY']); sys.executable=os.environ['TEST_APP']; sys.frozen=True; entry['updating'](); sys.exit(9)"
    if($LASTEXITCODE){throw "Startup handoff"}
    for($i=0;$i -lt 120;$i++){
        if(Test-Path 'InvoiceImport-11-*/PASS'){break}
        if(Test-Path failure.txt){throw (Get-Content failure.txt -Raw)}
        Start-Sleep 1
    }
    if(!(Test-Path 'InvoiceImport-11-*/PASS')){throw "Restart self-check"}
    if((Get-Item $exe).VersionInfo.ProductVersion -ne '1.1.5'){throw "Update install"}
    if((Get-Content "$app\fixture.txt") -ne "synthetic"){throw "Fixture"}
    Write-Output "PASS automatic 1.1.4 to 1.1.5, fixture, restart"
} finally {Pop-Location}
