"""
capture.py — Écoute continue du micro, découpée en phrases.

L'ancienne écoute (speech_recognition) ouvrait le micro pour une phrase, le refermait pendant la
transcription, et le rouvrait toutes les 3 secondes de silence : un ordre dit à ce moment-là
perdait son début (« Covas » compris). Ici :

  - le micro reste ouvert en permanence (fil « Écoute »), rien n'est perdu entre deux phrases ;
  - un détecteur de voix (Silero VAD, livré avec faster-whisper, sur le processeur, ~0,2 ms par
    trame de 32 ms) repère le début et la fin de chaque phrase, quel que soit le volume du micro
    (un seuil d'énergie, lui, coupait les micros réglés trop bas) ;
  - chaque phrase garde 0,35 s d'audio AVANT le début détecté : la première syllabe n'est plus mangée ;
  - le volume de la phrase est remis à niveau avant Whisper (micro trop faible) ;
  - le fil d'écoute passe « au-dessus de la normale » (Windows, module/son/priorite.py) : quand le
    jeu charge le processeur, il ne perd plus de morceaux du micro.

Option « appuyer pour parler » (Réglages > Son) : seule la voix dite touche enfoncée compte, sans
« Covas ». Pratique quand on parle sur Discord en jouant.

Le micro est fermé tant que l'écoute est en pause (studio vocal, test du micro).
Les phrases sont lues par main.py avec Ecoute.phrase().
"""
import logging
import math
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

from module import config
from module.son import audio, priorite
from module.son import ecoute as pause_ecoute

_log = logging.getLogger(__name__)

TAUX = 16000                 # Hz : ce que Whisper et Silero attendent
TRAME = 512                  # échantillons (32 ms) : taille imposée par Silero VAD
DUREE_TRAME = TRAME / TAUX
AVANT = 0.35                 # s d'audio gardées avant le début détecté d'une phrase
PAROLE_MIN = 0.25            # s de voix au moins : en dessous, c'est un clic ou un souffle
ECART_FIN = 0.15             # la voix continue tant que la probabilité reste au-dessus de seuil - écart
FILE_MAX = 6                 # phrases en attente au plus (les plus anciennes partent)
NIVEAU_CIBLE = 0.5           # crête visée après mise à niveau (0 dBFS = 1)
GAIN_MAX = 12.0              # on n'amplifie pas un bruit de fond au-delà


@dataclass
class Phrase:
    audio: np.ndarray        # 16 kHz, mono, float32
    debut: float             # time.monotonic() du début de la voix
    fin: float
    appel: bool = False      # dite touche « appuyer pour parler » enfoncée : adressée au COVAS
    crete: float = 0.0       # crête avant mise à niveau (0 à 1)
    fin_voix: float = None   # dernier son de voix : `fin` moins le silence attendu (module/chrono.py)

    @property
    def duree(self):
        return len(self.audio) / TAUX


# =====================================================================
#  DÉTECTEUR DE VOIX (Silero VAD, en continu)
# =====================================================================
class Detecteur:
    """Probabilité de voix de chaque trame de 512 échantillons, en gardant la mémoire du modèle
    d'une trame à l'autre (même calcul que faster_whisper.vad, trame par trame)."""

    CONTEXTE = 64

    def __init__(self):
        from faster_whisper.vad import get_vad_model
        self._session = get_vad_model().session
        self.reinitialiser()

    def reinitialiser(self):
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._contexte = np.zeros(self.CONTEXTE, dtype=np.float32)

    def __call__(self, trame):
        entree = np.concatenate([self._contexte, trame]).astype(np.float32)[None, :]
        sortie, self._h, self._c = self._session.run(None, {"input": entree, "h": self._h, "c": self._c})
        self._contexte = trame[-self.CONTEXTE:].astype(np.float32)
        return float(np.asarray(sortie).ravel()[0])


