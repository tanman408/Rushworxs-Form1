; Windows installer for the Rushworxs Form 1 Helper (Inno Setup 6). Built by .github/workflows/release.yml for each
; release:  iscc /DAppVersion=1.8.0 /DSrc=<folder with the release files> installer\setup.iss
; No admin rights: installs for this Windows user only, in %LOCALAPPDATA%\Programs (never synced by OneDrive), so
; the helper's own updater can replace its files later. Unsigned for now: Windows shows "Windows protected your PC"
; the first time (More info > Run anyway).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Src
  #define Src ".."
#endif

[Setup]
AppId={{6B0F3C1E-5D7A-4E3B-9C2A-7A1F0D4E8B21}
AppName=Rushworxs Form 1 Helper
AppVersion={#AppVersion}
AppVerName=Rushworxs Form 1 Helper {#AppVersion}
AppPublisher=Rushworxs
AppPublisherURL=https://rushworxs.com
AppSupportURL=https://github.com/tanman408/rushworxs-form1
DefaultDirName={localappdata}\Programs\Rushworxs Form 1 Helper
DefaultGroupName=Rushworxs Form 1 Helper
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=Rushworxs-Form1-Setup
SetupIconFile={#Src}\brand\icon.ico
UninstallDisplayIcon={app}\brand\icon.ico
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
LicenseFile={#Src}\LICENSE
CloseApplications=no
; Inno Setup turns on Windows' RedirectionGuard by default and (before Inno Setup 7) its [Run] programs inherited it.
; install.cmd's uv makes a folder junction for its private Python, and RedirectionGuard refuses to follow a junction
; made by a normal (non-admin) user: "untrusted mount point (os error 448)" (Tanner's PC, Dec 1 2026). Off here so the
; install runs like it does from a double-click.
RedirectionGuard=no

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on the desktop"; GroupDescription: "Shortcuts:"

[Files]
; The program files. Your records (data, forms, out) are made later by the helper and never come from here, so
; installing a newer version over an older one keeps them.
Source: "{#Src}\*"; DestDir: "{app}"; Excludes: "\.git\*,\.github\*,\data\*,\forms\*,\out\*,\.venv\*,\.uv\*,*.pyc,__pycache__"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Rushworxs Form 1 Helper"; Filename: "{app}\Rushworxs Form 1 Helper.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\brand\icon.ico"; Comment: "File Form 1s in eForms"
Name: "{autoprograms}\Rushworxs Form 1 Helper folder (your records)"; Filename: "{app}"
Name: "{autodesktop}\Rushworxs Form 1 Helper"; Filename: "{app}\Rushworxs Form 1 Helper.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\brand\icon.ico"; Tasks: desktopicon

[Run]
; Python, the packages and the browser the helper drives (a few minutes; a black window shows the progress).
Filename: "{cmd}"; Parameters: "/c ""{app}\install.cmd"" --no-pause"; WorkingDir: "{app}"; StatusMsg: "Getting Python and the browser the helper uses. This takes a few minutes..."; Flags: waituntilterminated
Filename: "{app}\Rushworxs Form 1 Helper.cmd"; WorkingDir: "{app}"; Description: "Open the Rushworxs Form 1 Helper now"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
; The helper's own Python and packages (big, rebuilt on a reinstall). Your records (data, forms, out) are KEPT.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\.uv"
Type: filesandordirs; Name: "{app}\.update-backup"
Type: filesandordirs; Name: "{app}\.browser-profile"

[Messages]
FinishedLabel=The Rushworxs Form 1 Helper is installed.%n%nOpen it any time from the Start menu (Rushworxs Form 1 Helper). It opens in your web browser; leave the small black window open while you use it.%n%nYour records stay in this folder when you update or uninstall.
