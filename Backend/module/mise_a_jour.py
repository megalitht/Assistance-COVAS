"""
mise_a_jour.py — Le COVAS se met à jour lui-même, avec l'accord du joueur.

Chaque version publiée sur GitHub (page « Releases » du projet) contient, en plus des
installateurs, un petit fichier covas-version.json écrit par distribution/construire_application.py :

    {"version": "2026.12.05.1430", "socle": "<empreinte des modèles vocaux et bibliothèques NVIDIA>",
     "nouveautes": ["...", "..."],
     "legere": [{"nom": "COVAS-mise-a-jour.exe", "taille": ..., "sha256": "..."}],
     "complete": {"rtx": [...], "gtx": [...], "amd": [...], "alertes": [...]}}

L'application installée a le même fichier (sans les listes) dans data/version.json.

    verifier(forcer)        regarde s'il y a plus récent ; renvoie l'offre à montrer
    TELECHARGEMENT          télécharge l'offre en arrière-plan, vérifie chaque fichier (SHA-256)
    installer()             lance l'installateur téléchargé ; l'application doit alors se fermer

Deux sortes de mises à jour :
  - légère (cas habituel, ~0,1 Go) : même socle (modèles vocaux et NVIDIA inchangés) ; l'installateur
    « COVAS-mise-a-jour.exe » remplace le programme et les données, rien d'autre ;
  - complète : le socle a changé ; l'installateur entier de l'édition installée (RTX, GTX, AMD, Alertes).
Quand ni l'une ni l'autre n'est possible (fichier manquant dans la publication...), le joueur est
envoyé sur la page de téléchargement.

Sécurité : seules les publications du dépôt du projet sont lues, en HTTPS ; chaque fichier doit avoir
exactement la taille et l'empreinte SHA-256 annoncées (celle calculée par GitHub quand elle existe)
avant d'être lancé. Rien n'est envoyé : seul le numéro de la dernière version est demandé.

Lancé depuis les sources (pas de data/version.json) : jamais de mise à jour.
"""
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request

from module.externe import reseau

_log = logging.getLogger(__name__)

DEPOT = "megalitht/Assistance-COVAS"
URL_API = f"https://api.github.com/repos/{DEPOT}/releases/latest"
PAGE = f"https://github.com/{DEPOT}/releases/latest"
DEBUT_TELECHARGEMENT = f"https://github.com/{DEPOT}/releases/download/"
FICHIER_PUBLIE = "covas-version.json"

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHEMIN_VERSION = os.path.join(DOSSIER_BACKEND, "data", "version.json")
CHEMIN_CHOIX = os.path.join(DOSSIER_BACKEND, "data", "mise_a_jour.json")
DOSSIER_TELECHARGEMENTS = os.path.join(tempfile.gettempdir(), "COVAS-mise-a-jour")
DELAI = 8                      # s : attente d'une réponse de GitHub
DELAI_TELECHARGEMENT = 30      # s sans recevoir un octet avant d'abandonner
BLOC = 1 << 20                 # octets lus à la fois
NOUVEAUTES_MAX = 12            # lignes de nouveautés montrées
# Arguments de l'installateur (distribution/covas.iss) : fenêtre de progression seulement, attend
# que le COVAS soit fermé, puis le relance.
ARGUMENTS = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/ATTENDRE", "/RELANCER"]

_offre = {}                    # dernière offre trouvée par verifier()


class Erreur(Exception):
    """Message lisible par le joueur."""


# =====================================================================
#  VERSIONS
# =====================================================================
def version_locale():
    """{"version", "socle"} de l'application installée, ou None (sources)."""
    try:
        with open(CHEMIN_VERSION, encoding="utf-8") as f:
            lu = json.load(f)
    except (OSError, ValueError):
        return None
    return lu if isinstance(lu, dict) and lu.get("version") else None


def cle_version(texte):
    """« 2026.12.05.1430 » -> (2026, 12, 5, 1430) ; « v2026.11.29 » -> (2026, 11, 29)."""
    return tuple(int(n) for n in re.findall(r"\d+", str(texte or "")))


def plus_recente(distante, locale):
    return cle_version(distante) > cle_version(locale)


