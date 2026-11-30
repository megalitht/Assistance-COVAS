"""
construire_application.py — Fabrique l'application COVAS à partager : Application/COVAS/COVAS.exe

    CONSTRUIRE APPLICATION.bat           (à la racine du projet)
    CONSTRUIRE APPLICATION.bat --installateur   (+ les installateurs et la mise à jour, à publier)
    CONSTRUIRE APPLICATION.bat --installateur --edition gtx    (un seul : rtx, gtx, amd, alertes ou maj)
    CONSTRUIRE APPLICATION.bat --zip            (+ Application/COVAS.zip)

Quatre installateurs (distribution/covas.iss, Inno Setup 6), un par version (module/edition.py) :
  « Installer COVAS RTX.exe »     grand modèle vocal (le plus juste) + petit modèle de secours ;
                                  coupé en .exe + .bin (GitHub refuse les fichiers de plus de 2 Go) ;
  « Installer COVAS GTX.exe »     petit modèle seulement : cartes plus anciennes (GTX 10xx, 16xx,
                                  9xx) ou PC sans carte NVIDIA, téléchargement bien plus léger ;
  « Installer COVAS AMD.exe »     carte AMD (RX 6000/7000...) : whisper.cpp en Vulkan (grand modèle
                                  compressé sur la carte) + petit modèle de secours ; sans NVIDIA.
                                  Demande d'avoir lancé distribution/preparer_vulkan.py avant ;
  « Installer COVAS Alertes.exe » sans reconnaissance vocale : alertes, interface et boutons.
Les bibliothèques NVIDIA ne sont installées que si une carte NVIDIA est détectée (jamais en version
AMD). Les quatre versions s'installent au même endroit : en lancer une autre remplace la précédente (réglages gardés).

Mises à jour (Backend/module/mise_a_jour.py) : chaque construction reçoit un numéro de version (date et
heure : 2026.12.05.1430), écrit dans Backend/data/version.json avec l'empreinte du « socle » (modèles
vocaux et bibliothèques NVIDIA). --installateur fabrique en plus :
  « COVAS-mise-a-jour.exe »       mise à jour légère (~0,1 Go) d'un COVAS déjà installé, sans le socle ;
  « covas-version.json »          version, socle, nouveautés (distribution/NOUVEAUTES.txt), taille et
                                  empreinte SHA-256 de chaque fichier.
Publier une version = créer une publication sur GitHub (Releases) et y joindre TOUS ces fichiers :
les COVAS installés la trouvent au lancement et proposent de se mettre à jour. Si le socle n'a pas
changé, ils ne téléchargent que COVAS-mise-a-jour.exe ; sinon l'installateur complet de leur version.

Besoin : PyInstaller dans .venv (pip install pyinstaller). Le dossier produit ne demande rien
d'installé chez la personne qui le reçoit : Python, les bibliothèques, les modèles vocaux et les
bibliothèques NVIDIA sont dedans.

Le dossier garde la forme des sources (COVAS.exe, Backend/, Frontend/) : les modules retrouvent
data/, les modèles et l'interface aux mêmes places relatives.

N'y vont PAS : les données personnelles (config.toml avec PIN et clé Inara, suivi de jeu, réglages
de l'interface, journaux, profil de la fenêtre), les prises brutes du studio vocal, les tests,
les anciens plans de vaisseaux.
"""
import hashlib
import json
from datetime import datetime
import glob
import os
import shutil
import subprocess
import sys
import zipfile

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)
BACKEND = os.path.join(RACINE, "Backend")
FRONTEND = os.path.join(RACINE, "Frontend")
SORTIE = os.path.join(RACINE, "Application")
TRAVAIL = os.path.join(RACINE, ".construction")
APPLI = os.path.join(SORTIE, "COVAS")
CONTENU = os.path.join(APPLI, "Backend")        # dossier interne de PyInstaller, nommé comme les sources

DONNEES = ["barks.json", "conversations.json", "jetons.json", "exobiologie.json", "SCRIPT_VOIX.md",
           "SCRIPT_CONVERSATIONS.md", "son", os.path.join("studio", "originaux.json")]
