"""
diagnostic.py — Rapport lisible de ce que fait le COVAS : data/diagnostic.txt.

Pour aider à distance un commandant chez qui « le COVAS ne comprend rien » ou « les boutons ne font
rien » : il suffit qu'il envoie ce fichier (bouton « Rapport » de l'interface, ou le dossier
Backend/data de l'application). Il contient :
  - la version (édition), le réglage du modèle vocal et son temps de réponse mesuré ;
  - le micro ouvert, son niveau, l'état de l'écoute ;
  - les dossiers du jeu trouvés (journaux, touches), le jeu lancé en administrateur ou non ;
  - les dernières phrases entendues : durée, temps de transcription, texte, décision prise, et si le
    jeu était au premier plan (en jeu, la carte graphique est partagée avec lui) ;
  - les temps de transcription de la session, en jeu et hors jeu (médiane, maximum) ;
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
_temps = {True: [], False: []}      # temps de transcription de la session : en jeu / hors jeu
LENT = 2.0                          # s : une réponse plus lente fait attendre le commandant
_boutons = deque(maxlen=15)
_ecriture = {"derniere": 0.0}


def noter(rubrique, **valeurs):
    """Ajoute ou remplace des informations d'une rubrique (« Modèle vocal », « Micro »...)."""
    with _verrou:
        _infos.setdefault(rubrique, {}).update(valeurs)
    ecrire_bientot()


def phrase(duree, transcription, texte, decision="", attente=0.0, jeu=None):
    """Une phrase entendue : durée (s), temps de transcription (s), texte, décision prise.
    jeu : True si le jeu était au premier plan, False sinon, None si on ne sait pas."""
    with _verrou:
        _phrases.append((datetime.now().strftime("%H:%M:%S"), duree, transcription, attente,
                         texte, decision, jeu))
        if jeu is not None and transcription > 0:
            _temps[jeu].append(transcription)
            del _temps[jeu][:-500]
    ecrire_bientot()


def _resume_temps(temps):
    tries = sorted(temps)
    milieu = len(tries) // 2
    mediane = tries[milieu] if len(tries) % 2 else (tries[milieu - 1] + tries[milieu]) / 2
    lentes = sum(t > LENT for t in tries)
    return (f"{len(tries)} phrase{'s' if len(tries) > 1 else ''}, médiane {mediane:.2f} s, maximum "
            f"{tries[-1]:.2f} s, plus de {LENT:.0f} s : {lentes}").replace(".", ",")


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
        if _temps[True] or _temps[False]:
            lignes.append("== Temps de transcription de la session")
            for jeu, nom in ((True, "en jeu (jeu au premier plan)"), (False, "hors jeu")):
                if _temps[jeu]:
                    lignes.append(f"  {nom} : {_resume_temps(_temps[jeu])}")
            lignes.append("")
        lignes.append("== Dernières phrases (heure · durée · attente · transcription · jeu · texte -> décision)")
        lieux = {True: "en jeu", False: "hors jeu", None: "?"}
        for h, duree, transcription, attente, dit, decision, jeu in _phrases:
            lignes.append(f"  {h} · {duree:4.1f} s · {attente:4.1f} s · {transcription:4.2f} s · {lieux[jeu]} · "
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
