; PluckPlay Windows x64 Installer (Inno Setup 6)
#ifndef AppVersion
  #define AppVersion "2.0.20"
#endif
#ifndef SourceDir
  #define SourceDir "."
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif
#ifndef OutputBase
  #define OutputBase "PluckPlay-" + AppVersion + "-Windows-x64-Setup"
#endif
#ifndef IconFile
  #define IconFile "..\assets\pluckplay.ico"
#endif

[Setup]
AppId={{7A4E5D2B-4F8C-4B9E-9A1D-8C2F3E4D5A6B}
AppName=PluckPlay
AppVersion={#AppVersion}
AppVerName=PluckPlay {#AppVersion}
AppPublisher=PluckTen Studios
DefaultDirName={localappdata}\Programs\PluckPlay
DefaultGroupName=PluckPlay
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBase}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\resources\app\pluckplay.ico
UninstallDisplayName=PluckPlay
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
CloseApplicationsFilter=PluckPlay.exe,PluckPlayBackend.exe
RestartApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\PluckPlay"; Filename: "{app}\PluckPlay.exe"; IconFilename: "{app}\resources\app\pluckplay.ico"
Name: "{autodesktop}\PluckPlay"; Filename: "{app}\PluckPlay.exe"; IconFilename: "{app}\resources\app\pluckplay.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\PluckPlay.exe"; Description: "{cm:LaunchProgram,PluckPlay}"; Flags: nowait postinstall skipifsilent