LISEZ_MOI = "LISEZ-MOI.txt"
NOUVEAUTES = os.path.join(ICI, "NOUVEAUTES.txt")
VERSION = os.path.join(CONTENU, "data", "version.json")     # lu par Backend/module/mise_a_jour.py
VERSION_PUBLIEE = os.path.join(SORTIE, "covas-version.json")  # à joindre à la publication GitHub
MISE_A_JOUR = "COVAS-mise-a-jour.exe"
MODELES = ["modele_vocal_turbo", "modele_vocal_fr"]
VULKAN = "modele_vocal_vulkan"                   # whisper-server (Vulkan) + modèles GGML : preparer_vulkan.py
NVIDIA = ["cublas", "cudnn", "cuda_nvrtc"]       # bibliothèques de Whisper sur carte graphique
NVIDIA_INUTILES = {"nvblas64_12.dll"}


def _site_packages():
    return next(p for p in sys.path if p.endswith("site-packages") and os.path.isdir(p))


def _modules_du_covas():
    """Tous les modules de Backend/module : ils sont importés dans des fonctions, au clic."""
    noms = ["main", "studio_vocal"]
    for dossier, _, fichiers in os.walk(os.path.join(BACKEND, "module")):
        if "__pycache__" in dossier:
            continue
        for fichier in fichiers:
            if fichier.endswith(".py"):
                chemin = os.path.relpath(os.path.join(dossier, fichier[:-3]), BACKEND)
                noms.append(chemin.replace(os.sep, ".").removesuffix(".__init__"))
    return sorted(noms)


def pyinstaller():
    arguments = [
        sys.executable, "-m", "PyInstaller", os.path.join(BACKEND, "app.py"),
        "--name", "COVAS", "--windowed", "--onedir", "--noconfirm", "--clean",
        "--contents-directory", "Backend",
        "--distpath", SORTIE, "--workpath", os.path.join(TRAVAIL, "build"),
        "--specpath", TRAVAIL, "--paths", BACKEND,
        "--collect-all", "faster_whisper", "--collect-all", "ctranslate2",
        "--collect-all", "webview",
        "--exclude-module", "tkinter", "--exclude-module", "pytest",
    ]
    for nom in _modules_du_covas():
        arguments += ["--hidden-import", nom]
    subprocess.run(arguments, check=True, cwd=RACINE)


def _copier(source, destination, ignorer=None):
    if os.path.isdir(source):
        shutil.copytree(source, destination, ignore=ignorer, dirs_exist_ok=True)
    else:
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copy2(source, destination)


def fichiers():
    caches = shutil.ignore_patterns("__pycache__", ".cache", "*.pyc")
    # Interface (les anciens plans mis de côté par l'atelier restent ici)
    _copier(FRONTEND, os.path.join(APPLI, "Frontend"), shutil.ignore_patterns("anciens", "__pycache__"))
    # Répliques, sons, conversations
    for nom in DONNEES:
        _copier(os.path.join(BACKEND, "data", nom), os.path.join(CONTENU, "data", nom), caches)
    # Studio vocal : les réglages de la voix, sans le micro ni l'étalonnage (propres à ce PC et à cette voix)
    with open(os.path.join(BACKEND, "data", "studio", "reglages.json"), encoding="utf-8") as f:
        studio = json.load(f)
    studio.update(micro=None, egalisation=None, reference_hz=None, etalonnage=None)
    with open(os.path.join(CONTENU, "data", "studio", "reglages.json"), "w", encoding="utf-8") as f:
        json.dump(studio, f, ensure_ascii=False, indent=2)
        f.write("\n")
    # Modèles de reconnaissance vocale
    for nom in MODELES:
        source = os.path.join(BACKEND, "module", nom)
        if os.path.isfile(os.path.join(source, "model.bin")):
            _copier(source, os.path.join(CONTENU, "module", nom), caches)
        else:
            print(f"Attention : modèle {nom} absent, l'application s'en passera.")
    # Reconnaissance vocale AMD : whisper-server (Vulkan) et modèles GGML
    vulkan = os.path.join(BACKEND, "module", VULKAN)
    if os.path.isfile(os.path.join(vulkan, "whisper-server.exe")):
        _copier(vulkan, os.path.join(CONTENU, "module", VULKAN), caches)
    else:
        print(f"Attention : {VULKAN} absent (distribution/preparer_vulkan.py) : pas de version AMD.")
    # Bibliothèques NVIDIA (chargées par module/son/whisper.py)
    for nom in NVIDIA:
        source = os.path.join(_site_packages(), "nvidia", nom, "bin")
        if not os.path.isdir(source):
            print(f"Attention : nvidia/{nom} absent : pas de reconnaissance vocale sur carte graphique.")
            continue
        for dll in os.listdir(source):
            if dll.lower().endswith(".dll") and dll not in NVIDIA_INUTILES:
                _copier(os.path.join(source, dll), os.path.join(CONTENU, "nvidia", nom, "bin", dll))


