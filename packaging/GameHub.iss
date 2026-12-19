; GameHub - setup wizard (Inno Setup 6)
; Built by packaging\build.py, which first bundles the app with PyInstaller into build\dist\GameHub.

#define AppName "GameHub"
#define AppVersion "1.2.0"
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
; start a fresh uninstall log on every install instead of appending to the old one: an appended log
; kept 1.1.2's "delete the whole {app} folder" entry. The old version's files are removed by
; [InstallDelete] anyway, and everything installed now is logged again.
UninstallLogMode=overwrite
SetupMutex=GameHubSetupMutex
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
; an update replaces the whole program: remove the old version's files first, so nothing from it is left
; behind (Python / Qt libraries that the new version doesn't use any more). Your library and settings
; live in %APPDATA%\GameLauncher and are never touched.
; Only when the folder really holds GameHub (never another program's files if GameHub was installed into a
; shared folder).
Type: filesandordirs; Name: "{app}\_internal"; Check: IsGameHubDir
Type: files; Name: "{app}\THIRD-PARTY-NOTICES.txt"; Check: IsGameHubDir
Type: files; Name: "{app}\AI-DISCLAIMER.txt"; Check: IsGameHubDir
; the exe last: IsGameHubDir looks for it, and entries are processed in order
Type: files; Name: "{app}\{#AppExe}"
; files left by the old script-based version (install.py) in the same folder.
; The *.py files last: IsScriptInstallDir looks for launcher.py, and entries are processed in order
Type: files; Name: "{app}\icon.png"; Check: IsScriptInstallDir
Type: files; Name: "{app}\icon_classic.png"; Check: IsScriptInstallDir
Type: files; Name: "{app}\icon_gamehub.png"; Check: IsScriptInstallDir
Type: files; Name: "{app}\CHANGELOG.md"; Check: IsScriptInstallDir
Type: filesandordirs; Name: "{app}\ui"; Check: IsScriptInstallDir
Type: filesandordirs; Name: "{app}\__pycache__"; Check: IsScriptInstallDir
Type: files; Name: "{app}\*.py"; Check: IsScriptInstallDir
; from before the rename to GameHub
Type: files; Name: "{app}\GameLauncher.exe"
Type: files; Name: "{userprograms}\Game Launcher.lnk"
Type: files; Name: "{userdesktop}\Game Launcher.lnk"

[Icons]
; the desktop shortcut is not re-created by a silent auto-update if the user deleted it
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "All your PC games in one place"; AppUserModelID: "GameLauncher.App"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "All your PC games in one place"; AppUserModelID: "GameLauncher.App"; Tasks: desktopicon; Check: not IsAutoUpdate

[Registry]
; same value the app writes for Settings > "Open when Windows starts"
; not on a silent auto-update: the user may have turned it off in Settings since
; no uninsdeletevalue: the uninstaller removes it in [Code], and only if it still starts this copy
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "GameHub"; ValueData: """{app}\{#AppExe}"" --startup"; Tasks: startup; Check: not IsAutoUpdate

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open GameHub now"; Flags: nowait postinstall skipifsilent
; automatic update from inside the app (silent, /UPDATE=1): open GameHub again when done
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: IsAutoUpdate

[UninstallDelete]
; icons the app writes next to itself when you pick a different app icon; then the folder, if nothing else is in it
Type: files; Name: "{app}\launcher-*.ico"
; the desktop shortcut: an automatic update doesn't log it again, so remove it by name
Type: files; Name: "{userdesktop}\{#AppName}.lnk"
Type: filesandordirs; Name: "{app}\_internal"
Type: dirifempty; Name: "{app}"

[Code]
function IsAutoUpdate(): Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

function IsGameHubDir(): Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\{#AppExe}'));
end;

function IsScriptInstallDir(): Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\launcher.py')) and FileExists(ExpandConstant('{app}\uninstall.py'));
end;

function AppIsRunning(): Boolean;
var
  Code: Integer;
begin
  { find.exe exits with 0 when GameHub.exe is in the task list }
  Result := Exec(ExpandConstant('{cmd}'), '/C tasklist /FI "IMAGENAME eq {#AppExe}" /NH | find /I "{#AppExe}" >nul',
                 '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

{ Windows' millisecond clock (not one of Inno's built-in functions) }
function GetTickCount(): Cardinal; external 'GetTickCount@kernel32.dll stdcall';

procedure CloseRunningApp();
var
  Code: Integer;
  Start: Cardinal;
begin
  { An automatic update: GameHub started this setup and is closing by itself. Give it up to 20 seconds
    to finish (it saves your library) before forcing it. Timed by the clock, not by rounds: tasklist is
    slow. Cardinal subtraction also works when the tick counter wraps around. }
  if IsAutoUpdate() then
  begin
    Start := GetTickCount();
    while AppIsRunning() and (GetTickCount() - Start < 20000) do
      Sleep(500);
  end;
  { GameHub may be sitting in the tray: close it so its files can be replaced (also the pre-rename exe).
    No /T: that would also end everything GameHub started, like this setup or a game. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#AppExe} /IM GameLauncher.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(500);  { let Windows release the files }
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
var
  RunCmd: String;
begin
  { "Open when Windows starts", also if it was turned on in the app's Settings. Only if it starts this
    copy: another GameHub copy's autostart is left alone (the backslash keeps ...\GameHub from matching
    ...\GameHub2). }
  if CurUninstallStep = usUninstall then
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'GameHub', RunCmd) then
      if Pos(Lowercase(AddBackslash(ExpandConstant('{app}'))), Lowercase(RunCmd)) > 0 then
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
