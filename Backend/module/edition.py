"""
edition.py — Quelle version du COVAS est installée.

Fichier data/edition.json, écrit par distribution/construire_application.py :
  « rtx »      reconnaissance vocale complète, grand modèle sur une carte graphique récente ;
  « gtx »      reconnaissance vocale pour les cartes plus anciennes (GTX 10xx, 9xx) et les PC
               sans carte NVIDIA : grand modèle compressé si la carte le permet, sinon petit
               modèle sur le processeur ;
  « amd »      carte AMD (RX 6600...) : petit modèle de secours + whisper.cpp en Vulkan
               (module/modele_vocal_vulkan), grand modèle compressé sur la carte ;
  « alertes »  sans reconnaissance vocale : alertes, annonces, interface et boutons seulement
               (ni modèle vocal, ni micro). Les phrases tapées dans l'interface marchent toujours.
Sans fichier (lancement depuis les sources) : « complete », tout est choisi automatiquement.
"""
import json
import os

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.path.join(DOSSIER_BACKEND, "data", "edition.json")
EDITIONS = {
    "complete": {"nom": "COVAS", "voix": True, "profil": "auto"},
    "rtx": {"nom": "COVAS RTX", "voix": True, "profil": "auto"},
    "gtx": {"nom": "COVAS GTX", "voix": True, "profil": "auto"},
    "amd": {"nom": "COVAS AMD", "voix": True, "profil": "auto"},
    "alertes": {"nom": "COVAS Alertes", "voix": False, "profil": "processeur"},
}
_cache = {}


def nom():
    """'complete', 'rtx', 'gtx', 'amd' ou 'alertes'."""
    if "nom" not in _cache:
        try:
            with open(CHEMIN, encoding="utf-8") as f:
                lu = json.load(f).get("edition")
        except (OSError, ValueError, AttributeError):
            lu = None
        _cache["nom"] = lu if lu in EDITIONS else "complete"
    return _cache["nom"]


def infos():
    return {"edition": nom(), **EDITIONS[nom()]}


def reconnaissance_vocale():
    """False pour l'édition « alertes » : pas de micro ni de modèle vocal."""
    return EDITIONS[nom()]["voix"]


def profil_voix():
    return EDITIONS[nom()]["profil"]


def oublier():
    """Relit le fichier au prochain appel (tests)."""
    _cache.clear()
