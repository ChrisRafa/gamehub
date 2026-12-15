; GameHub - setup wizard (Inno Setup 6)
; Built by packaging\build.py, which first bundles the app with PyInstaller into build\dist\GameHub.

#define AppName "GameHub"
#define AppVersion "1.1.1"
#define AppExe "GameHub.exe"

[Setup]
; AppId stays "GameLauncher" (the name before 1.0) so new versions install over old ones
AppId=GameLauncher
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
VersionInfoVersion={#AppVersion}
AppPublisher={#AppName}
AppComments=All your PC games in one place
; per-user install: no admin rights needed, nothing is installed for other Windows accounts
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=GameHub-Setup-v{#AppVersion}
SetupIconFile=..\build\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
; compress in a separate 64-bit process (the bundle is too big for the 32-bit compiler's memory)
LZMAUseSeparateProcess=yes
WizardStyle=modern
WizardSizePercent=110
CloseApplications=yes
RestartApplications=no
InfoBeforeFile=installer-info.txt

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "startup"; Description: "Open GameHub when Windows starts (you can change this later in Settings)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\build\dist\GameHub\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "AI-DISCLAIMER.txt"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
; files left by the old script-based version (install.py) in the same folder
Type: files; Name: "{app}\*.py"
Type: files; Name: "{app}\icon.png"
Type: files; Name: "{app}\icon_classic.png"
Type: filesandordirs; Name: "{app}\ui"
Type: filesandordirs; Name: "{app}\__pycache__"
; from before the rename to GameHub
Type: files; Name: "{app}\GameLauncher.exe"
Type: files; Name: "{userprograms}\Game Launcher.lnk"
Type: files; Name: "{userdesktop}\Game Launcher.lnk"

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "All your PC games in one place"; AppUserModelID: "GameLauncher.App"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "All your PC games in one place"; AppUserModelID: "GameLauncher.App"; Tasks: desktopicon

[Registry]
; same value the app writes for Settings > "Open when Windows starts"
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "GameHub"; ValueData: """{app}\{#AppExe}"" --startup"; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open GameHub now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; icons the app writes next to itself when you pick a different app icon
Type: filesandordirs; Name: "{app}"

[Code]
procedure CloseRunningApp();
var
  Code: Integer;
begin
  { GameHub may be sitting in the tray: close it so its files can be replaced (also the pre-rename exe) }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM {#AppExe} /IM GameLauncher.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseRunningApp();
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  OldDir: String;
begin
  if CurStep = ssPostInstall then
  begin
    { an older script-based copy registered itself as "GameLauncher": drop that entry if it was in this folder }
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\GameLauncher',
                           'InstallLocation', OldDir) then
      if CompareText(RemoveBackslashUnlessRoot(OldDir), RemoveBackslashUnlessRoot(ExpandConstant('{app}'))) = 0 then
        RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\GameLauncher');
  end;
end;

function InitializeUninstall(): Boolean;
begin
  CloseRunningApp();
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then  { also if it was turned on in the app's Settings }
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'GameHub');
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('Also delete your GameHub library and settings?' + #13#10#13#10 +
              'This removes your favorites, play time, custom covers and settings. ' +
              'Your games themselves are never touched.' + #13#10#13#10 +
              'Choose No to keep them in case you install GameHub again.',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(ExpandConstant('{userappdata}\GameLauncher'), True, True, True);
      DelTree(ExpandConstant('{localappdata}\GameLauncher'), True, True, True);
    end;
end;