# =====================================================================
#  DÉCOUPAGE EN PHRASES (sans micro : testé seul)
# =====================================================================
class Decoupeur:
    """Reçoit les trames une à une, rend les phrases terminées.
    detecteur(trame) -> probabilité de voix (0 à 1)."""

    def __init__(self, detecteur, sensibilite=0.5, fin_de_phrase=0.6, duree_max=10.0,
                 horloge=time.monotonic):
        self.detecteur = detecteur
        self.horloge = horloge
        self.regler(sensibilite, fin_de_phrase, duree_max)
        self._avant = deque(maxlen=max(1, round(AVANT / DUREE_TRAME)))
        self._trames = []
        self._voix = 0               # trames de voix dans la phrase en cours
        self._silence = 0            # trames de silence consécutives à la fin
        self._debut = None
        self._appel = False
        self.probabilite = 0.0

    def regler(self, sensibilite, fin_de_phrase, duree_max):
        self.seuil = min(0.9, max(0.2, float(sensibilite)))
        self.trames_fin = max(3, round(min(2.0, max(0.3, float(fin_de_phrase))) / DUREE_TRAME))
        self.trames_max = max(10, round(min(30.0, max(2.0, float(duree_max))) / DUREE_TRAME))

    @property
    def en_phrase(self):
        return self._debut is not None

    def _commencer(self, maintenant, appel=False):
        self._trames = list(self._avant)
        self._debut = maintenant - len(self._trames) * DUREE_TRAME
        self._voix, self._silence, self._appel = 0, 0, appel

    def _terminer(self, maintenant):
        trames, voix, debut, appel = self._trames, self._voix, self._debut, self._appel
        silence = 0 if appel else self._silence
        self._trames, self._debut, self._voix, self._silence, self._appel = [], None, 0, 0, False
        self._avant.clear()
        if voix * DUREE_TRAME < PAROLE_MIN:
            return None
        garde = len(trames) - max(0, silence - 3)        # ~0,1 s de silence en queue suffit
        phrase = _phrase(np.concatenate(trames[:garde]), debut, maintenant, appel)
        phrase.fin_voix = maintenant - silence * DUREE_TRAME
        return phrase

    def ajouter(self, trame, appui=None):
        """Une trame de 512 échantillons. appui : None (écoute permanente), True/False (état de la
        touche « appuyer pour parler »). Renvoie la phrase terminée, ou None."""
        maintenant = self.horloge()
        p = self.detecteur(trame)
        self.probabilite = p

        if appui is not None:                       # appuyer pour parler : la touche décide
            if appui and not self.en_phrase:
                self._commencer(maintenant, appel=True)
            if self.en_phrase:
                self._trames.append(trame)
                if p >= self.seuil - ECART_FIN:
                    self._voix += 1
                if not appui or len(self._trames) >= self.trames_max:
                    return self._terminer(maintenant)
            else:
                self._avant.append(trame)
            return None

        if not self.en_phrase:
            self._avant.append(trame)
            if p >= self.seuil:
                self._commencer(maintenant)
                self._voix = 1
            return None

        self._trames.append(trame)
        if p >= self.seuil - ECART_FIN:
            self._voix += 1
            self._silence = 0
        else:
            self._silence += 1
        if self._silence >= self.trames_fin or len(self._trames) >= self.trames_max:
            return self._terminer(maintenant)
        return None

    def vider(self):
        """Phrase en cours rendue telle quelle (arrêt de l'écoute), ou None."""
        if not self.en_phrase:
            return None
        return self._terminer(self.horloge())


def mettre_a_niveau(echantillons):
    """(audio remis à niveau, crête d'origine) : un micro trop faible est amplifié (×12 au plus)."""
    crete = float(np.max(np.abs(echantillons))) if len(echantillons) else 0.0
    if crete <= 1e-4:
        return echantillons.astype(np.float32), crete
    gain = min(GAIN_MAX, NIVEAU_CIBLE / crete) if crete < NIVEAU_CIBLE else 1.0
    return (echantillons * gain).astype(np.float32), crete


def _phrase(brut, debut, fin, appel):
    son, crete = mettre_a_niveau(brut)
    return Phrase(son, debut, fin, appel, crete)


