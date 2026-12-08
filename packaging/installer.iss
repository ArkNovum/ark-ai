; Instalador de ARK AI para Windows (Inno Setup 6). Se compila con:
;   iscc /DAppVersion=1.3.0 packaging\installer.iss
; Lo hace el workflow de GitHub; el resultado queda en installer_out\
#ifndef AppVersion
  #define AppVersion "1.3.0"
#endif

[Setup]
AppId={{7D3C8B1E-4F2A-4E9B-9A57-3C1D2E6F8A01}
AppName=ARK AI
AppVersion={#AppVersion}
AppPublisher=ARK NOVUM
DefaultDirName={autopf}\ARK AI
DisableProgramGroupPage=yes
; Se instala solo para tu usuario: no pide permisos de administrador.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\installer_out
OutputBaseFilename=ARK-AI-Setup-{#AppVersion}
SetupIconFile=ark-ai.ico
UninstallDisplayIcon={app}\ark-ai-gui.exe
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=force

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; Flags: unchecked

[Files]
Source: "..\dist\ark-ai\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\voices\*"; DestDir: "{app}\voices"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\ARK AI"; Filename: "{app}\ark-ai-gui.exe"; Parameters: "orb"
Name: "{autoprograms}\ARK AI (chat)"; Filename: "{app}\ark-ai-gui.exe"; Parameters: "chat"
Name: "{autoprograms}\Completar instalación de ARK AI"; Filename: "{app}\ark-ai.exe"; Parameters: "setup --pause-on-error"
Name: "{autodesktop}\ARK AI"; Filename: "{app}\ark-ai-gui.exe"; Parameters: "orb"; Tasks: desktopicon

[Run]
; Descarga Ollama, el modelo de IA (qwen3.5:4b, ~3,4 GB) y el modelo del micrófono. Necesita internet.
Filename: "{app}\ark-ai.exe"; Parameters: "setup --pause-on-error"; StatusMsg: "Descargando la IA (unos 3,4 GB, puede tardar)..."; Flags: waituntilterminated
Filename: "{app}\ark-ai-gui.exe"; Parameters: "orb"; Description: "Abrir ARK AI"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\ark-ai.exe"; Parameters: "autostart off"; Flags: runhidden; RunOnceId: "ArkAutostartOff"
Filename: "{app}\ark-ai.exe"; Parameters: "stop"; Flags: runhidden; RunOnceId: "ArkStop"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if MsgBox('¿Borrar también tus conversaciones, ajustes y el modelo de IA descargado (unos 4 GB)?',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(ExpandConstant('{localappdata}\ark-ai'), True, True, True);
      DelTree(ExpandConstant('{userappdata}\ark-ai'), True, True, True);
    end;
  end;
end;
