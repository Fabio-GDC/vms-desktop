[Setup]
AppId=VMSDesktopClient
AppName=Infinity Cliente
AppVersion=0.3.0
SetupIconFile=infinity.ico
DefaultDirName={localappdata}\Programs\Infinity Cliente
DefaultGroupName=Infinity
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist\installer
OutputBaseFilename=Infinity-Cliente-Windows-x64
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\Infinity-Cliente.exe

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "..\..\dist\Infinity-Cliente\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Infinity Cliente"; Filename: "{app}\Infinity-Cliente.exe"

[Run]
Filename: "{app}\Infinity-Cliente.exe"; Description: "Abrir o Infinity Cliente"; Flags: nowait postinstall skipifsilent
