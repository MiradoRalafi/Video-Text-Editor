#define Version GetEnv("APP_VERSION")

[Setup]
AppId={{6C0F3B52-8E0B-4C7C-9A54-2B7B1F6E9D11}
AppName=Video Text Editor
AppVersion={#Version}
DefaultDirName={autopf}\Video Text Editor
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=VideoTextEditor-Setup
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\VideoTextEditor.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[Files]
Source: "..\dist\VideoTextEditor\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Video Text Editor"; Filename: "{app}\VideoTextEditor.exe"
Name: "{autodesktop}\Video Text Editor"; Filename: "{app}\VideoTextEditor.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\VideoTextEditor.exe"; Description: "{cm:LaunchProgram,Video Text Editor}"; Flags: nowait postinstall skipifsilent
