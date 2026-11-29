; covas.iss — Installateurs du COVAS (Inno Setup 6), un par version.
; Fabriqués par : CONSTRUIRE APPLICATION.bat --installateur  (voir construire_application.py)
;
; /DEdition=rtx      « Installer COVAS RTX.exe »     grand modèle vocal (le plus juste) + petit modèle
;                                                    de secours + bibliothèques NVIDIA
; /DEdition=gtx      « Installer COVAS GTX.exe »     petit modèle seulement : cartes plus anciennes
;                                                    (GTX 10xx, 16xx, 9xx) ou sans carte NVIDIA
; /DEdition=alertes  « Installer COVAS Alertes.exe » sans reconnaissance vocale (alertes, interface,
;                                                    boutons, phrases tapées)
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
AppVerName=COVAS {#NomEdition} {#Version}
AppVersion={#Version}
AppPublisher=COVAS
DefaultDirName={localappdata}\Programs\COVAS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\Application
OutputBaseFilename=Installer COVAS {#NomEdition}
Compression=lzma2/normal
SolidCompression=yes
LZMANumBlockThreads=8
WizardStyle=modern
UninstallDisplayName=COVAS — Assistance de bord
UninstallDisplayIcon={app}\COVAS.exe
CloseApplications=yes
#if Edition == "rtx"
; GitHub refuse les fichiers de plus de 2 Go : l'installateur RTX (3 Go) est coupé en un .exe et
; des morceaux .bin, à télécharger dans le même dossier (le .exe les retrouve tout seul)
DiskSpanning=yes
DiskSliceSize=1900000000
#endif

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "Créer un raccourci sur le Bureau"

[Files]
; Commun à toutes les versions (sans modèles vocaux ni bibliothèques NVIDIA)
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; \
  Excludes: "\Backend\nvidia,\Backend\module\modele_vocal_turbo,\Backend\module\modele_vocal_fr,\Backend\data\studio\reglages.json,\Backend\data\edition.json,\Backend\data\voix_reglage.json,\Backend\data\diagnostic.txt"
; Réglages de la voix du studio : jamais écrasés par une mise à jour (l'ami a pu étalonner sa voix)
Source: "{#Source}\Backend\data\studio\reglages.json"; DestDir: "{app}\Backend\data\studio"; Flags: onlyifdoesntexist
#if Edition != "alertes"
; Reconnaissance vocale : petit modèle (secours de la version RTX, modèle de la version GTX)
Source: "{#Source}\Backend\module\modele_vocal_fr\*"; DestDir: "{app}\Backend\module\modele_vocal_fr"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Source}\Backend\nvidia\*"; DestDir: "{app}\Backend\nvidia"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: AvecNvidia
#endif
#if Edition == "rtx"
Source: "{#Source}\Backend\module\modele_vocal_turbo\*"; DestDir: "{app}\Backend\module\modele_vocal_turbo"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[InstallDelete]
; Version ou carte changée depuis la dernière installation : on retire ce qui ne sert plus
Type: filesandordirs; Name: "{app}\Backend\nvidia"; Check: not AvecNvidia
#if Edition != "rtx"
Type: filesandordirs; Name: "{app}\Backend\module\modele_vocal_turbo"
#endif
#if Edition == "alertes"
Type: filesandordirs; Name: "{app}\Backend\module\modele_vocal_fr"
#endif
; Réglage du modèle vocal mesuré au premier lancement : à refaire avec les nouveaux fichiers
Type: files; Name: "{app}\Backend\data\voix_reglage.json"

[Icons]
Name: "{autoprograms}\COVAS"; Filename: "{app}\COVAS.exe"
Name: "{autoprograms}\Lisez-moi du COVAS"; Filename: "{app}\LISEZ-MOI.txt"
Name: "{autodesktop}\COVAS"; Filename: "{app}\COVAS.exe"; Tasks: bureau

[Run]
Filename: "{app}\LISEZ-MOI.txt"; Description: "Lire le mode d'emploi"; Flags: postinstall shellexec skipifsilent unchecked
Filename: "{app}\COVAS.exe"; Description: "Lancer le COVAS"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Tout ce que le COVAS a créé en tournant (réglages, journaux, suivi de jeu, profil de la fenêtre)
Type: filesandordirs; Name: "{app}"

[Code]
var
  Nvidia: Boolean;
  Rtx: Boolean;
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
    end;
  except
    Nvidia := False;
  end;
end;

function AvecNvidia: Boolean;
begin
  Result := Nvidia and ('{#Edition}' <> 'alertes');
end;

{ « Installer COVAS ... .exe /PROCESSEUR » : sans bibliothèques NVIDIA même avec une carte NVIDIA }
function ForcerProcesseur: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/PROCESSEUR') = 0 then
      Result := True;
end;

function InitializeSetup: Boolean;
begin
  DetecterCarte;
  if ForcerProcesseur then
    Nvidia := False;
  Result := True;
end;

function Conseil: String;
begin
  Result := '';
  if ('{#Edition}' = 'rtx') and not Rtx then
    Result := 'Conseil : pas de carte NVIDIA RTX détectée. La version GTX est plus légère et '
      + 'suffit ; le COVAS RTX choisira de toute façon tout seul un réglage assez rapide.';
  if ('{#Edition}' = 'gtx') and Rtx then
    Result := 'Conseil : ta carte RTX peut faire tourner la version RTX, qui comprend mieux.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    SaveStringToFile(ExpandConstant('{app}\Backend\data\edition.json'),
      '{"edition": "{#Edition}"}' + #13#10, False);
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  Version: String;
begin
  if '{#Edition}' = 'rtx' then
    Version := 'COVAS RTX : reconnaissance vocale complète (grand modèle)'
  else if '{#Edition}' = 'gtx' then
    Version := 'COVAS GTX : reconnaissance vocale légère (petit modèle)'
  else
    Version := 'COVAS Alertes : sans reconnaissance vocale (alertes, interface, boutons)';
  if ('{#Edition}' <> 'alertes') and not Nvidia then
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