def lisible(version):
    """« 2026.12.05.1430 » -> « 05/12/2026 14:30 » (les numéros sont des dates de fabrication)."""
    n = cle_version(version)
    if len(n) >= 3 and n[0] > 2000:
        texte = f"{n[2]:02d}/{n[1]:02d}/{n[0]}"
        if len(n) >= 4:
            texte += f" {n[3] // 100:02d}:{n[3] % 100:02d}"
        return texte
    return str(version)


def _meme_socle(distante, locale):
    """La mise à jour légère suffit-elle ? Modèles vocaux et bibliothèques NVIDIA inchangés, et pour
    la version AMD, whisper-server et ses modèles aussi (socle_vulkan, regardé par elle seule)."""
    if not distante.get("socle") or distante.get("socle") != locale.get("socle"):
        return False
    return _edition() != "amd" or distante.get("socle_vulkan", "") == locale.get("socle_vulkan", "")


def _nom_simple(nom):
    """GitHub remplace les espaces des noms de fichiers par des points : on compare sans eux."""
    return re.sub(r"[^a-z0-9]", "", str(nom).lower())


def _lire_choix():
    try:
        with open(CHEMIN_CHOIX, encoding="utf-8") as f:
            lu = json.load(f)
        return lu if isinstance(lu, dict) else {}
    except (OSError, ValueError):
        return {}


def ignorer(version):
    """« Ignorer cette version » : plus proposée au lancement (le bouton de l'accueil la retrouve)."""
    choix = _lire_choix()
    choix["ignoree"] = str(version)
    try:
        os.makedirs(os.path.dirname(CHEMIN_CHOIX), exist_ok=True)
        with open(CHEMIN_CHOIX, "w", encoding="utf-8") as f:
            json.dump(choix, f, ensure_ascii=False)
    except OSError as erreur:
        return {"erreur": f"choix impossible à enregistrer ({erreur})"}
    return {"ok": True}


# =====================================================================
#  RECHERCHE
# =====================================================================
def _fichiers(liste, assets):
    """Fichiers annoncés -> [{nom, taille, sha256, url}], ou None s'il en manque un dans la publication.
    L'empreinte calculée par GitHub à l'envoi passe avant celle du fichier de version."""
    if not liste:
        return None
    par_nom = {_nom_simple(a.get("name")): a for a in assets}
    resultat = []
    for fichier in liste:
        if not isinstance(fichier, dict):
            return None
        asset = par_nom.get(_nom_simple(fichier.get("nom")))
        if not asset or not str(asset.get("browser_download_url", "")).startswith(DEBUT_TELECHARGEMENT):
            return None
        empreinte = str(asset.get("digest") or "")
        empreinte = empreinte[7:] if empreinte.startswith("sha256:") else fichier.get("sha256")
        taille = asset.get("size")
        if not empreinte or not taille or (fichier.get("taille") and fichier["taille"] != taille):
            return None
        # Nom d'origine (avec ses espaces) : l'installateur RTX retrouve ses morceaux .bin par leur nom
        nom = os.path.basename(str(fichier["nom"]))
        resultat.append({"nom": nom, "taille": taille, "sha256": str(empreinte).lower(),
                         "url": asset["browser_download_url"]})
    return resultat


def _edition():
    from module import edition
    return edition.nom()