# =====================================================================
#  RÉÉCHANTILLONNAGE (micro qui refuse 16 kHz)
# =====================================================================
class Reechantillonneur:
    """Taux du micro -> 16 kHz : filtre passe-bas (sinus cardinal fenêtré) puis interpolation."""

    def __init__(self, taux):
        self.ratio = taux / TAUX
        if self.ratio > 1:
            n = 63
            t = np.arange(n) - (n - 1) / 2
            coupure = 0.45 / self.ratio            # fréquence normalisée (Nyquist de la sortie)
            self.filtre = (2 * coupure * np.sinc(2 * coupure * t) * np.hamming(n)).astype(np.float32)
            self.filtre /= self.filtre.sum()
        else:
            self.filtre = np.ones(1, dtype=np.float32)
        self._histo = np.zeros(len(self.filtre) - 1, dtype=np.float32)
        self._reste = np.zeros(0, dtype=np.float32)
        self._pos = 0.0

    def __call__(self, bloc):
        if self.ratio == 1:
            return bloc
        x = np.concatenate([self._histo, bloc])
        if len(self._histo):
            self._histo = x[-len(self._histo):]
        filtre = np.convolve(x, self.filtre, mode="valid")
        y = np.concatenate([self._reste, filtre])
        if len(y) < 2:
            self._reste = y
            return np.zeros(0, dtype=np.float32)
        positions = np.arange(self._pos, len(y) - 1, self.ratio)
        sortie = np.interp(positions, np.arange(len(y)), y).astype(np.float32)
        suivante = positions[-1] + self.ratio if len(positions) else self._pos
        consomme = int(suivante)
        self._reste, self._pos = y[consomme:], suivante - consomme
        return sortie


# =====================================================================
#  TOUCHE « APPUYER POUR PARLER »
# =====================================================================
_TOUCHES = {
    **{f"f{n}": 0x6F + n for n in range(1, 25)},
    **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
    **{str(n): 0x30 + n for n in range(10)},
    "souris4": 0x05, "souris5": 0x06, "molette": 0x04, "insert": 0x2D, "inser": 0x2D,
    "pause": 0x13, "verrnum": 0x90, "verr num": 0x90, "arretdefil": 0x91, "ctrl droit": 0xA3,
    "ctrl gauche": 0xA2, "alt droit": 0xA5, "alt gauche": 0xA4, "maj droit": 0xA1,
    "maj gauche": 0xA0, "espace": 0x20, "tab": 0x09, "fin": 0x23, "debut": 0x24,
}


def code_touche(nom):
    """Code de touche Windows (VK) d'un nom de data/config.toml, None si vide ou inconnu."""
    nom = " ".join((nom or "").lower().replace(".", "").replace("é", "e").split())
    return _TOUCHES.get(nom) or _TOUCHES.get(nom.replace(" ", ""))


def touche_enfoncee(code):
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetAsyncKeyState(code) & 0x8000)
    except (AttributeError, OSError):
        return False


def reglages_ecoute():
    """Sensibilité et touche « appuyer pour parler » : Réglages > Son (data/reglages.json) ;
    fin de phrase et durée maximale : data/config.toml [voix]."""
    from module.interface import reglages
    son, voix = reglages.audio(), config.section("voix")
    return {"sensibilite": son.get("sensibilite", 50) / 100, "parler": son.get("parler") or "",
            "fin_de_phrase": voix["fin_de_phrase"], "duree_max": voix["duree_max"]}


