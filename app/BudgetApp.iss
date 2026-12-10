; Inno Setup 6 script for Budget Documentation System (app 2.0)
; Packages the Electron desktop UI + PyInstaller standalone Python backend
; into installer_output\BudgetDocSystem_Setup.exe.
; All user-editable files are stored in %LOCALAPPDATA%\BudgetDocSystem\.

#define MyAppName "Budget Documentation System"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "Budget Operations"
#define MyAppExeName "Budget Documentation System.exe"

[Setup]
AppId={{8D4F6C2B-3E71-4F9A-B25D-9C4E1A6B3F20}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Budget Documentation System
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=installer_output
OutputBaseFilename=BudgetDocSystem_Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Complete unpacked Electron desktop app (includes resources\backend\desktop_api.exe and resources\budget-data\*)
Source: "frontend\dist\win-unpacked\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Open User Data Folder"; Filename: "{localappdata}\BudgetDocSystem"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
