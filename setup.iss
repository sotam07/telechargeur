; Installateur du Telechargeur (Inno Setup 6). Fabrique par fabriquer_setup.bat.
#define AppName "Telechargeur"
#define AppVersion "2.0"

[Setup]
AppId={{6C1B7E2A-4F3D-4C1B-9A57-7E1C0B5D2A91}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=prodbysotam
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=dist_setup
OutputBaseFilename=Setup Telechargeur
SetupIconFile=icone.ico
UninstallDisplayIcon={app}\Telechargeur.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Creer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[Files]
Source: "dist\Telechargeur\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "icone.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "bin\ffmpeg.exe"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "bin\ffprobe.exe"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "bin\deno.exe"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "bin\yt-dlp.exe"; DestDir: "{app}\bin"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\Telechargeur.exe"; IconFilename: "{app}\icone.ico"; AppUserModelID: "prodbysotam.Telechargeur"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\Telechargeur.exe"; IconFilename: "{app}\icone.ico"; AppUserModelID: "prodbysotam.Telechargeur"; Tasks: desktopicon

[Run]
Filename: "{app}\Telechargeur.exe"; Description: "Lancer le Telechargeur"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; yt-dlp.exe se met a jour tout seul : on supprime aussi ses fichiers temporaires
Type: filesandordirs; Name: "{app}\bin"
