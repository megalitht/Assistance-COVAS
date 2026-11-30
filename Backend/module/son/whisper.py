"""
whisper.py — Modèle de reconnaissance vocale (Whisper), pour le COVAS et le studio vocal.

Le bon réglage dépend de la carte graphique (voir choisir()) :

  profil « rtx »        RTX (et GTX 16xx) : grand modèle (large-v3-turbo) en float16, le plus juste.
                        Carte de 6 Go ou moins : int8_float16, deux fois moins de mémoire vidéo.
  profil « gtx »        GTX 10xx (Pascal) : grand modèle en int8 sur la carte (≈ 1 Go de mémoire vidéo).
  profil « amd »        carte AMD (RX 6600...) sans NVIDIA : whisper.cpp en Vulkan (module/son/whisper_vulkan.py),
                        grand modèle compressé (q5_0), sinon petit modèle, sinon processeur.
  profil « processeur » pas de carte NVIDIA utilisable, dont les GTX 9xx (GTX 970...) : la bibliothèque
                        du modèle (CTranslate2 4) n'est compilée qu'à partir des cartes de génération 5.3,
                        une GTX 970 (5.2) ne peut pas la faire tourner. Petit modèle sur le processeur,
                        réglé pour aller vite (recherche simple au lieu de 5 pistes).

data/config.toml [voix] profil = "auto" (défaut), "rtx", "gtx", "amd" ou "processeur" force un profil ;
carte = 0, 1... choisit la carte quand il y en a plusieurs (ordre de nvidia-smi ; en profil « amd »,
numéro de la carte pour Vulkan, que whisper-server affiche au démarrage).
L'édition de l'application (module/edition.py) peut imposer un profil par défaut.
"""
import glob
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field

import numpy as np

from module.son import whisper_vulkan

_log = logging.getLogger(__name__)

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELE_GRAND = os.path.join(DOSSIER_BACKEND, "module", "modele_vocal_turbo")
MODELE_PETIT = os.path.join(DOSSIER_BACKEND, "module", "modele_vocal_fr")
VULKAN_GRAND = whisper_vulkan.GGML_GRAND
VULKAN_PETIT = whisper_vulkan.GGML_PETIT
NOMS_MODELES = {MODELE_GRAND: "large-v3-turbo", MODELE_PETIT: "small",
                VULKAN_GRAND: "large-v3-turbo q5_0", VULKAN_PETIT: "small q5_1"}
CHEMIN_MEMOIRE = os.path.join(DOSSIER_BACKEND, "data", "voix_reglage.json")
GENERATION_MIN = (5, 3)          # CTranslate2 4.x : code compilé pour sm_53 et au-delà
MEMOIRE_FLOAT16 = 6000           # Mo : en dessous, pas de grand modèle en float16 pur
# Essai de vitesse au premier lancement (2 s d'audio) : au-delà, le réglage suivant est essayé.
# Mesures (essai -> phrase réelle) : RTX 4070 Ti grand modèle 0,09 -> 0,12 s ; GTX 1650 grand
# modèle 1,7 -> 1,9 s ; GTX 1650 petit modèle 0,39 -> 0,64 s ; processeur petit modèle 1,1 -> 1,4 s.
LIMITE_GRAND = 0.45
LIMITE_PETIT = 0.9
FAISCEAU_CARTE = 5               # beam_size : 5 pistes de recherche, le plus juste
FAISCEAU_PROCESSEUR = 2          # sur le processeur : plus rapide, petit écart de justesse
_cuda = {"prepare": False}


def _preparer_cuda():
    """Bibliothèques NVIDIA (cuBLAS, cuDNN) : installées par pip, ou copiées dans l'application.
    Numérotation des cartes : celle de nvidia-smi (bus PCI), pour parler de la même carte."""
    if _cuda["prepare"]:
        return
    _cuda["prepare"] = True
    os.environ.setdefault("CUDA_DEVICE_ORDER", "PCI_BUS_ID")
    bases = [p for p in sys.path if p.endswith("site-packages")]
    if getattr(sys, "frozen", False):
        bases.insert(0, sys._MEIPASS)
    for base in bases:
        for dossier in glob.glob(os.path.join(base, "nvidia", "*", "bin")):
            os.environ["PATH"] = dossier + os.pathsep + os.environ.get("PATH", "")
            os.add_dll_directory(dossier)


