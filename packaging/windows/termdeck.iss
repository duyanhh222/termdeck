; Inno Setup script: builds dist\TermDeck-Setup-<version>.exe from dist\TermDeck\
;   iscc packaging\windows\termdeck.iss
; Installs for the current user (no admin needed); "install for all users" is
; offered and then asks for admin rights.
#define AppVersion "1.0.0"

[Setup]
AppId={{6C1E2B6E-7C0D-4E0B-9B1D-3A5B7E2F4D10}
AppName=TermDeck
AppVersion={#AppVersion}
AppPublisher=Kiaisoft
DefaultDirName={autopf}\TermDeck
DefaultGroupName=TermDeck
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=TermDeck-Setup-{#AppVersion}
SetupIconFile=termdeck.ico
UninstallDisplayIcon={app}\TermDeck.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\TermDeck\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\TermDeck"; Filename: "{app}\TermDeck.exe"
Name: "{autodesktop}\TermDeck"; Filename: "{app}\TermDeck.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TermDeck.exe"; Description: "{cm:LaunchProgram,TermDeck}"; Flags: nowait postinstall skipifsilent
