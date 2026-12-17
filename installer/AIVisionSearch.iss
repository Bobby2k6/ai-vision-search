; Inno Setup script for AI Vision Search.
; Build:  installer\build.ps1   (downloads the embedded Python, then runs ISCC)
; Output: installer\Output\AIVisionSearch-Setup-<version>.exe

#define AppName "AI Vision Search"
#define AppVersion "1.0.1"
#define AppExe "start.ps1"

[Setup]
AppId={{6B0E3D52-6E0B-4C0C-9C61-2A9E0A5B7F31}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=AI Vision Search project
DefaultDirName={localappdata}\Programs\AI Vision Search
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=Output
OutputBaseFilename=AIVisionSearch-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE
InfoBeforeFile=install_info.txt
UninstallDisplayName={#AppName}
; Needs about 4 GB: 1.4 GB libraries, 0.7 GB models, room for indexes (2.6 GB more with the GPU option).
ExtraDiskSpaceRequired=4000000000

[Tasks]
Name: "gpu"; Description: "Use the NVIDIA graphics card (2.7-3.1x faster indexing, extra 2.6 GB download)"; Check: HasNvidiaGpu
Name: "desktopicon"; Description: "Create a desktop icon"

[Files]
; Program code (no footage, indexes, databases or sign-in files exist in the source folder)
Source: "..\backend\*"; DestDir: "{app}\app\backend"; Flags: recursesubdirs ignoreversion; Excludes: "__pycache__,*.pyc,*.bak*"
Source: "..\frontend\*"; DestDir: "{app}\app\frontend"; Flags: recursesubdirs ignoreversion
Source: "..\docs\*"; DestDir: "{app}\app\docs"; Flags: recursesubdirs ignoreversion
Source: "..\run.py"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\setup_gdrive_auth.py"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\plate_reader_check.py"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\requirements.txt"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\requirements-plates.txt"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\.env.example"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\yolov8n.pt"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}\app"; Flags: ignoreversion
; Embedded Python 3.10 and pip bootstrap
Source: "build\python\*"; DestDir: "{app}\python"; Flags: recursesubdirs ignoreversion
Source: "build\get-pip.py"; DestDir: "{app}"; Flags: ignoreversion
; Launcher and setup scripts
Source: "start.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "setup_env.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "build\gpu.flag"; DestDir: "{app}"; Tasks: gpu; Flags: ignoreversion
; The department's Google Drive credentials, if chosen on the wizard page
Source: "{code:GetCredentialsPath}"; DestDir: "{app}\app"; DestName: "credentials.json"; Flags: external skipifsourcedoesntexist; Check: HasCredentials

[InstallDelete]
; Re-run the library setup after every install or update (fast when nothing changed)
Type: files; Name: "{app}\setup.done"
Type: files; Name: "{app}\gpu.flag"

[Icons]
Name: "{group}\{#AppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\start.ps1"""; WorkingDir: "{app}"; Comment: "Start the server and open the search page"
Name: "{group}\Repair {#AppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\setup_env.ps1"""; WorkingDir: "{app}"; Comment: "Install the libraries again"
Name: "{group}\Data folder"; Filename: "{app}\app"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\start.ps1"""; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\setup_env.ps1"""; StatusMsg: "Installing libraries (about 4 minutes, needs internet)..."; Flags: waituntilterminated
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\start.ps1"""; Description: "Start {#AppName} now"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Libraries and downloaded models are removed. Indexes, databases, footage and sign-in files stay in
; {app}\app so they are not lost by accident; delete that folder by hand to remove them.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app\models"
Type: files; Name: "{app}\setup.done"
Type: files; Name: "{app}\setup.log"
Type: files; Name: "{app}\gpu.flag"

[Code]
var
  DrivePage: TInputFileWizardPage;
  FolderPage: TInputQueryWizardPage;

function HasNvidiaGpu: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\nvidia-smi.exe'));
end;

procedure InitializeWizard;
begin
  DrivePage := CreateInputFilePage(wpSelectTasks,
    'Google Drive (optional)',
    'Connect the Google Drive that holds the camera and CCTV footage.',
    'Choose the department''s credentials.json (an OAuth client of type "Desktop app" from Google Cloud Console). ' +
    'Leave empty to skip; uploads through "My Videos" work without Drive, and the file can be added later to the Data folder.');
  DrivePage.Add('credentials.json:', 'JSON files|*.json|All files|*.*', '.json');

  FolderPage := CreateInputQueryPage(DrivePage.ID,
    'Google Drive folder (optional)',
    'Which Drive folder holds the footage?',
    'Paste the folder ID: the last part of the folder''s web address, after /folders/. ' +
    'Leave empty to use the whole Drive.');
  FolderPage.Add('Folder ID:', False);
end;

function GetCredentialsPath(Param: String): String;
begin
  Result := Trim(DrivePage.Values[0]);
end;

function HasCredentials: Boolean;
begin
  Result := (Trim(DrivePage.Values[0]) <> '') and FileExists(Trim(DrivePage.Values[0]));
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = DrivePage.ID) and (Trim(DrivePage.Values[0]) <> '') and not FileExists(Trim(DrivePage.Values[0])) then
  begin
    MsgBox('That credentials.json file does not exist.', mbError, MB_OK);
    Result := False;
  end;
end;

{ Create app\.env from .env.example on the first install, with the Drive folder filled in.
  An existing .env (an update) is never changed. }
procedure WriteEnvFile;
var
  Lines: TArrayOfString;
  I: Integer;
  EnvPath, FolderId: String;
begin
  EnvPath := ExpandConstant('{app}\app\.env');
  if FileExists(EnvPath) then Exit;
  if not LoadStringsFromFile(ExpandConstant('{app}\app\.env.example'), Lines) then Exit;
  FolderId := Trim(FolderPage.Values[0]);
  for I := 0 to GetArrayLength(Lines) - 1 do
  begin
    if (FolderId <> '') and (Pos('GDRIVE_ROOT_FOLDER_ID=', Lines[I]) = 1) then
      Lines[I] := 'GDRIVE_ROOT_FOLDER_ID=' + FolderId;
  end;
  SaveStringsToUTF8File(EnvPath, Lines, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then WriteEnvFile;
end;