def _existe(modele):
    return os.path.exists(os.path.join(modele, "model.bin"))


# =====================================================================
#  CARTES GRAPHIQUES
# =====================================================================
@dataclass
class Carte:
    index: int
    nom: str
    generation: tuple | None = None      # (5, 2) pour une GTX 970, (8, 9) pour une RTX 4070...
    memoire: int | None = None           # Mo


def cartes_nvidia():
    """Cartes NVIDIA vues par le pilote (nvidia-smi, livré avec lui). [] si aucune ou illisible."""
    try:
        sortie = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,compute_cap,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    if sortie.returncode:
        return []
    return lire_nvidia_smi(sortie.stdout)


def lire_nvidia_smi(texte):
    cartes = []
    for ligne in texte.splitlines():
        champs = [c.strip() for c in ligne.split(",")]
        if len(champs) < 4 or not champs[0].isdigit():
            continue
        try:
            majeur, mineur = (int(x) for x in champs[2].split(".")[:2])
            generation = (majeur, mineur)
        except ValueError:
            generation = None
        try:
            memoire = int(float(champs[3]))
        except ValueError:
            memoire = None
        cartes.append(Carte(int(champs[0]), champs[1], generation, memoire))
    return cartes


def cartes_amd():
    """Cartes AMD (Radeon) vues par Windows. [] si aucune, ou hors Windows. L'ordre est celui de Windows
    (pas celui de Vulkan) : il ne sert qu'à nommer la carte."""
    if os.name != "nt":
        return []
    try:
        sortie = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_VideoController).Name"],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    return lire_cartes_amd(sortie.stdout) if not sortie.returncode else []


def lire_cartes_amd(texte):
    """Noms de cartes, un par ligne -> les Radeon / AMD, en Carte (génération et mémoire inconnues)."""
    cartes = []
    for ligne in texte.splitlines():
        nom = ligne.strip()
        if nom and any(m in nom.upper() for m in ("AMD", "RADEON")):
            cartes.append(Carte(len(cartes), nom))
    return cartes


# =====================================================================
#  CHOIX DU RÉGLAGE
# =====================================================================
@dataclass
class Choix:
    profil: str                  # "rtx", "gtx", "amd" ou "processeur"
    modele: str                  # dossier du modèle (fichier GGML en Vulkan)
    device: str                  # "cuda", "vulkan" ou "cpu"
    calcul: str                  # compute_type de CTranslate2 (quantification GGML en Vulkan)
    faisceau: int                # beam_size : 5 pistes sur carte graphique, 1 sur le processeur
    index: int = 0               # carte graphique utilisée
    carte: str | None = None     # son nom
    raison: str = ""             # phrase du diagnostic
    fils: int = 0                # threads du processeur (0 : défaut de CTranslate2)
    secours: list = field(default_factory=list)   # réglages essayés avant celui-ci, en échec

    @property
    def nom_modele(self):
        return NOMS_MODELES.get(self.modele, os.path.basename(self.modele))

    def resume(self):
        ou = f"{self.carte or 'carte graphique'}" if self.device in ("cuda", "vulkan") else "processeur"
        return f"{self.nom_modele} · {ou} · {self.calcul} · profil {self.profil}"


