"""
whisper_vulkan.py — Reconnaissance vocale sur carte graphique AMD (ou Intel) : whisper.cpp en Vulkan.

faster-whisper (CTranslate2) ne sait utiliser que CUDA. Pour une carte AMD (RX 6600...), le COVAS
lance `whisper-server` (whisper.cpp compilé avec Vulkan) en arrière-plan, qui garde le modèle GGML
chargé sur la carte, et lui envoie chaque phrase en HTTP sur 127.0.0.1.

La classe ServeurVulkan imite la partie de faster_whisper.WhisperModel que le COVAS utilise
(transcribe -> (segments, infos)) : module/son/whisper.py s'en sert comme d'un modèle ordinaire.

Fichiers attendus dans module/modele_vocal_vulkan/ (distribution/preparer_vulkan.py les prépare) :
  whisper-server.exe (+ ses DLL)
  ggml-large-v3-turbo-q5_0.bin    grand modèle compressé (~0,6 Go)
  ggml-small-q5_1.bin             petit modèle, de secours
"""
import atexit
import io
import json
import logging
import os
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import wave
from dataclasses import dataclass

import numpy as np

from module.son import priorite

_log = logging.getLogger(__name__)

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOSSIER = os.path.join(DOSSIER_BACKEND, "module", "modele_vocal_vulkan")
SERVEUR = os.path.join(DOSSIER, "whisper-server.exe" if os.name == "nt" else "whisper-server")
GGML_GRAND = os.path.join(DOSSIER, "ggml-large-v3-turbo-q5_0.bin")
GGML_PETIT = os.path.join(DOSSIER, "ggml-small-q5_1.bin")
TAUX = 16000
DELAI_DEMARRAGE = 90        # s : chargement du modèle sur la carte (la première fois, compilation des shaders)
DELAI_PHRASE = 30           # s : une phrase qui dépasse ça est abandonnée


def serveur_present():
    return os.path.isfile(SERVEUR)


def modele_present(chemin):
    return os.path.isfile(chemin) and serveur_present()


@dataclass
class Segment:
    """Même forme que les segments de faster-whisper (transcrire() lit .text et .no_speech_prob)."""
    text: str
    no_speech_prob: float = 0.0


def wav_octets(audio):
    """Echantillons float32 (16 kHz, mono) -> fichier WAV 16 bits en mémoire."""
    pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2")
    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(TAUX)
        f.writeframes(pcm.tobytes())
    return tampon.getvalue()


