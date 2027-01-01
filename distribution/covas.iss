; covas.iss — Installateurs du COVAS (Inno Setup 6), un par version.
; Fabriqués par : CONSTRUIRE APPLICATION.bat --installateur  (voir construire_application.py)
;
; /DEdition=rtx      « Installer COVAS RTX.exe »     grand modèle vocal (le plus juste) + petit modèle
;                                                    de secours + bibliothèques NVIDIA
; /DEdition=gtx      « Installer COVAS GTX.exe »     petit modèle seulement : cartes plus anciennes
;                                                    (GTX 10xx, 16xx, 9xx) ou sans carte NVIDIA
; /DEdition=amd      « Installer COVAS AMD.exe »     carte AMD (RX 6000/7000...) : whisper.cpp en Vulkan (grand
;                                                    modèle compressé sur la carte) + petit modèle de
;                                                    secours ; jamais de bibliothèques NVIDIA
; /DEdition=alertes  « Installer COVAS Alertes.exe » sans reconnaissance vocale (alertes, interface,
;                                                    boutons, phrases tapées)
; /DEdition=maj      « COVAS-mise-a-jour.exe »       mise à jour légère d'un COVAS déjà installé : le
;                                                    programme et les données, sans modèles vocaux ni
;                                                    bibliothèques NVIDIA (gardés tels quels) ; la version
;                                                    installée (RTX, GTX, AMD, Alertes) ne change pas. Lancée
;                                                    par l'application (Backend/module/mise_a_jour.py).
; Options utilisées par l'application pour se mettre à jour : /ATTENDRE (attend que le COVAS soit
; fermé avant de remplacer ses fichiers) et /RELANCER (le rouvre à la fin).
; Les bibliothèques NVIDIA ne sont copiées que si une carte NVIDIA utilisable est détectée (pas une
; GTX 600/700/900, trop ancienne pour le modèle vocal ; /PROCESSEUR : jamais).
; Toutes les versions s'installent au même endroit (même AppId) : en installer une autre remplace la
; précédente, réglages gardés. La version installée est écrite dans Backend\data\edition.json.
; Installé dans le profil de l'utilisateur (pas besoin d'être administrateur) : le COVAS écrit
; dans son propre dossier (réglages, journaux), ce que « Program Files » interdirait.

#ifndef Source
  #define Source "..\Application\COVAS"
#endif
#ifndef Version
  #define Version "1.0"
#endif
#ifndef Edition
  #define Edition "rtx"
#endif
#ifndef NomEdition
  #define NomEdition "RTX"
#endif

