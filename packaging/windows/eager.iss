; Inno Setup script for Eager (Windows installer)
; Compile with: iscc packaging/windows/eager.iss

#define AppName "Eager"
#define AppVersion "0.10.0"
#define AppPublisher "Cooper"
#define AppURL "https://github.com/CooperElektrik/Eager"
#ifndef AppSourceDir
  #define AppSourceDir "..\..\dist\windows"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist\windows-installer"
#endif

[Setup]
; NOTE: AppId must never change across releases; double opening brace escapes '{'.
AppId={{1B761411-7F44-4651-84FC-B58F9F8EBBDB}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
AllowNoIcons=yes
LicenseFile=..\..\LICENSE
OutputDir={#OutputDir}
OutputBaseFilename={#AppName}-{#AppVersion}-setup
SetupIconFile=
Compression=lzma2/ultra64
SolidCompression=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
ChangesAssociations=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Remove previous PyInstaller _internal directory before copying new onedir files
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; Associate .es screenplays via HKA (HKCU for per-user, HKLM for admin installs)
Root: HKA; Subkey: "Software\Classes\.es"; ValueType: string; ValueName: ""; ValueData: "EagerScriptFile"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.es\OpenWithProgids"; ValueType: string; ValueName: "EagerScriptFile"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\EagerScriptFile"; ValueType: string; ValueName: ""; ValueData: "Eager-Script Screenplay"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\EagerScriptFile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\eager.exe,0"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\EagerScriptFile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\eager.exe"" run ""%1"""; Flags: uninsdeletekey

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\eager.exe"; Parameters: "run ""{app}\examples\demo_story.es"""; WorkingDir: "{app}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\eager.exe"; Parameters: "run ""{app}\examples\demo_story.es"""; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\eager.exe"; Parameters: "run ""{app}\examples\demo_story.es"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
