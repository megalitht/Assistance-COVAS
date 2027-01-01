# module/dialogue/cerveau.py
import json
import logging
import os
import random

from module import chrono
from module.son import sons

_log = logging.getLogger(__name__)

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHEMIN_BARKS = os.path.join(DOSSIER_BACKEND, "data", "barks.json")
CHEMIN_SVP = os.path.join(DOSSIER_BACKEND, "data", "son", "Easter-egg", "SVP.mp3")


def _existants(chemins):
    """Garde seulement les fichiers audio déjà enregistrés : barks.json peut ainsi lister
    à l'avance des répliques qui ne sont pas encore prêtes (voir SCRIPT_VOIX.md).
    L'extension écrite n'importe pas : un .wav déposé à la place du .mp3 est trouvé aussi."""
    trouves = (sons.trouver(os.path.join(DOSSIER_BACKEND, c)) for c in chemins or [] if c)
    return [c for c in trouves if c]


async def obtenir_chemin_audio(action: str, polite: bool = False) -> str:
    with chrono.etape("Choix de la réplique", "voix"):
        return _choisir(action, polite)


def _choisir(action, polite):
    """
    Cherche et retourne le chemin d'un fichier audio depuis barks.json.
    Gère la politesse (30%) et les easter eggs génériques (15%).
    La réplique ne remplace jamais la commande : elle est seulement jouée avec elle.
    """
    svp = sons.trouver(CHEMIN_SVP)
    if polite and svp and random.random() < 0.30:
        return svp

    try:
        with open(CHEMIN_BARKS, "r", encoding="utf-8") as f:
            barks = json.load(f)

        if action in barks:
            oeufs = _existants(barks[action].get("easter_egg"))
            if oeufs and random.random() < 0.15:
                return random.choice(oeufs)

            reponses = _existants(barks[action].get("reponses"))
            if reponses:
                return random.choice(reponses)

    except Exception as e:
        _log.warning(f"Erreur lors de la lecture du JSON : {e}")

    return None
