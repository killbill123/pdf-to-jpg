; Inno Setup script for PDF to JPG Converter
; Built automatically by GitHub (see .github/workflows/build.yml)

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "PDF to JPG Converter"
#define AppExe  "PDF to JPG Converter.exe"

[Setup]
; Do NOT change AppId - it is how updates recognise the installed app
AppId={{7C1E5B0A-4D3F-4E8B-9A27-5F6D2C8E91B4}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Randy
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Per-user install: no administrator password needed, so updates are seamless
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=PDF-to-JPG-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=app.ico
CloseApplications=yes
; Tells Windows to refresh its icon cache so a changed app icon shows up right away
ChangesAssociations=yes
UninstallDisplayIcon={app}\{#AppExe}

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\PDF to JPG Converter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Clear out old program files before an update
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; Launches the app after install - also after a silent auto-update
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall
