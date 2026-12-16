#ifndef AppVersion
  #error Supply AppVersion on the compiler command line
#endif
#ifndef PayloadDir
  #error Supply PayloadDir on the compiler command line
#endif
#ifndef TargetArchitecture
  #error Supply TargetArchitecture on the compiler command line
#endif

[Setup]
AppId=StudyMate.Desktop
AppName=StudyMate
AppVersion={#AppVersion}
AppPublisher=StudyMate
DefaultDirName={localappdata}\Programs\StudyMate
DefaultGroupName=StudyMate
PrivilegesRequired=lowest
ArchitecturesAllowed={#TargetArchitecture}
ArchitecturesInstallIn64BitMode={#TargetArchitecture}
WizardStyle=modern
DisableWelcomePage=no
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\StudyMate.exe
CloseApplications=yes
RestartApplications=no
Compression=lzma2/fast
LZMADictionarySize=8192
CompressionThreads=1
LZMANumBlockThreads=1
SolidCompression=yes
OutputBaseFilename=StudyMate-Setup

[Languages]
Name: "zhcn"; MessagesFile: "installer-languages\ChineseSimplified.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\StudyMate"; Filename: "{app}\StudyMate.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\StudyMate"; Filename: "{app}\StudyMate.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\StudyMate.exe"; Description: "{cm:LaunchProgram,StudyMate}"; Flags: nowait postinstall skipifsilent
