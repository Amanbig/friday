; Inno Setup script: builds Friday-Setup-<version>.exe from the PyInstaller bundle in dist\Friday.
;   iscc /DAppVersion=1.2.3 packaging\windows\friday.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; Keep this GUID fixed: Windows uses it to recognise upgrades of the same app.
AppId={{B6F4A1D2-5C2E-4E7B-9A3D-6F1C0A9E7D11}
AppName=Friday
AppVersion={#AppVersion}
AppPublisher=Friday
AppPublisherURL=https://github.com/Amanbig/friday
AppCopyright=Friday contributors. Licensed under the GNU GPL v3 or later.
; Shown as a page in the installer.
LicenseFile=..\..\LICENSE
DefaultDirName={autopf}\Friday
DefaultGroupName=Friday
DisableProgramGroupPage=yes
OutputDir=..\..\out
OutputBaseFilename=Friday-Setup-{#AppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\Friday.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Installs for the current user only, so no administrator prompt is needed.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Start Friday when I &log in"; Flags: unchecked

[Files]
Source: "..\..\dist\Friday\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Friday"; Filename: "{app}\Friday.exe"
Name: "{autodesktop}\Friday"; Filename: "{app}\Friday.exe"; Tasks: desktopicon

[Registry]
; Same key and value name the in-app "Start Friday when I log in" setting uses, so the two stay in sync.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Friday"; ValueData: """{app}\Friday.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\Friday.exe"; Description: "Start Friday now"; Flags: nowait postinstall skipifsilent
