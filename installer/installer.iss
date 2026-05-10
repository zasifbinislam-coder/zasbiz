; Zasbiz installer — Inno Setup script
; Build with: ISCC.exe installer.iss
; Output: dist\Zasbiz-Setup.exe

#define MyAppName "Zasbiz"
#define MyAppVersion "0.8.0"
#define MyAppPublisher "Sir"
#define MyAppURL "https://github.com/"
#define MyAppExeName "Zasbiz.bat"
#define MySrcRoot "C:\Users\prant\Desktop\zasbiz"

[Setup]
AppId={{B8E5C3A2-7F4D-4E5B-9A1C-ZASBIZ000001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Zasbiz
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=auto
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=C:\Users\prant\Desktop\zasbiz\dist
OutputBaseFilename=Zasbiz-Setup-{#MyAppVersion}
SetupIconFile={#MySrcRoot}\zasbiz\ui\zasbiz.ico
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
LicenseFile=LICENSE.txt
WizardImageFile=wizard_left.bmp
WizardSmallImageFile=wizard_small.bmp
WizardImageStretch=no
DisableWelcomePage=no
DisableReadyPage=no
DisableFinishedPage=no
ShowLanguageDialog=no
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\zasbiz\ui\zasbiz.ico

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "createstartshortcut"; Description: "Create a shortcut in the Start Menu"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "registerautonomy"; Description: "Auto-start the autonomy daemon at login (recommended)"; GroupDescription: "Background services:"

[Files]
; Core code package
Source: "{#MySrcRoot}\zasbiz\*"; DestDir: "{app}\zasbiz"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs
; Top-level project files
Source: "{#MySrcRoot}\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MySrcRoot}\Zasbiz.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MySrcRoot}\.env.example"; DestDir: "{app}"; Flags: ignoreversion
; CLAUDE.md persona — gets copied to ~/.claude/ by post_install.ps1
Source: "{#MySrcRoot}\zasbizpi\CLAUDE.md"; DestDir: "{app}"; Flags: ignoreversion
; Post-install script
Source: "post_install.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "powershell.exe"; \
    Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\post_install.ps1"" -InstallDir ""{app}"""; \
    StatusMsg: "Setting up Python environment and installing 30+ Python packages... this takes 3-5 minutes."; \
    Flags: runhidden; \
    Check: NeedsRunPostInstall

Filename: "{app}\.venv\Scripts\pythonw.exe"; \
    Parameters: "-m zasbiz.ui"; \
    Description: "Launch Zasbiz now"; \
    Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "powershell.exe"; \
    Parameters: "-NoProfile -Command ""try {{ Unregister-ScheduledTask -TaskName 'ZasbizAutonomy' -Confirm:$false -ErrorAction SilentlyContinue }} catch {{}}; try {{ Stop-ScheduledTask -TaskName 'ZasbizAutonomy' -ErrorAction SilentlyContinue }} catch {{}}; Remove-Item ""$env:USERPROFILE\Desktop\Zasbiz.lnk"" -Force -ErrorAction SilentlyContinue; Remove-Item ""$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Zasbiz.lnk"" -Force -ErrorAction SilentlyContinue"""; \
    Flags: runhidden

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\.chroma"
Type: filesandordirs; Name: "{app}\.vosk_models"
Type: files; Name: "{app}\.zasbiz_memory.db"
Type: files; Name: "{app}\.zasbiz_memory.db-shm"
Type: files; Name: "{app}\.zasbiz_memory.db-wal"
Type: files; Name: "{app}\.scheduler_owner.pid"

[Code]
function NeedsRunPostInstall(): Boolean;
begin
  Result := True;
end;

procedure InitializeWizard();
begin
  WizardForm.WelcomeLabel1.Caption := 'Welcome to Zasbiz';
  WizardForm.WelcomeLabel2.Caption :=
    'Zasbiz is your personal AI assistant — built in the spirit of J.A.R.V.I.S.' + #13#10 + #13#10 +
    'This installer will set up:' + #13#10 +
    '  • A Python venv with 35 Zasbiz tools' + #13#10 +
    '  • Memory (SQLite + semantic recall)' + #13#10 +
    '  • Voice (push-to-talk, Bengali / English)' + #13#10 +
    '  • Vision, scheduler, watchers, sub-agents' + #13#10 +
    '  • Desktop UI + always-on autonomy daemon' + #13#10 + #13#10 +
    'Prerequisites: Python 3.10+ and Claude Code CLI.' + #13#10 + #13#10 +
    'Click Next to continue.';
  WizardForm.FinishedLabel.Caption :=
    'Zasbiz is installed and ready, Sir.' + #13#10 + #13#10 +
    'If Claude Code isn''t logged in yet, run "claude" from any terminal once and sign in with your Max-plan account.' + #13#10 + #13#10 +
    'Launch Zasbiz from your desktop or Start Menu.';
end;
