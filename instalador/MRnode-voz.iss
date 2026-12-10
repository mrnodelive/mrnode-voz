; Instalador de MRnode voz (Inno Setup 6). Compilar con CONSTRUIR_INSTALADOR.bat
#define AppName "MRnode voz"
#define AppVersion "1.0"
#define AppExe "MRnode voz.exe"

[Setup]
AppId={{7B1E5C42-3D8A-4F0B-9C55-0A1B2C3D4E5F}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=MRnode
AppPublisherURL=https://www.paypal.com/donate/?hosted_button_id=Z35UG2WYQ8KNC
DefaultDirName={autopf}\MRnode voz
DefaultGroupName=MRnode voz
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\salida
OutputBaseFilename=MRnode-voz-instalador
SetupIconFile=..\recursos\logo.ico
UninstallDisplayIcon={app}\{#AppExe}
WizardImageFile=lateral.bmp
WizardSmallImageFile=pequena.bmp
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; Flags: checkedonce
Name: "drivers"; Description: "Instalar cámara virtual y micrófono virtual (VB-CABLE, se descarga de vb-audio.com)"; Flags: checkedonce

[Files]
Source: "..\dist\MRnode voz\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\componentes\UnityCapture\*"; DestDir: "{app}\drivers\UnityCapture"; Flags: recursesubdirs ignoreversion
Source: "drivers_silencioso.bat"; DestDir: "{app}\drivers"; Flags: ignoreversion
Source: "quitar_drivers.bat"; DestDir: "{app}\drivers"; Flags: ignoreversion

[Icons]
Name: "{group}\MRnode voz"; Filename: "{app}\{#AppExe}"
Name: "{group}\Desinstalar MRnode voz"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MRnode voz"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\drivers\drivers_silencioso.bat"; Parameters: ""; StatusMsg: "Instalando cámara y micrófono virtuales..."; Flags: runhidden waituntilterminated; Tasks: drivers
Filename: "{app}\{#AppExe}"; Description: "Abrir MRnode voz"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\drivers\quitar_drivers.bat"; Flags: runhidden waituntilterminated; RunOnceId: "QuitarCamara"
