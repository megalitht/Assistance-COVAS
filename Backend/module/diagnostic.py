"""
diagnostic.py — Rapport lisible de ce que fait le COVAS : data/diagnostic.txt.

Pour aider à distance un commandant chez qui « le COVAS ne comprend rien » ou « les boutons ne font
rien » : il suffit qu'il envoie ce fichier (bouton « Rapport » de l'interface, ou le dossier
Backend/data de l'application). Il contient :
  - la version (édition), le réglage du modèle vocal et son temps de réponse mesuré ;
  - le micro ouvert, son niveau, l'état de l'écoute ;
  - les dossiers du jeu trouvés (journaux, touches), le jeu lancé en administrateur ou non ;
  - les dernières phrases entendues : durée, temps de transcription, texte, décision prise ;
  - les derniers boutons de l'interface et ce qu'ils ont donné.
Aucun nom de commandant ni de système n'y est écrit (seulement ce qui a été dit au COVAS).
"""
import logging
import os
import platform
import threading
import time
from collections import deque
from datetime import datetime

_log = logging.getLogger(__name__)

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.path.join(DOSSIER_BACKEND, "data", "diagnostic.txt")
_verrou = threading.Lock()
_infos = {}                         # rubrique -> {clé: valeur}
_phrases = deque(maxlen=25)
_boutons = deque(maxlen=15)
_ecriture = {"derniere": 0.0}


def noter(rubrique, **valeurs):
    """Ajoute ou remplace des informations d'une rubrique (« Modèle vocal », « Micro »...)."""
    with _verrou:
        _infos.setdefault(rubrique, {}).update(valeurs)
    ecrire_bientot()


def phrase(duree, transcription, texte, decision="", attente=0.0):
    """Une phrase entendue : durée (s), temps de transcription (s), texte, décision prise."""
    with _verrou:
        _phrases.append((datetime.now().strftime("%H:%M:%S"), duree, transcription, attente,
                         texte, decision))
    ecrire_bientot()


def bouton(action, resultat):
    with _verrou:
        _boutons.append((datetime.now().strftime("%H:%M:%S"), action, resultat))
    ecrire_bientot()


def texte():
    with _verrou:
        lignes = [f"COVAS — diagnostic du {datetime.now():%d/%m/%Y %H:%M:%S}",
                  f"Windows {platform.release()} ({platform.version()}), {os.cpu_count()} cœurs logiques", ""]
        for rubrique, valeurs in _infos.items():
            lignes.append(f"== {rubrique}")
            lignes += [f"  {cle} : {valeur}" for cle, valeur in valeurs.items()]
            lignes.append("")
        lignes.append("== Dernières phrases (heure · durée · attente · transcription · texte -> décision)")
        for h, duree, transcription, attente, dit, decision in _phrases:
            lignes.append(f"  {h} · {duree:4.1f} s · {attente:4.1f} s · {transcription:4.2f} s · "
                          f"« {dit or '(rien)'} » -> {decision}")
        if not _phrases:
            lignes.append("  (aucune)")
        lignes += ["", "== Derniers boutons de l'interface"]
        lignes += [f"  {h} · {action} -> {resultat}" for h, action, resultat in _boutons] or ["  (aucun)"]
    return "\n".join(lignes) + "\n"


def ecrire():
    try:
        os.makedirs(os.path.dirname(CHEMIN), exist_ok=True)
        with open(CHEMIN, "w", encoding="utf-8") as f:
            f.write(texte())
        _ecriture["derniere"] = time.monotonic()
    except OSError as erreur:
        _log.warning(f"Diagnostic non écrit : {erreur}")


def ecrire_bientot(ecart=2.0):
    """Écrit le fichier, au plus une fois toutes les `ecart` secondes (le reste suit au prochain appel)."""
    if time.monotonic() - _ecriture["derniere"] >= ecart:
        ecrire()