def verifier(forcer=False):
    """Cherche une version plus récente. Renvoie un dict pour l'interface :
      etat : "sources" (pas une application installée), "a_jour", "disponible", "erreur"
      version_locale, version, version_lisible, nouveautes, type ("legere", "complete", "page"),
      taille (octets à télécharger), ignoree (le joueur a choisi « Ignorer cette version »)."""
    locale = version_locale()
    if not locale:
        return {"etat": "sources"}
    base = {"version_locale": locale["version"], "version_locale_lisible": lisible(locale["version"])}
    _nettoyer(locale["version"])
    try:
        _, publication = reseau.requete_json(URL_API, delai=DELAI)
        assets = [a for a in (publication or {}).get("assets") or [] if isinstance(a, dict)]
        fiche = next((a for a in assets if _nom_simple(a.get("name")) == _nom_simple(FICHIER_PUBLIE)), None)
        distante = None
        if fiche and str(fiche.get("browser_download_url", "")).startswith(DEBUT_TELECHARGEMENT):
            _, distante = reseau.requete_json(fiche["browser_download_url"], delai=DELAI)
    except reseau.ErreurExterne as erreur:
        _log.warning(f"Recherche de mise à jour : {erreur}")
        return {**base, "etat": "erreur", "message": "GitHub injoignable pour l'instant"}

    if not isinstance(distante, dict) or not distante.get("version"):
        # Publication sans fichier de version (ancienne façon) : seul son nom dit la version
        version = str((publication or {}).get("tag_name") or "")
        if not plus_recente(version, locale["version"]):
            return {**base, "etat": "a_jour"}
        offre = {"version": version, "type": "page", "fichiers": [], "nouveautes": []}
    else:
        version = str(distante["version"])
        if not plus_recente(version, locale["version"]):
            return {**base, "etat": "a_jour"}
        fichiers, genre = None, "page"
        if _meme_socle(distante, locale):
            fichiers, genre = _fichiers(distante.get("legere"), assets), "legere"
        if not fichiers:
            fichiers, genre = _fichiers((distante.get("complete") or {}).get(_edition()), assets), "complete"
        if not fichiers:
            fichiers, genre = [], "page"
        nouveautes = [str(n) for n in distante.get("nouveautes") or [] if str(n).strip()]
        offre = {"version": version, "type": genre, "fichiers": fichiers,
                 "nouveautes": nouveautes[:NOUVEAUTES_MAX]}

    _offre.clear()
    _offre.update(offre)
    ignoree = not forcer and _lire_choix().get("ignoree") == offre["version"]
    return {**base, "etat": "disponible", "version": offre["version"],
            "version_lisible": lisible(offre["version"]), "type": offre["type"],
            "taille": sum(f["taille"] for f in offre["fichiers"]), "nouveautes": offre["nouveautes"],
            "ignoree": ignoree, "page": PAGE}


# =====================================================================
#  TÉLÉCHARGEMENT
# =====================================================================
def _dossier(version):
    return os.path.join(DOSSIER_TELECHARGEMENTS, re.sub(r"[^0-9A-Za-z.]", "_", version))


def _nettoyer(version_installee):
    """Retire les téléchargements des versions déjà installées (ou plus anciennes)."""
    try:
        noms = os.listdir(DOSSIER_TELECHARGEMENTS)
    except OSError:
        return
    for nom in noms:
        if not plus_recente(nom, version_installee):
            shutil.rmtree(os.path.join(DOSSIER_TELECHARGEMENTS, nom), ignore_errors=True)


def _empreinte(chemin, arret=None):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(BLOC), b""):
            if arret and arret.is_set():
                raise Erreur("annulé")
            h.update(bloc)
    return h.hexdigest()


