#ifndef AppVersion
  #error Supply AppVersion on the compiler command line
#endif
#ifndef PayloadDir
  #error Supply PayloadDir on the compiler command line
#endif
#ifndef TargetArchitecture
  #error Supply TargetArchitecture on the compiler command line
#endif

#ifndef WebView2Bootstrapper
  #error Supply WebView2Bootstrapper on the compiler command line
#endif

[Setup]
AppId=Lore.Desktop
AppName=Lore
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoTextVersion={#AppVersion}
AppPublisher=Lore
DefaultDirName={localappdata}\Programs\Lore
DefaultGroupName=Lore
PrivilegesRequired=lowest
ArchitecturesAllowed={#TargetArchitecture}
ArchitecturesInstallIn64BitMode={#TargetArchitecture}
WizardStyle=modern
DisableWelcomePage=no
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\Lore.exe
CloseApplications=yes
RestartApplications=no
Compression=lzma2/max
LZMADictionarySize=32768
SolidCompression=yes
OutputBaseFilename=Lore-Setup

[Languages]
Name: "zhcn"; MessagesFile: "installer-languages\ChineseSimplified.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#WebView2Bootstrapper}"; Flags: dontcopy
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\resources\node"; Check: HasLoreRuntime
Type: filesandordirs; Name: "{app}\resources\lore\frontend"; Check: HasLoreRuntime
Type: filesandordirs; Name: "{app}\resources\python"; Check: HasLoreRuntime
Type: files; Name: "{app}\Lore.exe"
Type: files; Name: "{app}\LICENSE-Lore.txt"
Type: files; Name: "{app}\chrome_100_percent.pak"
Type: files; Name: "{app}\chrome_200_percent.pak"
Type: files; Name: "{app}\d3dcompiler_47.dll"
Type: files; Name: "{app}\dxcompiler.dll"
Type: files; Name: "{app}\dxil.dll"
Type: files; Name: "{app}\ffmpeg.dll"
Type: files; Name: "{app}\electron_wer.dll"
Type: files; Name: "{app}\icudtl.dat"
Type: files; Name: "{app}\libEGL.dll"
Type: files; Name: "{app}\libGLESv2.dll"
Type: files; Name: "{app}\resources.pak"
Type: files; Name: "{app}\snapshot_blob.bin"
Type: files; Name: "{app}\v8_context_snapshot.bin"
Type: files; Name: "{app}\vk_swiftshader.dll"
Type: files; Name: "{app}\vk_swiftshader_icd.json"
Type: files; Name: "{app}\vulkan-1.dll"
Type: files; Name: "{app}\LICENSE"
Type: files; Name: "{app}\LICENSES.chromium.html"
Type: files; Name: "{app}\version"
Type: files; Name: "{app}\resources\default_app.asar"
Type: files; Name: "{app}\resources\lore-release.json"
Type: filesandordirs; Name: "{app}\resources\app"
Type: filesandordirs; Name: "{app}\locales"
Type: files; Name: "{userprograms}\Lore.lnk"
Type: files; Name: "{userdesktop}\Lore.lnk"

[Icons]
Name: "{userprograms}\Lore"; Filename: "{app}\Lore.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\Lore"; Filename: "{app}\Lore.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Lore.exe"; Description: "{cm:LaunchProgram,Lore}"; Flags: nowait postinstall skipifsilent

[CustomMessages]
zhcn.WebView2InstallFailed=无法安装 Microsoft Edge WebView2。请联网重试，或先安装 WebView2 Evergreen Runtime。
en.WebView2InstallFailed=Microsoft Edge WebView2 could not be installed. Retry online, or install the WebView2 Evergreen Runtime first.

[Code]
const
  WebView2Client = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasLoreRuntime: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\resources\lore-tauri.json'));
end;

function HasWebView2InRoot(RootKey: Integer): Boolean;
var
  Version: String;
  Dot: Integer;
begin
  Result := False;
  if RegQueryStringValue(RootKey, WebView2Client, 'pv', Version) then
  begin
    Dot := Pos('.', Version);
    if Dot > 0 then
      Result := StrToIntDef(Copy(Version, 1, Dot - 1), 0) >= 130;
  end;
end;

function HasWebView2: Boolean;
begin
  Result := HasWebView2InRoot(HKLM32) or HasWebView2InRoot(HKCU);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
  if HasWebView2 then
    Exit;
  ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
  if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install',
    '', SW_HIDE, ewWaitUntilTerminated, ExitCode) or not HasWebView2 then
    Result := CustomMessage('WebView2InstallFailed');
end;