def archiver():
    chemin = os.path.join(SORTIE, "COVAS.zip")
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for dossier, _, noms in os.walk(APPLI):
            for nom in noms:
                complet = os.path.join(dossier, nom)
                archive.write(complet, os.path.relpath(complet, SORTIE))
    return chemin


def _iscc():
    for base in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
                 os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        chemin = os.path.join(base, "Inno Setup 6", "ISCC.exe")
        if os.path.isfile(chemin):
            return chemin
    raise SystemExit("Inno Setup 6 introuvable : winget install JRSoftware.InnoSetup")


EDITIONS = {"rtx": "RTX", "gtx": "GTX", "amd": "AMD", "alertes": "Alertes",       # voir module/edition.py
            "maj": "Mise à jour"}                                    # mise à jour légère


# =====================================================================
#  VERSION ET MISES À JOUR
# =====================================================================
def _empreinte_dossiers(dossiers):
    """Noms et tailles des fichiers de ces dossiers (sous CONTENU) -> empreinte courte ; "" si vides."""
    h, vu = hashlib.sha256(), False
    for dossier in dossiers:
        for racine, _, noms in sorted(os.walk(dossier)):
            for nom in sorted(noms):
                chemin = os.path.join(racine, nom)
                relatif = os.path.relpath(chemin, CONTENU).replace(os.sep, "/")
                h.update(f"{relatif}:{os.path.getsize(chemin)}\n".encode("utf-8"))
                vu = True
    return h.hexdigest()[:16] if vu else ""


def socle():
    """Empreinte de ce que la mise à jour légère ne contient pas (modèles vocaux, bibliothèques
    NVIDIA) : noms et tailles des fichiers. Si elle change, il faut l'installateur complet.
    Sans le dossier Vulkan : sinon l'arrivée de la version AMD aurait imposé l'installateur complet
    à tout le monde. Il a son empreinte à lui (socle_vulkan), regardée par les COVAS AMD seulement."""
    return _empreinte_dossiers([os.path.join(CONTENU, "module", nom) for nom in MODELES]
                               + [os.path.join(CONTENU, "nvidia")])


def socle_vulkan():
    return _empreinte_dossiers([os.path.join(CONTENU, "module", VULKAN)])


def ecrire_version():
    """Numéro de version de cette construction (date et heure) : Backend/data/version.json."""
    version = {"version": datetime.now().strftime("%Y.%m.%d.%H%M"), "socle": socle(),
               "socle_vulkan": socle_vulkan()}
    with open(VERSION, "w", encoding="utf-8") as f:
        json.dump(version, f, ensure_ascii=False)
        f.write("\n")
    return version


