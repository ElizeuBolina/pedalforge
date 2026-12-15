; Inno Setup script for the PedalForge installer (Windows, per user, no administrator).
;
;   iscc /DAppVersion=2.7.0 release\installer.iss   ->   dist\PedalForge-2.7.0-setup.exe
;
; Run after PyInstaller (dist\Loader Zoom). "Build exe.bat" and the release workflow call it.
; It installs into %LOCALAPPDATA%\Programs\PedalForge\Loader Zoom: a folder the user can write to,
; so the app's own "Atualizar" (loader/updates.py, which swaps the "Loader Zoom" folder) keeps
; working. The release .zip stays: it is what that update downloads.
; Uninstalling keeps the settings (%APPDATA%\pedalforge) and the patch backups.

#ifndef AppVersion
  #error Pass the version: iscc /DAppVersion=x.y.z release\installer.iss
#endif

#define AppName "PedalForge"
#define AppFolder "Loader Zoom"
#define AppExe "PedalForge.exe"
#define AppUrl "https://github.com/jrgomessep/pedalforge"

[Setup]
; Never change AppId: Windows finds the installed copy (upgrade, uninstall) by it.
AppId={{8AA3E014-1025-4D08-ADCA-5767DA3089FD}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Eroaldo Jr (PedalForge Lab)
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
PrivilegesRequired=lowest
; PySide6 (Qt 6) runs only on Windows 10 and 11: refuse older systems instead of installing an app that
; cannot open (app/oscheck.py says the same to the portable .zip and the source code)
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=..\loader\icon.ico
UninstallDisplayIcon={app}\{#AppFolder}\{#AppExe}
; loader/updates.py (sync_installed_version) rewrites DisplayVersion/DisplayName after the app updates itself
UninstallDisplayName={#AppName} {#AppVersion}
OutputDir=..\dist
OutputBaseFilename={#AppName}-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=auto

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; an upgrade starts from a clean program folder (files the new version no longer has do not linger)
Type: filesandordirs; Name: "{app}\{#AppFolder}"
Type: filesandordirs; Name: "{app}\{#AppFolder}.old"

[Files]
Source: "..\dist\{#AppFolder}\*"; DestDir: "{app}\{#AppFolder}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppFolder}\{#AppExe}"; WorkingDir: "{app}\{#AppFolder}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppFolder}\{#AppExe}"; WorkingDir: "{app}\{#AppFolder}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppFolder}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; what the app's own update may leave next to the program (the swapped-out folder)
Type: filesandordirs; Name: "{app}\{#AppFolder}"
Type: filesandordirs; Name: "{app}\{#AppFolder}.old"
