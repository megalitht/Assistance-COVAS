"""
chrono.py — Temps de réaction du COVAS, étape par étape (page Réglages > Réactivité).

Une MESURE commence quand le commandant a fini de parler (ou clique, ou écrit, ou quand le jeu écrit
une ligne dans son journal) et contient des ÉTAPES imbriquées : silence de fin de phrase, Whisper,
compréhension, touches, réplique... Le temps de réaction est le premier EFFET perceptible : une touche
envoyée au jeu ou un son qui démarre. Une mesure sans effet n'est pas gardée (phrase sans « Covas »,
événement du journal que le COVAS ne commente pas).

  with chrono.mesurer("bouton", "train_atterrissage"):   mesure complète
  with chrono.etape("Compréhension", "comprehension"):   étape de la mesure en cours (sinon, rien)
  chrono.effet("touche" | "son")                         effet perceptible
  FileSuivie                                             file asyncio qui transmet la mesure

La mesure suit le code toute seule (contextvars) : les tâches asyncio et asyncio.to_thread en héritent.
Entre deux tâches reliées par une file, c'est FileSuivie qui la transmet. Une mesure se ferme quand
plus rien ne la retient : ni son code de départ, ni un élément en file, ni un programme (décollage...)
qui n'a encore rien fait. Les étapes qui arrivent ensuite sont ignorées.

Les dernières mesures sont gardées dans data/temps_reaction.json (sur ce PC seulement).
"""
import asyncio
import json
import logging
import os
import threading
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime

_log = logging.getLogger(__name__)

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.path.join(DOSSIER_BACKEND, "data", "temps_reaction.json")
VERSION = 1
MESURES_MAX = 300
ETAPES_MAX = 200             # par mesure : une longue séquence de touches ne grossit pas le fichier
ECART_ECRITURE = 5.0         # s entre deux écritures du fichier
ATTENTE_VISIBLE = 0.002      # s : une attente en file plus courte n'est pas une étape

horloge = time.perf_counter  # précis partout (time.monotonic avance par pas de 15 ms sous Windows)

_verrou = threading.RLock()  # des étapes se terminent dans d'autres fils (asyncio.to_thread)
_courante = ContextVar("mesure", default=(None, None))       # (mesure, étape parente)
_mesures = deque(maxlen=MESURES_MAX)
_session = datetime.now().isoformat(timespec="seconds")
_fichier = {"lu": False, "ecrit": -1e9}


def depuis_monotonic(instant):
    """Instant de time.monotonic (module/son/capture.py) -> instant de l'horloge des mesures."""
    return horloge() - (time.monotonic() - instant)


class Mesure:
    def __init__(self, genre, action="", texte="", debut=None, jeu=None):
        self.genre, self.action, self.texte, self.jeu = genre, action, texte, jeu
        self.debut = horloge() if debut is None else debut
        self.date = datetime.now().isoformat(timespec="milliseconds")
        self.etapes = []             # [nom, famille, parente, début, fin]
        self.effets = {}             # "touche" / "son" -> premier instant
        self.retenues = 1
        self.en_suspens = False      # programme lancé qui n'a encore rien fait
        self.fermee = False

    def retenir(self):
        with _verrou:
            self.retenues += 1

    def relacher(self):
        with _verrou:
            self.retenues -= 1
            if self.retenues > 0 or self.fermee:
                return
            self.fermee = True
        if self.effets:
            _garder(self)

    def finir_suspens(self):
        with _verrou:
            if not self.en_suspens:
                return
            self.en_suspens = False
        self.relacher()

    def document(self):
        def ms(instant):
            return round((instant - self.debut) * 1000, 1)
        derniers = [e[4] for e in self.etapes if e[4] is not None] + list(self.effets.values())
        fin = max(derniers, default=self.debut)
        return {"date": self.date, "session": _session, "genre": self.genre, "action": self.action,
                "texte": self.texte, "jeu": self.jeu, "reaction": ms(min(self.effets.values())),
                "touche": ms(self.effets["touche"]) if "touche" in self.effets else None,
                "son": ms(self.effets["son"]) if "son" in self.effets else None, "duree": ms(fin),
                # Une étape pas finie (attente d'un programme) s'arrête avec la mesure
                "etapes": [[nom, famille, parente, ms(debut), ms(max(debut, fin if f is None else f))]
                           for nom, famille, parente, debut, f in self.etapes]}


def _ouverte():
    mesure, parente = _courante.get()
    return (mesure, parente) if mesure is not None and not mesure.fermee else (None, None)


# =====================================================================
#  MESURES
# =====================================================================
def commencer(genre, action="", texte="", debut=None, jeu=None):
    """Commence une mesure pour la tâche en cours ; terminer() la rend. Voir aussi mesurer()."""
    mesure = Mesure(genre, action, texte, debut, jeu)
    _courante.set((mesure, None))
    return mesure