[Setup]
AppId={{8E4B1C52-6F0A-4C2B-9D47-C0A5B0E1D7A3}
AppName=COVAS
#if Edition == "maj"
AppVerName=COVAS {#Version}
#else
AppVerName=COVAS {#NomEdition} {#Version}
#endif
AppVersion={#Version}
AppPublisher=COVAS
DefaultDirName={localappdata}\Programs\COVAS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\Application
#if Edition == "maj"
OutputBaseFilename=COVAS-mise-a-jour
; Toujours dans le dossier du COVAS déjà installé
DisableDirPage=yes
#else
OutputBaseFilename=Installer COVAS {#NomEdition}
#endif
Compression=lzma2/normal
SolidCompression=yes
LZMANumBlockThreads=8
WizardStyle=modern
UninstallDisplayName=COVAS — Assistance de bord
UninstallDisplayIcon={app}\COVAS.exe
CloseApplications=yes
#if Edition == "rtx" || Edition == "amd"
; GitHub refuse les fichiers de plus de 2 Go : les installateurs RTX (3 Go) et AMD (2,3 Go) sont coupés en un .exe et
; des morceaux .bin, à télécharger dans le même dossier (le .exe les retrouve tout seul)
DiskSpanning=yes
DiskSliceSize=1900000000
#endif

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

#if Edition != "maj"
[Tasks]
Name: "bureau"; Description: "Créer un raccourci sur le Bureau"
#endif

[Files]
; Commun à toutes les versions (sans modèles vocaux ni bibliothèques NVIDIA)
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; \
  Excludes: "\Backend\nvidia,\Backend\module\modele_vocal_turbo,\Backend\module\modele_vocal_fr,\Backend\module\modele_vocal_vulkan,\Backend\data\studio\reglages.json,\Backend\data\edition.json,\Backend\data\voix_reglage.json,\Backend\data\diagnostic.txt,\Backend\data\temps_reaction.json"
; Réglages de la voix du studio : jamais écrasés par une mise à jour (l'ami a pu étalonner sa voix)
Source: "{#Source}\Backend\data\studio\reglages.json"; DestDir: "{app}\Backend\data\studio"; Flags: onlyifdoesntexist
#if Edition != "alertes" && Edition != "maj"
; Reconnaissance vocale : petit modèle (secours de la version RTX, modèle de la version GTX)
Source: "{#Source}\Backend\module\modele_vocal_fr\*"; DestDir: "{app}\Backend\module\modele_vocal_fr"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Source}\Backend\nvidia\*"; DestDir: "{app}\Backend\nvidia"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: AvecNvidia
#endif
#if Edition == "amd"
; Whisper sur carte AMD : whisper-server (Vulkan) et modèles GGML
Source: "{#Source}\Backend\module\modele_vocal_vulkan\*"; DestDir: "{app}\Backend\module\modele_vocal_vulkan"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#if Edition == "rtx"
Source: "{#Source}\Backend\module\modele_vocal_turbo\*"; DestDir: "{app}\Backend\module\modele_vocal_turbo"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

#if Edition != "maj"
[InstallDelete]
; Version ou carte changée depuis la dernière installation : on retire ce qui ne sert plus
Type: filesandordirs; Name: "{app}\Backend\nvidia"; Check: not AvecNvidia
#if Edition != "rtx"
Type: filesandordirs; Name: "{app}\Backend\module\modele_vocal_turbo"
#endif
#if Edition != "amd"
Type: filesandordirs; Name: "{app}\Backend\module\modele_vocal_vulkan"
#endif
#if Edition == "alertes"
Type: filesandordirs; Name: "{app}\Backend\module\modele_vocal_fr"
#endif
; Réglage du modèle vocal mesuré au premier lancement : à refaire avec les nouveaux fichiers
Type: files; Name: "{app}\Backend\data\voix_reglage.json"
#endif

[Icons]
Name: "{autoprograms}\COVAS"; Filename: "{app}\COVAS.exe"
Name: "{autoprograms}\Lisez-moi du COVAS"; Filename: "{app}\LISEZ-MOI.txt"
#if Edition != "maj"
Name: "{autodesktop}\COVAS"; Filename: "{app}\COVAS.exe"; Tasks: bureau
#endif

[Run]
Filename: "{app}\LISEZ-MOI.txt"; Description: "Lire le mode d'emploi"; Flags: postinstall shellexec skipifsilent unchecked
Filename: "{app}\COVAS.exe"; Description: "Lancer le COVAS"; Flags: postinstall nowait skipifsilent
; Mise à jour lancée par l'application : elle s'est fermée pour l'installation, on la rouvre
Filename: "{app}\COVAS.exe"; Flags: nowait; Check: Parametre('/RELANCER')

[UninstallDelete]
; Tout ce que le COVAS a créé en tournant (réglages, journaux, suivi de jeu, profil de la fenêtre)
Type: filesandordirs; Name: "{app}"

[Code]
var
  Nvidia: Boolean;
  Rtx: Boolean;
  Amd: Boolean;
  NomCarte: String;

{ Cartes graphiques du PC (Windows les connaît toutes, même sur un portable à deux cartes) }
procedure DetecterCarte;
var
  Locator, Service, Cartes, Carte: Variant;
  I: Integer;
  Nom: String;
begin
  Nvidia := False;
  Rtx := False;
  Amd := False;
  NomCarte := '';
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Service := Locator.ConnectServer('.', 'root\CIMV2');
    Cartes := Service.ExecQuery('SELECT Name FROM Win32_VideoController');
    for I := 0 to Cartes.Count - 1 do
    begin
      Carte := Cartes.ItemIndex(I);
      Nom := Carte.Name;
      if NomCarte <> '' then
        NomCarte := NomCarte + ', ';
      NomCarte := NomCarte + Nom;
      { GTX 600, 700 et 900 : trop anciennes pour le modèle vocal (il tourne alors sur le
        processeur) : leurs 2 Go de bibliothèques NVIDIA ne serviraient à rien }
      if (Pos('NVIDIA', Uppercase(Nom)) > 0) and (Pos('GTX 6', Uppercase(Nom)) = 0)
        and (Pos('GTX 7', Uppercase(Nom)) = 0) and (Pos('GTX 9', Uppercase(Nom)) = 0) then
        Nvidia := True;
      if (Pos('NVIDIA', Uppercase(Nom)) > 0) and (Pos('RTX', Uppercase(Nom)) > 0) then
        Rtx := True;
      if (Pos('AMD', Uppercase(Nom)) > 0) or (Pos('RADEON', Uppercase(Nom)) > 0) then
        Amd := True;
    end;
  except
    Nvidia := False;
  end;
end;

function AvecNvidia: Boolean;
begin
  Result := Nvidia and ('{#Edition}' <> 'alertes') and ('{#Edition}' <> 'amd');
end;

{ Option de la ligne de commande : /PROCESSEUR (sans bibliothèques NVIDIA même avec une carte
  NVIDIA), /ATTENDRE et /RELANCER (mise à jour lancée par l'application) }
function Parametre(Nom: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Nom) = 0 then
      Result := True;
end;

{ /ATTENDRE : l'application vient de lancer sa mise à jour et se ferme ; on attend qu'elle ait
  rendu le nom qu'elle réserve (Backend/app.py, VERROU_APPLICATION), 30 secondes au plus }
procedure AttendreFermeture;
var
  Attente: Integer;
begin
  Attente := 0;
  while CheckForMutexes('COVAS_Assistance_de_bord') and (Attente < 60) do
  begin
    Sleep(500);
    Attente := Attente + 1;
  end;
end;

function InitializeSetup: Boolean;
begin
  Result := True;
#if Edition == "maj"
  if not RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E4B1C52-6F0A-4C2B-9D47-C0A5B0E1D7A3}_is1') then
  begin
    MsgBox('Ce fichier met à jour un COVAS déjà installé, et le COVAS n''est pas installé sur ce PC.'
      + #13#10#13#10 + 'Pour une première installation, télécharge l''installateur de ta version '
      + '(RTX, GTX, AMD ou Alertes) sur la page du projet.', mbError, MB_OK);
    Result := False;
    exit;
  end;
#endif
  if Parametre('/ATTENDRE') then
    AttendreFermeture;
  DetecterCarte;
  if Parametre('/PROCESSEUR') then
    Nvidia := False;
end;

function Conseil: String;
begin
  Result := '';
  if ('{#Edition}' = 'rtx') and not Rtx then
    Result := 'Conseil : pas de carte NVIDIA RTX détectée. La version GTX est plus légère et '
      + 'suffit ; le COVAS RTX choisira de toute façon tout seul un réglage assez rapide.';
  if ('{#Edition}' = 'gtx') and Rtx then
    Result := 'Conseil : ta carte RTX peut faire tourner la version RTX, qui comprend mieux.';
  if ('{#Edition}' = 'amd') and not Amd then
    Result := 'Conseil : pas de carte AMD détectée. La version AMD ne sert que sur une carte Radeon ; '
      + 'avec une carte NVIDIA, prends la version RTX ou GTX. Le COVAS retombera sur le processeur.';
  if ('{#Edition}' <> 'amd') and Amd and not Nvidia and ('{#Edition}' <> 'alertes') then
    Result := 'Conseil : ta carte AMD ira plus vite avec la version AMD (reconnaissance vocale sur la carte).';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and ('{#Edition}' <> 'maj') then
    SaveStringToFile(ExpandConstant('{app}\Backend\data\edition.json'),
      '{"edition": "{#Edition}"}' + #13#10, False);
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  Version: String;
begin
  if '{#Edition}' = 'maj' then
  begin
    Result := 'Mise à jour du COVAS installé : programme et données.' + NewLine
      + 'Modèles vocaux, version (RTX, GTX, AMD ou Alertes) et réglages gardés.' + NewLine + NewLine + MemoDirInfo;
    exit;
  end;
  if '{#Edition}' = 'rtx' then
    Version := 'COVAS RTX : reconnaissance vocale complète (grand modèle)'
  else if '{#Edition}' = 'gtx' then
    Version := 'COVAS GTX : reconnaissance vocale légère (petit modèle)'
  else if '{#Edition}' = 'amd' then
    Version := 'COVAS AMD : reconnaissance vocale sur carte AMD (Vulkan)'
  else
    Version := 'COVAS Alertes : sans reconnaissance vocale (alertes, interface, boutons)';
  if ('{#Edition}' = 'amd') and not Amd then
    Version := Version + NewLine + Space + 'Pas de carte AMD détectée : la reconnaissance vocale utilisera le processeur'
  else if ('{#Edition}' <> 'alertes') and ('{#Edition}' <> 'amd') and not Nvidia then
    Version := Version + NewLine + Space + 'Pas de carte NVIDIA récente : la reconnaissance vocale utilisera le processeur';
  if NomCarte = '' then
    NomCarte := 'inconnue';
  Result := 'Carte graphique : ' + NomCarte + NewLine + 'Version installée : ' + Version;
  if Conseil <> '' then
    Result := Result + NewLine + NewLine + Conseil;
  Result := Result + NewLine + NewLine + MemoDirInfo;
  if MemoTasksInfo <> '' then
    Result := Result + NewLine + NewLine + MemoTasksInfo;
end;