# =====================================================================
#  ÉCOUTE (fil qui lit le micro)
# =====================================================================
class Ecoute:
    """Lit le micro choisi (Réglages > Son) en continu et range les phrases dans une file."""

    def __init__(self, detecteur=None):
        self._detecteur = detecteur
        self._file = queue.Queue()
        self._arret = threading.Event()
        self._fil = None
        self.etat = "arret"            # arret | ecoute | pause | erreur
        self.micro = None              # nom du micro ouvert
        self.taux = None
        self.niveau = -90.0            # dBFS de la dernière trame
        self.erreur = None
        self.decoupeur = None
        self.priorite = False          # fil d'écoute passé « au-dessus de la normale » (Windows)

    # --- Lecture par main.py ---------------------------------------------
    def phrase(self, delai=None):
        """Prochaine phrase (bloquant), None au bout de `delai` secondes."""
        try:
            return self._file.get(timeout=delai)
        except queue.Empty:
            return None

    def vider(self):
        while True:
            try:
                self._file.get_nowait()
            except queue.Empty:
                return

    def _ranger(self, phrase):
        if phrase is None:
            return
        while self._file.qsize() >= FILE_MAX:
            try:
                self._file.get_nowait()
                _log.warning("Trop de phrases en attente : la plus ancienne est abandonnée")
            except queue.Empty:
                break
        self._file.put(phrase)

    # --- Fil d'écoute ----------------------------------------------------
    def demarrer(self):
        if self._fil and self._fil.is_alive():
            return
        if self._detecteur is None:
            self._detecteur = Detecteur()
        reglage = reglages_ecoute()
        self.decoupeur = Decoupeur(self._detecteur, reglage["sensibilite"], reglage["fin_de_phrase"],
                                   reglage["duree_max"])
        self._arret.clear()
        self._fil = threading.Thread(target=self._boucle, name="Écoute", daemon=True)
        self._fil.start()

    def arreter(self):
        self._arret.set()
        if self._fil:
            self._fil.join(2)

    def _boucle(self):
        # Le jeu charge le processeur : un fil d'écoute qui attend son tour perd des morceaux du micro
        self.priorite = priorite.priorite_fil()
        while not self._arret.is_set():
            if pause_ecoute.PAUSE.is_set():
                self.etat = "pause"
                time.sleep(0.2)
                continue
            try:
                self._lire_micro()
            except Exception as erreur:          # micro débranché, refusé par Windows...
                self.etat, self.erreur = "erreur", str(erreur)
                _log.warning(f"Micro inaccessible : {erreur}")
                audio.micro_en_echec()
                if self._arret.wait(2):
                    return

    def _ouvrir(self, pa, index):
        """Flux du micro à 16 kHz si possible (Windows convertit), sinon à son propre taux."""
        import pyaudio
        infos = pa.get_device_info_by_index(index) if index is not None else pa.get_default_input_device_info()
        essais = [TAUX, int(infos.get("defaultSampleRate") or 48000)]
        derniere = None
        for taux in essais:
            for canaux in (1, 2):
                try:
                    flux = pa.open(format=pyaudio.paInt16, channels=canaux, rate=taux, input=True,
                                   input_device_index=index,
                                   frames_per_buffer=max(TRAME, int(TRAME * taux / TAUX)))
                    return flux, taux, canaux, audio.reparer_nom(infos.get("name", ""))
                except (OSError, ValueError) as erreur:
                    derniere = erreur
        raise OSError(f"micro impossible à ouvrir ({derniere})")

    def _lire_micro(self):
        import pyaudio
        pa = pyaudio.PyAudio()
        flux = None
        try:
            choisi = audio.entree()
            flux, self.taux, canaux, self.micro = self._ouvrir(pa, audio.index_micro())
            self.etat, self.erreur = "ecoute", None
            reechantillonner = Reechantillonneur(self.taux)
            bloc = max(TRAME, int(TRAME * self.taux / TAUX))
            tampon = np.zeros(0, dtype=np.float32)
            self._detecteur.reinitialiser()
            prochaine_verif = 0.0
            touche = None
            while not self._arret.is_set():
                maintenant = time.monotonic()
                if maintenant >= prochaine_verif:            # réglages relus 2 fois par seconde
                    prochaine_verif = maintenant + 0.5
                    if pause_ecoute.PAUSE.is_set() or audio.entree() != choisi:
                        self._ranger(self.decoupeur.vider())
                        return                                 # micro fermé (et rouvert si besoin)
                    reglage = reglages_ecoute()
                    self.decoupeur.regler(reglage["sensibilite"], reglage["fin_de_phrase"],
                                          reglage["duree_max"])
                    touche = code_touche(reglage["parler"])
                brut = flux.read(bloc, exception_on_overflow=False)
                donnees = np.frombuffer(brut, dtype=np.int16).astype(np.float32) / 32768.0
                if canaux == 2:
                    donnees = donnees.reshape(-1, 2).mean(axis=1)
                tampon = np.concatenate([tampon, reechantillonner(donnees)])
                appui = touche_enfoncee(touche) if touche else None
                while len(tampon) >= TRAME:
                    trame, tampon = tampon[:TRAME], tampon[TRAME:]
                    rms = float(np.sqrt(np.mean(trame * trame))) + 1e-9
                    self.niveau = 20 * math.log10(rms)
                    self._ranger(self.decoupeur.ajouter(trame, appui))
        finally:
            if flux is not None:
                try:
                    flux.stop_stream()
                    flux.close()
                except OSError:
                    pass
            pa.terminate()
            if self.etat == "ecoute":
                self.etat = "arret"
