param([switch]$Initialize)
$ErrorActionPreference="Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
Add-Type -AssemblyName System.Security
$key="secrets/release.dpapi"
$pub="packaging/release.xml"
$rsa=New-Object System.Security.Cryptography.RSACryptoServiceProvider(3072)
$rsa.PersistKeyInCsp=$false
if($Initialize){
    if((Test-Path $pub) -or (Test-Path $key)){throw "Signing key exists"}
    New-Item secrets -ItemType Directory -Force | Out-Null
    $blob=[Security.Cryptography.ProtectedData]::Protect($rsa.ExportCspBlob($true),$null,'CurrentUser')
    [IO.File]::WriteAllBytes("$PWD/$key",$blob)
    Set-Content $pub $rsa.ToXmlString($false) -Encoding ascii
    return
}
$rsa.ImportCspBlob([Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes("$PWD/$key"),$null,'CurrentUser'))
if($rsa.ToXmlString($false) -cne (Get-Content $pub -Raw).Trim()){throw "Wrong release key"}
$setup=Get-Item dist/InvoiceImport-Setup.exe
$v=$setup.VersionInfo.FileVersion.Trim() -replace '\.0$',''
if($v -notmatch '^\d+\.\d+\.\d+$'){throw "Unexpected version $v"}
$root="dist/updates"
New-Item "$root/$v" -ItemType Directory -Force | Out-Null
$stream=$setup.OpenRead()
try {
    $message="$v $($stream.Length) $((Get-FileHash -InputStream $stream).Hash)"
    $stream.Position=0
    $buffer=New-Object byte[] (16MB)
    $i=0
    while(($n=$stream.Read($buffer,0,$buffer.Length)) -gt 0){
        $part=[IO.File]::Create("$PWD/$root/$v/$i.bin")
        try {$part.Write($buffer,0,$n)} finally {$part.Dispose()}
        $i++
    }
    $signature=$rsa.SignData([Text.Encoding]::ASCII.GetBytes($message),'SHA256')
    Set-Content "$root/latest.txt" "$message $([Convert]::ToBase64String($signature))" -Encoding ascii
} finally {$stream.Dispose()}
