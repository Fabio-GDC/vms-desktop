[Setup]
AppId=VMSDesktopClient
AppName=VMS Desktop Cliente
AppVersion=0.2.0
DefaultDirName={localappdata}\Programs\VMS Desktop Cliente
DefaultGroupName=VMS Desktop
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist\installer
OutputBaseFilename=VMS-Cliente-Windows-x64
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\VMS-Cliente.exe

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "..\..\dist\VMS-Cliente\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\VMS Desktop Cliente"; Filename: "{app}\VMS-Cliente.exe"

[Run]
Filename: "{app}\VMS-Cliente.exe"; Description: "Abrir o VMS Desktop Cliente"; Flags: nowait postinstall skipifsilent
