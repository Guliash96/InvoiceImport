[Setup]
AppId={{4202F56E-75B6-4931-A034-B0F4E36D7FD8}
AppName=InvoiceImport
AppVersion=1.1.6
VersionInfoVersion=1.1.6.0
DefaultDirName={localappdata}\Programs\InvoiceImport
DefaultGroupName=InvoiceImport
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
DisableDirPage=no
WizardStyle=modern
SetupIconFile=..\src\invoice_import\invoice.ico
UninstallDisplayIcon={app}\InvoiceImport.exe
Compression=lzma2/fast
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=InvoiceImport-Setup
CloseApplications=yes
RestartApplications=no
[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"
[Files]
Source: "..\build\release\InvoiceImport\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"
[Icons]
Name: "{group}\InvoiceImport"; Filename: "{app}\InvoiceImport.exe"
Tasks: desktopicon; Name: "{userdesktop}\InvoiceImport"; Filename: "{app}\InvoiceImport.exe"
[Run]
Filename: "{app}\InvoiceImport.exe"; Description: "{cm:LaunchProgram,InvoiceImport}"; Flags: postinstall nowait skipifsilent
