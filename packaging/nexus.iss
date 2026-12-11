; NEXUS per-user Windows installer. Build with packaging/build_installer.py;
; version values are injected from nexus_version.py (no version stored here).
#ifndef MyAppVersion
  #error MyAppVersion is required. Run packaging/build_installer.py.
#endif
#ifndef MyFileVersion
  #error MyFileVersion is required. Run packaging/build_installer.py.
#endif

[Setup]
AppId={{94B09ABD-9CBA-47A5-B31D-919588F10A7C}
AppName=NEXUS
AppVersion={#MyAppVersion}
AppVerName=NEXUS {#MyAppVersion}
AppPublisher=BlackDamage-Plugin
DefaultDirName={localappdata}\Programs\NEXUS
DefaultGroupName=NEXUS
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=NEXUS-Setup-v{#MyAppVersion}
VersionInfoVersion={#MyFileVersion}
VersionInfoProductName=NEXUS
VersionInfoDescription=NEXUS Installer
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE_BILINGUAL
SetupIconFile=..\assets\nexus_icon.ico
UninstallDisplayIcon={app}\NEXUS.exe
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Only the PyInstaller bundle goes into the installation directory. The
; application stores writable preferences, keys and reports in LocalAppData.
Source: "..\dist\NEXUS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; Pin each shortcut to the bundled .ico rather than a Windows/PyInstaller default.
; The file is shipped in the onedir bundle and remains at this path on upgrade.
Name: "{group}\NEXUS"; Filename: "{app}\NEXUS.exe"; IconFilename: "{app}\assets\nexus_icon.ico"
Name: "{autodesktop}\NEXUS"; Filename: "{app}\NEXUS.exe"; IconFilename: "{app}\assets\nexus_icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\NEXUS.exe"; Description: "{cm:LaunchProgram,NEXUS}"; Flags: nowait postinstall skipifsilent

; Deliberately no [UninstallDelete]: updates/uninstall must preserve user data.