def terminer():
    """Fin du code de départ. La mesure reste ouverte tant qu'une file ou un programme la retient."""
    mesure, _ = _courante.get()
    _courante.set((None, None))
    if mesure is not None:
        mesure.relacher()


@contextmanager
def mesurer(genre, action="", texte="", debut=None, jeu=None):
    avant = _courante.get()
    mesure = commencer(genre, action, texte, debut, jeu)
    try:
        yield mesure
    finally:
        _courante.set(avant)
        mesure.relacher()


def nommer(action=None, texte=None):
    """Ce que fait la mesure en cours, une fois la phrase comprise."""
    mesure, _ = _ouverte()
    if mesure is not None:
        mesure.action = mesure.action if action is None else action
        mesure.texte = mesure.texte if texte is None else texte


@contextmanager
def etape(nom, famille=""):
    """Étape de la mesure en cours ; ne fait rien s'il n'y en a pas."""
    mesure, parente = _ouverte()
    if mesure is None:
        yield
        return
    with _verrou:
        numero = len(mesure.etapes)
        if numero >= ETAPES_MAX:
            numero = None
        else:
            ligne = [nom, famille, parente, horloge(), None]
            mesure.etapes.append(ligne)
    if numero is None:
        yield
        return
    jeton = _courante.set((mesure, numero))
    try:
        yield
    finally:
        _courante.reset(jeton)
        ligne[4] = horloge()


def ajouter(nom, famille, debut, fin=None):
    """Étape déjà passée (silence de fin de phrase, attente en file)."""
    mesure, parente = _ouverte()
    if mesure is not None:
        with _verrou:
            if len(mesure.etapes) < ETAPES_MAX:
                mesure.etapes.append([nom, famille, parente, debut, horloge() if fin is None else fin])


def effet(nature):
    """Le commandant perçoit quelque chose : touche envoyée au jeu, son qui démarre."""
    mesure, _ = _ouverte()
    if mesure is not None:
        mesure.effets.setdefault(nature, horloge())
        mesure.finir_suspens()


def suspendre():
    """Un programme part en tâche de fond : la mesure attend son premier effet.
    Renvoie la fonction à appeler quand le programme se termine (même sans effet)."""
    mesure, _ = _ouverte()
    if mesure is None or mesure.en_suspens or mesure.effets:
        return lambda: None
    mesure.retenir()
    mesure.en_suspens = True
    return mesure.finir_suspens


class FileSuivie(asyncio.Queue):
    """File asyncio (un seul lecteur) où chaque élément emporte la mesure de celui qui l'a déposé :
        element = await file.get()
        with file.suivre("Attente..."):    # juste après get(), avant tout autre await
            ...                            # étapes rattachées à la mesure de l'élément"""

    _pris = (None, None, 0.0)

    def _put(self, element):
        mesure, parente = _ouverte()
        if mesure is not None:
            mesure.retenir()
        self._queue.append((element, mesure, parente, horloge()))

    def _get(self):
        element, *self._pris = self._queue.popleft()
        return element

    @contextmanager
    def suivre(self, attente):
        mesure, parente, depot = self._pris
        self._pris = (None, None, 0.0)
        jeton = _courante.set((mesure, parente))
        try:
            if horloge() - depot >= ATTENTE_VISIBLE:
                ajouter(attente, "attente", depot)
            yield
        finally:
            _courante.reset(jeton)
            if mesure is not None:
                mesure.relacher()


# =====================================================================
#  FICHIER (data/temps_reaction.json)
# =====================================================================
def _charger():
    """Mesures des lancements précédents : un fichier absent ou abîmé est ignoré."""
    if _fichier["lu"]:
        return
    _fichier["lu"] = True
    try:
        with open(CHEMIN, encoding="utf-8") as f:
            document = json.load(f)
        if document.get("version") == VERSION:
            _mesures.extend(m for m in document["mesures"] if isinstance(m, dict))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as erreur:
        _log.warning(f"Temps de réaction illisibles : {erreur}")


def _garder(mesure):
    with _verrou:
        _charger()
        _mesures.append(mesure.document())
        if time.monotonic() - _fichier["ecrit"] >= ECART_ECRITURE:
            ecrire()


def lire():
    """Ce que la page affiche : {"version", "session", "mesures": [...]}, les plus anciennes d'abord."""
    with _verrou:
        _charger()
        return {"version": VERSION, "session": _session, "mesures": list(_mesures)}


def ecrire():
    with _verrou:
        document = lire()
        if not document["mesures"]:
            return
        _fichier["ecrit"] = time.monotonic()
        provisoire = CHEMIN + ".tmp"
        try:
            with open(provisoire, "w", encoding="utf-8") as f:
                json.dump(document, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(provisoire, CHEMIN)       # jamais de fichier à moitié écrit
        except OSError as erreur:
            _log.warning(f"Temps de réaction non écrits : {erreur}")