def lire_wav(chemin):
    """Fichier WAV (prise du studio vocal, 16 bits, n'importe quel taux) -> float32 16 kHz mono."""
    with wave.open(chemin, "rb") as f:
        canaux, largeur, taux, nombre = f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()
        brut = f.readframes(nombre)
    if largeur != 2:
        raise ValueError(f"WAV {8 * largeur} bits non pris en charge : {chemin}")
    audio = np.frombuffer(brut, dtype="<i2").astype(np.float32) / 32768.0
    if canaux > 1:
        audio = audio.reshape(-1, canaux).mean(axis=1)
    if taux != TAUX and len(audio):
        cible = max(1, round(len(audio) * TAUX / taux))
        audio = np.interp(np.linspace(0, len(audio) - 1, cible), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def multipart(champs, fichier):
    """Corps multipart/form-data : (octets, en-tête Content-Type). `fichier` : (nom, octets)."""
    frontiere = uuid.uuid4().hex
    morceaux = []
    for nom, valeur in champs.items():
        morceaux.append(f'--{frontiere}\r\nContent-Disposition: form-data; name="{nom}"\r\n\r\n{valeur}\r\n'.encode())
    nom_fichier, contenu = fichier
    morceaux.append(f'--{frontiere}\r\nContent-Disposition: form-data; name="file"; filename="{nom_fichier}"\r\n'
                    f'Content-Type: audio/wav\r\n\r\n'.encode() + contenu + b"\r\n")
    morceaux.append(f"--{frontiere}--\r\n".encode())
    return b"".join(morceaux), f"multipart/form-data; boundary={frontiere}"


def _port_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServeurVulkan:
    """whisper-server lancé pour toute la durée de l'application, arrêté à sa fermeture."""

    def __init__(self, modele, fils=4, carte=None, executable=None, priorite=False):
        self.modele = modele
        self.fils = fils
        self.carte = carte              # numéro de la carte Vulkan (None : celle par défaut)
        self.executable = executable or SERVEUR
        self.priorite = priorite        # passer devant le jeu (carte et processeur), voir module/son/priorite.py
        self.etat_priorite = None
        self.port = None
        self.processus = None
        self._journal = None

    # -- démarrage ---------------------------------------------------------------------------
    def commande(self, port):
        return [self.executable, "-m", self.modele, "--host", "127.0.0.1", "--port", str(port),
                "-l", "fr", "-t", str(self.fils)]

    def demarrer(self, delai=DELAI_DEMARRAGE):
        if not os.path.isfile(self.executable):
            raise FileNotFoundError(f"whisper-server introuvable : {self.executable}")
        if not os.path.isfile(self.modele):
            raise FileNotFoundError(f"modèle GGML introuvable : {self.modele}")
        self.port = _port_libre()
        env = dict(os.environ)
        if self.carte is not None:
            env["GGML_VK_VISIBLE_DEVICES"] = str(self.carte)
        self._journal = tempfile.TemporaryFile()
        drapeaux = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if self.priorite and os.name == "nt":
            drapeaux |= priorite.ABOVE_NORMAL_PRIORITY_CLASS
        self.processus = subprocess.Popen(
            self.commande(self.port), cwd=os.path.dirname(self.executable) or None, env=env,
            stdout=self._journal, stderr=subprocess.STDOUT, creationflags=drapeaux)
        atexit.register(self.fermer)
        poignee = getattr(self.processus, "_handle", None)        # Windows : poignée du processus
        if self.priorite and poignee is not None:
            self.etat_priorite = priorite.priorite_gpu(int(poignee))
        fin = time.monotonic() + delai
        while time.monotonic() < fin:
            if self.processus.poll() is not None:
                raise RuntimeError(f"whisper-server s'est arrêté (code {self.processus.returncode}) : "
                                   f"{self._fin_du_journal()}")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=1).close()
                return self
            except urllib.error.HTTPError:          # une réponse, même une erreur : le serveur écoute
                return self
            except (urllib.error.URLError, OSError):
                time.sleep(0.25)
        fin_du_journal = self._fin_du_journal()          # avant fermer(), qui ferme aussi le journal
        self.fermer()
        raise TimeoutError(f"whisper-server n'a pas démarré en {delai} s : {fin_du_journal}")

    def _fin_du_journal(self):
        try:
            self._journal.seek(0)
            return self._journal.read().decode("utf-8", "replace")[-300:].strip()
        except (OSError, ValueError, AttributeError):
            return ""

    # -- transcription -----------------------------------------------------------------------
    def transcribe(self, audio, language="fr", beam_size=5, initial_prompt=None, temperature=0.0, **_ignores):
        """Comme WhisperModel.transcribe : audio = échantillons float32 16 kHz ou chemin d'un WAV.
        Les options propres à faster-whisper (vad_filter, max_new_tokens...) sont ignorées."""
        if isinstance(audio, (str, os.PathLike)):
            audio = lire_wav(os.fspath(audio))
        champs = {"language": language, "response_format": "json", "temperature": temperature,
                  "beam_size": beam_size, "no_timestamps": "true"}
        if initial_prompt:
            champs["prompt"] = initial_prompt
        texte = self._envoyer(champs, wav_octets(audio))
        return [Segment(texte)] if texte else [], None

    def _envoyer(self, champs, wav):
        corps, type_contenu = multipart(champs, ("phrase.wav", wav))
        requete = urllib.request.Request(f"http://127.0.0.1:{self.port}/inference", data=corps,
                                         headers={"Content-Type": type_contenu})
        with urllib.request.urlopen(requete, timeout=DELAI_PHRASE) as reponse:
            donnees = json.loads(reponse.read().decode("utf-8"))
        if donnees.get("error"):
            raise RuntimeError(f"whisper-server : {donnees['error']}")
        return (donnees.get("text") or "").strip()

    # -- arrêt -------------------------------------------------------------------------------
    def fermer(self):
        processus, self.processus = self.processus, None
        if processus is not None and processus.poll() is None:
            processus.terminate()
            try:
                processus.wait(timeout=5)
            except subprocess.TimeoutExpired:
                processus.kill()
        if self._journal is not None:
            try:
                self._journal.close()
            except OSError:
                pass
            self._journal = None
