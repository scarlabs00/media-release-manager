; Instalador profissional do Media Release Manager (Inno Setup 6+).
;
; Gerado automaticamente por tools/build_installer.py ou pelo workflow
; .github/workflows/build-installer.yml. Para compilar manualmente:
;
;   iscc installer\MediaReleaseManager.iss
;
; O instalador NÃO depende de scripts em lote nem de Python no computador do
; usuário: ele contém o executável PyInstaller (one-dir) e o FFmpeg/FFprobe embutidos.

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\MediaReleaseManager"
#endif
#ifndef FfmpegDir
  #define FfmpegDir "..\build\ffmpeg\bin"
#endif
#ifndef MediainfoDir
  #define MediainfoDir "..\build\mediainfo\bin"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist\installer"
#endif

#define MyAppName "Media Release Manager"
#define MyAppShortName "MediaReleaseManager"
#define MyAppPublisher "Scarlabs"
#define MyAppURL "https://github.com/scarlabs00/media-release-manager"
#define MyAppExeName "MediaReleaseManager.exe"
; GUID estável: mantenha igual entre versões para atualizar a mesma instalação.
#define MyAppId "{{7B2F6E4A-9C1D-4E8B-A3F5-2D6C9B1E7A40}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Setup
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
LicenseFile=..\LICENSE
InfoBeforeFile=..\installer\INFO_BEFORE.txt
OutputDir={#OutputDir}
OutputBaseFilename={#MyAppShortName}-Setup-{#MyAppVersion}
SetupIconFile=..\resources\icons\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
ChangesAssociations=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#FfmpegDir}\ffmpeg.exe"; DestDir: "{app}\ffmpeg\bin"; Flags: ignoreversion
Source: "{#FfmpegDir}\ffprobe.exe"; DestDir: "{app}\ffmpeg\bin"; Flags: ignoreversion
Source: "{#MediainfoDir}\MediaInfo.exe"; DestDir: "{app}\mediainfo\bin"; Flags: ignoreversion
Source: "{#MediainfoDir}\LIBCURL.DLL"; DestDir: "{app}\mediainfo\bin"; Flags: ignoreversion skipifsourcedoesntexist
Source: "{#MediainfoDir}\LICENSE"; DestDir: "{app}\mediainfo"; Flags: ignoreversion skipifsourcedoesntexist
Source: "{#MediainfoDir}\License.html"; DestDir: "{app}\mediainfo"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Comment: "{#MyAppName}"
Name: "{autoprograms}\{#MyAppName}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"; Comment: "Desinstalar {#MyAppName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"; Comment: "{#MyAppName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Apenas artefatos do próprio aplicativo. Os dados do usuário
; (%APPDATA%\MediaReleaseManager: configurações, histórico e logs) são preservados.
Type: filesandordirs; Name: "{app}\ffmpeg"
Type: filesandordirs; Name: "{app}\mediainfo"
Type: dirifempty; Name: "{app}"