def lire_version():
    try:
        with open(VERSION, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return ecrire_version()          # application construite avant les mises à jour


def nouveautes():
    """Lignes « - ... » de distribution/NOUVEAUTES.txt (montrées dans la fenêtre de mise à jour)."""
    try:
        with open(NOUVEAUTES, encoding="utf-8") as f:
            return [l[2:].strip() for l in f if l.startswith("- ") and l[2:].strip()]
    except OSError:
        return []


def _empreinte(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def _decrire(chemin):
    return {"nom": os.path.basename(chemin), "taille": os.path.getsize(chemin), "sha256": _empreinte(chemin)}


def fichiers_installateur(edition):
    """L'installateur et ses morceaux .bin (versions RTX et AMD) fabriqués avec lui."""
    if edition == "maj":
        return [os.path.join(SORTIE, MISE_A_JOUR)]
    exe = os.path.join(SORTIE, f"Installer COVAS {EDITIONS[edition]}.exe")
    morceaux = sorted(glob.glob(os.path.join(SORTIE, f"Installer COVAS {EDITIONS[edition]}-*.bin")),
                      key=lambda c: int(c.rsplit("-", 1)[1].split(".")[0]))
    # Un morceau laissé par une construction plus ancienne n'en fait pas partie
    morceaux = [m for m in morceaux if abs(os.path.getmtime(m) - os.path.getmtime(exe)) < 3600]
    return [exe, *morceaux]


def publier_version(editions):
    """Application/covas-version.json : à joindre à la publication GitHub avec les installateurs.
    Les éditions fabriquées lors d'une construction précédente de la même version sont gardées."""
    version = lire_version()
    publie = {}
    try:
        with open(VERSION_PUBLIEE, encoding="utf-8") as f:
            ancien = json.load(f)
        if ancien.get("version") == version["version"]:
            publie = ancien
    except (OSError, ValueError):
        pass
    publie.update(version, nouveautes=nouveautes())
    publie.setdefault("complete", {})
    for edition in editions:
        decrits = [_decrire(c) for c in fichiers_installateur(edition)]
        if edition == "maj":
            publie["legere"] = decrits
        else:
            publie["complete"][edition] = decrits
    with open(VERSION_PUBLIEE, "w", encoding="utf-8") as f:
        json.dump(publie, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return publie


def installateur(edition):
    if edition == "amd" and not os.path.isfile(os.path.join(CONTENU, "module", VULKAN, "whisper-server.exe")):
        raise SystemExit("Version AMD : lance d'abord distribution/preparer_vulkan.py (whisper-server + modèles).")
    subprocess.run([_iscc(), f"/DSource={APPLI}", f"/DVersion={lire_version()['version']}",
                    f"/DEdition={edition}", f"/DNomEdition={EDITIONS[edition]}",
                    os.path.join(ICI, "covas.iss")], check=True)
    return fichiers_installateur(edition)[0]


def editions_demandees(arguments):
    """--edition rtx,gtx (ou plusieurs --edition) ; rien : toutes."""
    choisies = []
    for i, argument in enumerate(arguments):
        if argument == "--edition" and i + 1 < len(arguments):
            choisies += arguments[i + 1].lower().split(",")
    inconnues = [e for e in choisies if e not in EDITIONS]
    if inconnues:
        raise SystemExit(f"Édition inconnue : {', '.join(inconnues)} (rtx, gtx, amd, alertes ou maj)")
    if choisies:
        return choisies
    # Sans whisper-server (preparer_vulkan.py) la version AMD n'aurait pas de moteur vocal : on la saute
    vulkan = os.path.isfile(os.path.join(CONTENU, "module", VULKAN, "whisper-server.exe"))
    return [e for e in EDITIONS if e != "amd" or vulkan]


def taille(dossier):
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(dossier) for f in fs)


if __name__ == "__main__":
    if "--sans-exe" not in sys.argv:          # --sans-exe : reprend Application/COVAS tel quel
        if os.path.isdir(APPLI):
            shutil.rmtree(APPLI)
        pyinstaller()
        fichiers()
        ecrire_version()
    _copier(os.path.join(ICI, LISEZ_MOI), os.path.join(APPLI, LISEZ_MOI))
    print(f"\nApplication prête : {APPLI}  ({taille(APPLI) / 1e9:.1f} Go)"
          f"  version {lire_version()['version']}")
    if "--installateur" in sys.argv:
        editions = editions_demandees(sys.argv)
        for edition in editions:
            chemin = installateur(edition)
            print(f"Installateur : {chemin}  ({os.path.getsize(chemin) / 1e9:.2f} Go)")
        publie = publier_version(editions)
        print(f"\nVersion {publie['version']} : publie sur GitHub (Releases > Draft a new release, "
              f"étiquette v{publie['version']}) ces fichiers de {SORTIE} :")
        for decrits in [publie.get("legere") or [], *publie["complete"].values()]:
            for fichier in decrits:
                print(f"  {fichier['nom']}  ({fichier['taille'] / 1e9:.2f} Go)")
        print(f"  {os.path.basename(VERSION_PUBLIEE)}")
        if not publie["nouveautes"]:
            print("Aucune nouveauté dans distribution/NOUVEAUTES.txt : la fenêtre de mise à jour n'en montrera pas.")
    if "--zip" in sys.argv:
        print(f"Archive : {archiver()}")
