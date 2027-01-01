param([string]$Compiler="$PSScriptRoot\build\tools\IS\ISCC.exe",
      [string]$OCR="$env:ProgramFiles\Tesseract-OCR")
$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
function Invoke-Checked([string]$exe,[string[]]$parameters){
  & $exe @parameters
  if ($LASTEXITCODE -ne 0){throw "$exe failed ($LASTEXITCODE)"}
}
if(!(Test-Path $Compiler)){
  $Compiler=(Get-Command ISCC.exe).Source
}
$py="build\venv\Scripts\python.exe"
if(!(Test-Path $py)){
  Invoke-Checked python @("-m","venv","build\venv")
}
Invoke-Checked $py @("-m","pip","install","--disable-pip-version-check","-q","-r","packaging\requirements.txt")
Invoke-Checked $py @("packaging\icon.py")
Invoke-Checked $py @("-m","PyInstaller","--noconfirm","--windowed","--onedir","--noupx","--name","InvoiceImport",
  "--specpath","build","--workpath","build\freeze","--distpath","build\release",
  "--version-file","$PSScriptRoot\packaging\version.txt","--paths","$PSScriptRoot\src","--hidden-import","PySide6.QtSvg","--icon","$PSScriptRoot\src\invoice_import\invoice.ico",
  "--add-data","$PSScriptRoot\src\invoice_import\*.svg;invoice_import","--add-data","$PSScriptRoot\src\invoice_import\invoice.ico;invoice_import",
  "packaging\start.py")
Invoke-Checked "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" @("/nologo","/target:exe","/resource:packaging\release.xml,release.xml","/out:build\release\InvoiceImport\Updater.exe","packaging\Updater.cs")
$bin="build\release\InvoiceImport\_internal"
$dest="$bin\ocr"
New-Item -ItemType Directory -Force "$dest\tessdata\configs" | Out-Null
Copy-Item "$OCR\tesseract.exe","$OCR\*.dll" $dest
foreach($lang in "pol","eng"){Copy-Item "$OCR\tessdata\$lang.traineddata" "$dest\tessdata"}
foreach($type in "txt","tsv"){Copy-Item "$OCR\tessdata\configs\$type" "$dest\tessdata\configs"}
if (Get-ChildItem build\release -Recurse -Force -File -Include '.env*','*.sqlite','*.dpapi','*.pdf','*.log'){throw "Unexpected private files"}
Invoke-Checked $Compiler @("/Qp","packaging\InvoiceImport.iss")
Get-FileHash dist\InvoiceImport-Setup.exe