def fils_processeur():
    """Threads pour Whisper sur le processeur : la moitié des cœurs logiques moins un, le jeu
    gardant le reste (entre 2 et 8)."""
    return max(2, min(8, (os.cpu_count() or 4) // 2 - 1))


def _processeur(raison, grand_present, petit_present):
    modele = MODELE_PETIT if petit_present or not grand_present else MODELE_GRAND
    return Choix("processeur", modele, "cpu", "int8", FAISCEAU_PROCESSEUR, raison=raison,
                 fils=fils_processeur())


def _carte_choisie(cartes, types_cuda, index_force):
    utilisables = [c for c in cartes if c.index in types_cuda]
    if not utilisables and types_cuda:          # nvidia-smi absent : on connaît seulement les types
        utilisables = [Carte(i, f"carte NVIDIA n°{i}") for i in types_cuda]
    if not utilisables:
        return None

    def rang(carte):
        types = types_cuda[carte.index]
        return ("float16" in types, "int8" in types, carte.generation or (0, 0), carte.memoire or 0)

    return next((c for c in utilisables if c.index == index_force), None) or max(utilisables, key=rang)


def integree(nom):
    """Graphique intégré au processeur Ryzen (« AMD Radeon(TM) Graphics », « Radeon 780M Graphics »...) ?
    Les cartes dédiées portent RX / Pro / R9... (« Radeon (TM) RX 480 Graphics » est dédiée)."""
    mots = nom.upper().replace("(TM)", " ").split()
    return bool(mots) and mots[-1] == "GRAPHICS" and not any(m in mots for m in ("RX", "PRO"))


def _vulkan(cartes_amd, index_force, grand_present, petit_present):
    """Réglages whisper.cpp en Vulkan. Sans carte imposée, index -1 : whisper.cpp choisit lui-même, et
    il prend d'abord les cartes dédiées. L'ordre de Windows n'est pas celui de Vulkan, et sur un Ryzen
    le graphique intégré est aussi une Radeon : imposer « la carte 0 » pouvait tomber dessus."""
    if index_force is not None:
        index, nom = index_force, f"carte Vulkan n° {index_force}"
    else:
        dediees = [c for c in cartes_amd if not integree(c.nom)]
        index, nom = -1, (dediees or cartes_amd)[0].nom
    liste = []
    if grand_present:
        liste.append(Choix("amd", VULKAN_GRAND, "vulkan", "q5_0", FAISCEAU_CARTE, index, nom,
                           "carte AMD (Vulkan) : grand modèle compressé"))
    if petit_present:
        liste.append(Choix("amd", VULKAN_PETIT, "vulkan", "q5_1", FAISCEAU_CARTE, index, nom,
                           "carte AMD (Vulkan) : petit modèle"))
    return liste


def candidats(demande="auto", cartes=(), types_cuda=None, index_force=None,
              grand_present=True, petit_present=True, cartes_amd=(),
              vulkan_grand=False, vulkan_petit=False):
    """Réglages à essayer, du plus juste au plus léger ; le dernier est toujours le processeur.
    Fonction pure (testée seule) :
    demande      : "auto", "rtx", "gtx", "amd" ou "processeur"
    cartes       : cartes NVIDIA (cartes_nvidia())
    types_cuda   : {index: types de calcul acceptés par CTranslate2} (vide : pas de CUDA)
    index_force  : carte imposée (data/config.toml [voix] carte)
    cartes_amd   : cartes AMD (cartes_amd()), utilisées en Vulkan seulement sans carte NVIDIA utilisable
    vulkan_grand, vulkan_petit : fichiers GGML (et whisper-server) présents
    Les essais (charger) gardent le premier réglage assez rapide sur CE PC : une GTX 1650 annonce le
    float16 mais met 7 s par phrase avec le grand modèle, une RTX 4070 0,1 s."""
    types_cuda = types_cuda or {}
    if demande == "processeur":
        return [_processeur("profil processeur demandé", grand_present, petit_present)]
    carte = None if demande == "amd" else _carte_choisie(cartes, types_cuda, index_force)
    ancienne = bool(carte and carte.generation and carte.generation < GENERATION_MIN)
    if carte is None or ancienne:
        amd = _vulkan(cartes_amd, index_force, vulkan_grand, vulkan_petit) \
            if cartes_amd and demande in ("auto", "amd") else []
        if ancienne:
            raison = (f"{carte.nom} : carte trop ancienne pour le modèle vocal (génération "
                      f"{carte.generation[0]}.{carte.generation[1]}, il faut 5.3 ou plus)")
        elif cartes_amd and not amd:
            raison = "carte AMD sans whisper-server / modèles Vulkan (voir distribution/preparer_vulkan.py)"
        else:
            raison = "aucune carte NVIDIA ou AMD utilisable"
        return amd + [_processeur(raison, grand_present, petit_present)]
    types = types_cuda[carte.index]
    liste = []

    def ajouter(profil, modele, calcul, raison):
        liste.append(Choix(profil, modele, "cuda", calcul, FAISCEAU_CARTE, carte.index, carte.nom, raison))

    # Le float16 « pur » n'est rapide qu'avec des cœurs tensoriels (RTX) : les GTX 16xx l'annoncent
    # aussi mais le calculent très lentement.
    rtx = "float16" in types and "GTX" not in carte.nom.upper()
    peu_de_memoire = carte.memoire is not None and carte.memoire < MEMOIRE_FLOAT16
    if grand_present and demande in ("auto", "rtx"):
        if rtx and not peu_de_memoire:
            ajouter("rtx", MODELE_GRAND, "float16", "carte RTX : grand modèle")
        if "int8_float16" in types:
            ajouter("rtx" if rtx else "gtx", MODELE_GRAND, "int8_float16", "grand modèle compressé")
        elif "int8" in types:
            ajouter("gtx", MODELE_GRAND, "int8", "grand modèle compressé (int8)")
    if petit_present and demande in ("auto", "gtx", "rtx"):
        if "int8" in types:
            ajouter("gtx", MODELE_PETIT, "int8", "petit modèle sur la carte graphique")
        else:
            ajouter("gtx", MODELE_PETIT, "float32", "petit modèle sur la carte graphique (float32)")
    if not liste and grand_present:             # profil gtx sans petit modèle
        ajouter("gtx", MODELE_GRAND, "int8_float16" if "int8_float16" in types else
                "int8" if "int8" in types else "float32", "grand modèle compressé")
    liste.append(_processeur(f"{carte.nom} trop lente pour le modèle vocal", grand_present, petit_present))
    return liste


def assez_rapide(choix, temps_essai):
    """Le réglage tient-il le rythme ? temps_essai : durée de l'essai (2 s d'audio, après chauffe)."""
    if choix.device == "cpu":
        return True
    limite = LIMITE_GRAND if choix.modele in (MODELE_GRAND, VULKAN_GRAND) else LIMITE_PETIT
    return temps_essai <= limite


def choisir(*args, **kwargs):
    """Premier candidat (sans essai) : compatibilité et tests."""
    return candidats(*args, **kwargs)[0]


def _types_cuda(ctranslate2):
    types = {}
    try:
        nombre = ctranslate2.get_cuda_device_count()
    except Exception:
        return types
    for index in range(nombre):
        try:
            types[index] = set(ctranslate2.get_supported_compute_types("cuda", index))
        except Exception:
            continue
    return types


# =====================================================================
#  CHARGEMENT
# =====================================================================
class Modele:
    """Le modèle chargé, avec son réglage (choix) et ses mesures (diagnostic)."""

    def __init__(self, whisper_model, choix, essai=None):
        self.model = whisper_model
        self.choix = choix
        self.essai = essai           # durée de l'essai de vitesse (s)
        self.mesures = []            # [(durée de la phrase, temps de transcription)] récents

    # Compatibilité : l'ancien code appelait modele.transcribe(...) directement
    def transcribe(self, *args, **kwargs):
        return self.model.transcribe(*args, **kwargs)

    def fermer(self):
        """Arrête le serveur whisper.cpp (Vulkan) ; sans effet pour les autres réglages."""
        fermer = getattr(self.model, "fermer", None)
        if fermer:
            fermer()

    def latence_moyenne(self):
        recentes = self.mesures[-20:]
        return sum(t for _, t in recentes) / len(recentes) if recentes else None


_ESSAI = (np.random.default_rng(0).normal(0, 0.01, 32000)).astype(np.float32)   # 2 s de souffle


def _mesurer(modele):
    """Durée d'une transcription de 2 s (la deuxième : la première charge les bibliothèques).
    La transcription est paresseuse : une bibliothèque NVIDIA manquante ne se voit qu'ici."""
    duree = 0.0
    for _ in range(2):
        debut = time.perf_counter()
        segments, _ = modele.transcribe(_ESSAI, language="fr", beam_size=1, max_new_tokens=8,
                                        without_timestamps=True, vad_filter=False)
        list(segments)
        duree = time.perf_counter() - debut
    return duree


def _creer(choix):
    if choix.device == "vulkan":
        serveur = whisper_vulkan.ServeurVulkan(choix.modele, fils_processeur(),
                                               choix.index if choix.index >= 0 else None)
        try:
            serveur.demarrer()
            return serveur, _mesurer(serveur)
        except BaseException:
            serveur.fermer()
            raise
    from faster_whisper import WhisperModel
    options = {"device": choix.device, "compute_type": choix.calcul}
    if choix.device == "cuda":
        options["device_index"] = choix.index
    elif choix.fils:
        options["cpu_threads"] = choix.fils
    modele = WhisperModel(choix.modele, **options)
    return modele, _mesurer(modele)


def _cle_memoire(demande, cartes, types, index_force, amd=(), vulkan=()):
    import ctranslate2
    return json.dumps([demande, index_force, ctranslate2.__version__, _existe(MODELE_GRAND),
                       _existe(MODELE_PETIT), [(c.index, c.nom, c.generation, c.memoire) for c in cartes],
                       {str(i): sorted(t) for i, t in types.items()},
                       [c.nom for c in amd], list(vulkan)], ensure_ascii=False)


def _lire_memoire(cle):
    try:
        with open(CHEMIN_MEMOIRE, encoding="utf-8") as f:
            lu = json.load(f)
        if lu.get("cle") == cle:
            return lu.get("choix")
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _ecrire_memoire(cle, choix, essai):
    try:
        with open(CHEMIN_MEMOIRE, "w", encoding="utf-8") as f:
            json.dump({"cle": cle, "essai": round(essai, 3),
                       "choix": {"modele": os.path.basename(choix.modele), "device": choix.device,
                                 "calcul": choix.calcul, "index": choix.index}}, f, ensure_ascii=False)
    except OSError as erreur:
        _log.warning(f"Réglage du modèle vocal non mémorisé : {erreur}")


def charger(signaler=None, demande=None, index_force=None):
    """Charge le modèle et renvoie un Modele (attribut .choix : le réglage retenu).
    Premier lancement : essaie les candidats() dans l'ordre et garde le premier assez rapide,
    mémorisé dans data/voix_reglage.json pour les lancements suivants (tant que le PC ne change pas).
    `signaler(texte)` : étape affichée à l'écran d'accueil (facultatif)."""
    signaler = signaler or (lambda texte: None)
    if demande is None or index_force is None:
        reglage = reglage_voix()
        demande = demande or reglage["profil"]
        index_force = reglage["carte"] if index_force is None else index_force
    _preparer_cuda()
    import ctranslate2

    types = _types_cuda(ctranslate2) if demande != "processeur" else {}
    cartes = cartes_nvidia() if types else []
    amd = cartes_amd() if demande == "amd" or (demande == "auto" and not types) else []
    vulkan = (whisper_vulkan.modele_present(VULKAN_GRAND), whisper_vulkan.modele_present(VULKAN_PETIT))
    liste = candidats(demande, cartes, types, index_force, _existe(MODELE_GRAND), _existe(MODELE_PETIT),
                      amd, *vulkan)
    cle = _cle_memoire(demande, cartes, types, index_force, amd, vulkan)
    retenu = _lire_memoire(cle)
    if retenu:                       # déjà mesuré sur ce PC : on va droit au bon réglage
        deja = [c for c in liste if os.path.basename(c.modele) == retenu["modele"]
                and c.device == retenu["device"] and c.calcul == retenu["calcul"]]
        liste = deja + [c for c in liste if c not in deja]
    essais = []
    for numero, choix in enumerate(liste):
        dernier = numero == len(liste) - 1
        ou = (choix.carte or "la carte graphique") if choix.device in ("cuda", "vulkan") else "le processeur"
        signaler(f"Modèle vocal : essai sur {ou} ({choix.nom_modele}, {choix.calcul})")
        try:
            modele, essai = _creer(choix)
        except Exception as erreur:
            _log.warning(f"Modèle vocal impossible ({choix.resume()}) : {erreur}")
            essais.append(f"{choix.resume()} : échec ({str(erreur)[:120]})")
            if dernier:
                raise
            continue
        deja_mesure = bool(retenu) and not essais
        if not deja_mesure and not dernier and not assez_rapide(choix, essai):
            _log.warning(f"Modèle vocal trop lent ({choix.resume()} : {essai:.2f} s) : réglage suivant")
            essais.append(f"{choix.resume()} : trop lent ({essai:.2f} s)")
            getattr(modele, "fermer", lambda: None)()
            del modele
            continue
        choix.secours = essais
        if not deja_mesure:
            _ecrire_memoire(cle, choix, essai)
        _log.warning(f"Modèle vocal : {choix.resume()} (essai {essai:.2f} s)")
        return Modele(modele, choix, essai)
    raise RuntimeError("aucun réglage du modèle vocal n'a fonctionné")


def reglage_voix():
    """Profil demandé : data/config.toml [voix], sinon l'édition de l'application."""
    from module import config, edition
    profil = config.valeur("voix", "profil") or "auto"
    if profil == "auto":
        profil = edition.profil_voix()
    carte = config.valeur("voix", "carte")
    return {"profil": profil if profil in ("auto", "rtx", "gtx", "amd", "processeur") else "auto",
            "carte": int(carte) if isinstance(carte, (int, float)) and carte >= 0 else None}


# =====================================================================
#  TRANSCRIPTION
# =====================================================================
# Phrases que Whisper « entend » dans un bruit ou un silence (souvenirs de sous-titres de vidéos)
HALLUCINATIONS = ("sous-titr", "sous titr", "amara", "merci d'avoir regard", "abonnez-vous",
                  "abonne-toi", "la communauté d'", "radio-canada", "www.", ".com", "♪")


def est_hallucination(texte):
    bas = texte.lower()
    return any(h in bas for h in HALLUCINATIONS)


def transcrire(modele, echantillons, prompt=""):
    """Phrase (16 kHz, mono, float32) -> texte. Mesure le temps pris (diagnostic)."""
    debut = time.perf_counter()
    choix = getattr(modele, "choix", None)
    whisper_model = getattr(modele, "model", modele)
    segments, _ = whisper_model.transcribe(
        echantillons,
        language="fr",
        beam_size=choix.faisceau if choix else 5,
        temperature=0.0,
        initial_prompt=prompt or None,
        condition_on_previous_text=False,
        without_timestamps=True,
        no_speech_threshold=0.6,
        max_new_tokens=80,          # un ordre tient en quelques mots : une hallucination s'arrête là
        vad_filter=False,           # déjà découpé par la capture (module/son/capture.py)
    )
    texte = "".join(s.text for s in segments if s.no_speech_prob < 0.6).strip()
    duree = time.perf_counter() - debut
    if isinstance(modele, Modele):
        modele.mesures.append((len(echantillons) / 16000, duree))
        del modele.mesures[:-50]
    if est_hallucination(texte):
        _log.info(f"Hallucination ignorée : {texte!r}")
        return "", duree
    return texte, duree
