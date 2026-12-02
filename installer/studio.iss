; Студія моментів: Windows-інсталятор (Inno Setup 6). Збирається скриптом scripts/build_installer.py.
; Ставить файли студії в папку користувача (без прав адміністратора), а потім запускає installer\install.ps1,
; який докачує Python, бібліотеки, ffmpeg і модель. Оновлення далі йдуть кнопкою «Оновити» в самій студії.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #error SourceDir is required (folder with the files to install)
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif

[Setup]
AppId={{8F3C2A51-6B4D-4E7A-9C1B-5D2E7A90B314}
AppName=Студія моментів
AppVersion={#AppVersion}
AppPublisher=Studio Momentiv
DefaultDirName={localappdata}\Programs\StudioMomentiv
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=Studio-Momentiv-Setup
SetupIconFile={#SourceDir}\assets\icon.ico
UninstallDisplayIcon={app}\assets\icon.ico
UninstallDisplayName=Студія моментів
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ExtraDiskSpaceRequired=6000000000
CloseApplications=no
MinVersion=10.0
; Інакше Windows 11 забороняє дочірнім процесам Setup ходити по junction, які створює uv
; (помилка «untrusted mount point», os error 448), і Python не ставиться.
RedirectionGuard=no

[Languages]
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"

[Tasks]
Name: "desktopicon"; Description: "Створити ярлик на робочому столі"; GroupDescription: "Ярлики:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
; Ярлик у меню «Пуск» лежить просто в корені: update.ps1 шукає його саме там
Name: "{userprograms}\Студія моментів"; Filename: "{app}\Запустити.bat"; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; Flags: runminimized
Name: "{userdesktop}\Студія моментів"; Filename: "{app}\Запустити.bat"; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; Flags: runminimized; Tasks: desktopicon

[Run]
Filename: "{app}\Запустити.bat"; Description: "Запустити студію"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent shellexec runminimized; Check: SetupSucceeded

[Code]
var
  InstallOk: Boolean;
  RemoveData: Boolean;

function SetupSucceeded: Boolean;
begin
  Result := InstallOk;
end;

// Зупиняє студію (і все, що запущено з її папки), щоб файли можна було замінити чи видалити
procedure StopStudio;
var
  rc: Integer;
  cmd: String;
begin
  cmd := '-NoProfile -ExecutionPolicy Bypass -Command "Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith(''' +
    ExpandConstant('{app}') + '\'', ''OrdinalIgnoreCase'') } | Stop-Process -Force -ErrorAction SilentlyContinue"';
  Exec('powershell.exe', cmd, '', SW_HIDE, ewWaitUntilTerminated, rc);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if DirExists(ExpandConstant('{app}\.venv')) then StopStudio;
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  rc: Integer;
  args: String;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := 'Ставлю Python, бібліотеки й ffmpeg. Це 10–30 хвилин, не закривай відкрите чорне вікно...';
    args := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\installer\install.ps1') + '" -FromSetup';
    if Exec('powershell.exe', args, ExpandConstant('{app}'), SW_SHOWNORMAL, ewWaitUntilTerminated, rc) then
      InstallOk := (rc = 0) and FileExists(ExpandConstant('{app}\.venv\Scripts\python.exe'))
    else
      InstallOk := False;
    if not InstallOk then
      MsgBox('Файли студії встановлено, але Python і бібліотеки докачати не вдалося.' + #13#10 + #13#10 +
        'Перевір інтернет і запусти «Встановити» з папки студії ще раз:' + #13#10 + ExpandConstant('{app}') + #13#10 +
        'Деталі в файлі install.log у цій папці.', mbError, MB_OK);
  end;
end;

// ---------- видалення ----------

function InitializeUninstall: Boolean;
begin
  Result := True;
  RemoveData := MsgBox('Видалити також твої відео, ключ Gemini, налаштування й історію?' + #13#10 + #13#10 +
    'Так: видалити все без залишку.' + #13#10 +
    'Ні: програму видалити, а відео, ключ і налаштування залишити (вони знадобляться, якщо поставиш студію знову).',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  StopStudio;
end;

function IsUserData(const Name: String): Boolean;
var
  n: String;
begin
  n := LowerCase(Name);
  Result := (n = '.env') or (n = 'user_settings.json') or (n = 'web_output') or (n = 'web_uploads') or
    (n = '.transcript_cache') or (n = 'backups') or (n = 'gemini_quota_state.json') or
    (Pos('studio_data.db', n) = 1);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  App: String;
  FindRec: TFindRec;
begin
  if CurUninstallStep <> usPostUninstall then Exit;
  App := ExpandConstant('{app}');
  if RemoveData then
  begin
    DelTree(App, True, True, True);
    Exit;
  end;
  // Інсталятор знає лише файли, які поклав сам, а «Оновити» додає нові. Тому чистимо все, крім даних.
  if FindFirst(App + '\*', FindRec) then
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') and not IsUserData(FindRec.Name) then
      begin
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
          DelTree(App + '\' + FindRec.Name, True, True, True)
        else
          DeleteFile(App + '\' + FindRec.Name);
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;