class Telechargement:
    """Un seul à la fois. etat : "attente", "telechargement", "verification", "pret", "erreur", "annule"."""

    def __init__(self):
        self._verrou = threading.Lock()
        self._arret = threading.Event()
        self._fil = None
        self.version, self.genre, self.chemins = None, None, []
        self._etat = {"etat": "attente", "fait": 0, "total": 0, "message": ""}

    def progression(self):
        with self._verrou:
            return dict(self._etat)

    def _maj(self, **valeurs):
        with self._verrou:
            self._etat.update(valeurs)

    def demarrer(self):
        if not _offre:
            return {"erreur": "aucune mise à jour à télécharger"}
        if _offre["type"] == "page":
            return {"erreur": "cette version se télécharge depuis la page", "page": PAGE}
        with self._verrou:
            if self._fil and self._fil.is_alive():
                return {"ok": True}
            self._arret.clear()
            offre = {**_offre, "fichiers": list(_offre["fichiers"])}
            self.version, self.genre, self.chemins = offre["version"], offre["type"], []
            self._etat = {"etat": "telechargement", "fait": 0,
                          "total": sum(f["taille"] for f in offre["fichiers"]), "message": ""}
            self._fil = threading.Thread(target=self._executer, args=(offre,), name="Mise à jour", daemon=True)
            self._fil.start()
        return {"ok": True}

    def annuler(self):
        self._arret.set()
        return {"ok": True}

    def attendre(self, delai=None):
        """Tests : attend la fin du téléchargement."""
        if self._fil:
            self._fil.join(delai)

    def _executer(self, offre):
        try:
            dossier = _dossier(offre["version"])
            os.makedirs(dossier, exist_ok=True)
            deja, chemins = 0, []
            for fichier in offre["fichiers"]:
                chemin = os.path.join(dossier, fichier["nom"])
                self._recuperer(fichier, chemin, deja)
                deja += fichier["taille"]
                chemins.append(chemin)
            self._maj(etat="verification", fait=deja)
            for fichier, chemin in zip(offre["fichiers"], chemins):
                if _empreinte(chemin, self._arret) != fichier["sha256"]:
                    os.remove(chemin)
                    raise Erreur(f"{fichier['nom']} est arrivé abîmé : réessaie")
            self.chemins = chemins
            self._maj(etat="pret", message="")
        except Erreur as erreur:
            annule = self._arret.is_set()
            self._maj(etat="annule" if annule else "erreur", message="" if annule else str(erreur))
        except Exception as erreur:              # droits, fichier bloqué...
            _log.exception("Téléchargement de la mise à jour")
            self._maj(etat="erreur", message=f"téléchargement impossible ({erreur})")

    def _recuperer(self, fichier, chemin, deja):
        """Télécharge un fichier, en reprenant là où un essai précédent s'est arrêté."""
        partiel = chemin + ".partiel"
        if os.path.exists(chemin) and os.path.getsize(chemin) == fichier["taille"]:
            self._maj(fait=deja + fichier["taille"])
            return
        debut = os.path.getsize(partiel) if os.path.exists(partiel) else 0
        if debut > fichier["taille"]:
            os.remove(partiel)
            debut = 0
        coupure = Erreur("connexion perdue : « Mettre à jour » reprendra où le téléchargement s'est arrêté")
        if debut < fichier["taille"]:
            entetes = {"User-Agent": reseau.USER_AGENT}
            if debut:
                entetes["Range"] = f"bytes={debut}-"
            requete = urllib.request.Request(fichier["url"], headers=entetes)
            try:
                with urllib.request.urlopen(requete, timeout=DELAI_TELECHARGEMENT) as reponse:
                    if debut and reponse.status != 206:     # le serveur repart du début
                        debut = 0
                    with open(partiel, "ab" if debut else "wb") as sortie:
                        recu = debut
                        while True:
                            if self._arret.is_set():
                                raise Erreur("annulé")
                            bloc = reponse.read(BLOC)
                            if not bloc:
                                break
                            sortie.write(bloc)
                            recu += len(bloc)
                            if recu > fichier["taille"]:
                                raise Erreur(f"{fichier['nom']} est plus gros qu'annoncé : réessaie plus tard")
                            self._maj(fait=deja + recu)
            except urllib.error.HTTPError as erreur:
                raise Erreur(f"GitHub refuse le téléchargement (HTTP {erreur.code})") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as erreur:
                raise coupure from erreur
            except OSError as erreur:
                if getattr(erreur, "errno", None) == 28:
                    raise Erreur("disque plein") from None
                raise coupure from erreur
        if os.path.getsize(partiel) != fichier["taille"]:
            raise coupure
        os.replace(partiel, chemin)


TELECHARGEMENT = Telechargement()


# =====================================================================
#  INSTALLATION
# =====================================================================
def _arguments_installateur():
    arguments = list(ARGUMENTS)
    # Version complète : garder le choix « sans carte graphique » si les bibliothèques NVIDIA
    # n'avaient pas été installées (pas de carte NVIDIA utilisable, ou /PROCESSEUR)
    if TELECHARGEMENT.genre == "complete" and _edition() != "alertes" \
            and not os.path.isdir(os.path.join(DOSSIER_BACKEND, "nvidia")):
        arguments.append("/PROCESSEUR")
    return arguments


def installer(lancer=subprocess.Popen):
    """Lance l'installateur téléchargé, détaché du COVAS. L'appelant ferme ensuite l'application :
    l'installateur attend qu'elle soit fermée, remplace les fichiers et la relance."""
    if TELECHARGEMENT.progression()["etat"] != "pret" or not TELECHARGEMENT.chemins:
        return {"erreur": "la mise à jour n'est pas encore téléchargée"}
    programme = next((c for c in TELECHARGEMENT.chemins if c.lower().endswith(".exe")), None)
    if not programme:
        return {"erreur": "installateur introuvable dans le téléchargement"}
    options = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        lancer([programme, *_arguments_installateur()], cwd=os.path.dirname(programme),
               close_fds=True, **options)
    except OSError as erreur:
        return {"erreur": f"installateur impossible à lancer ({erreur})"}
    return {"ok": True}
