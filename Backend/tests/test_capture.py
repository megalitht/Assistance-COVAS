"""
Tests de l'écoute continue (module/son/capture.py) et du choix du modèle vocal (module/son/whisper.py).

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_capture -v

Aucun vrai micro : PyAudio est remplacé par un faux flux. Aucun modèle n'est chargé : le détecteur
de voix est remplacé par un seuil d'énergie (le vrai Silero est essayé à part, sur des prises).
"""
import os
import sys
import threading
import time
import types
import unittest
from unittest import mock

import numpy as np

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DOSSIER_BACKEND)

from module import edition  # noqa: E402
from module.son import capture, whisper  # noqa: E402
from module.son import ecoute as pause_ecoute  # noqa: E402

TAUX = capture.TAUX


def detecteur_energie(trame):
    """Faux Silero : « voix » dès que la trame est assez forte."""
    return 0.95 if np.sqrt(np.mean(trame * trame)) > 0.02 else 0.02


detecteur_energie.reinitialiser = lambda: None


def voix(duree, amplitude=0.2, frequence=220):
    t = np.arange(int(duree * TAUX)) / TAUX
    return (amplitude * np.sin(2 * np.pi * frequence * t)).astype(np.float32)


def silence(duree):
    return np.zeros(int(duree * TAUX), dtype=np.float32)


def decouper(signal, **options):
    temps = [0.0]
    dec = capture.Decoupeur(detecteur_energie, horloge=lambda: temps[0], **options)
    phrases = []
    signal = signal[: len(signal) // capture.TRAME * capture.TRAME]
    for i in range(0, len(signal), capture.TRAME):
        temps[0] = (i + capture.TRAME) / TAUX
        phrase = dec.ajouter(signal[i:i + capture.TRAME])
        if phrase:
            phrases.append(phrase)
    return phrases


class Decoupage(unittest.TestCase):
    def test_deux_phrases_separees_par_un_silence(self):
        signal = np.concatenate([silence(1), voix(1.2), silence(1), voix(0.8), silence(1)])
        phrases = decouper(signal, fin_de_phrase=0.6)
        self.assertEqual(len(phrases), 2)
        self.assertAlmostEqual(phrases[0].fin_voix, 2.2, delta=0.05)          # sans le silence attendu
        self.assertAlmostEqual(phrases[0].fin - phrases[0].fin_voix, 0.6, delta=0.05)
        self.assertAlmostEqual(phrases[0].duree, 1.2 + capture.AVANT + 0.1, delta=0.15)

    def test_debut_garde_avant_la_voix(self):
        # La première syllabe n'est pas mangée : la phrase commence AVANT la voix détectée
        phrases = decouper(np.concatenate([silence(1), voix(1), silence(1)]))
        self.assertLessEqual(phrases[0].debut, 1.0 - capture.AVANT + 0.05)
        self.assertTrue(np.allclose(phrases[0].audio[:int(0.3 * TAUX)], 0, atol=1e-6))   # silence d'avant

    def test_clic_trop_court_ignore(self):
        self.assertEqual(decouper(np.concatenate([silence(1), voix(0.1), silence(1)])), [])

    def test_courte_pause_ne_coupe_pas(self):
        signal = np.concatenate([silence(1), voix(0.7), silence(0.3), voix(0.7), silence(1)])
        self.assertEqual(len(decouper(signal, fin_de_phrase=0.6)), 1)

    def test_duree_max(self):
        phrases = decouper(np.concatenate([voix(5), silence(1)]), duree_max=2)
        self.assertGreaterEqual(len(phrases), 2)
        self.assertLessEqual(phrases[0].duree, 2.05)

    def test_appuyer_pour_parler(self):
        temps = [0.0]
        dec = capture.Decoupeur(detecteur_energie, horloge=lambda: temps[0])
        signal = np.concatenate([voix(0.6), voix(1.0), voix(0.5)])      # on parle tout le temps
        phrases, i = [], 0
        for debut in range(0, len(signal) - capture.TRAME, capture.TRAME):
            temps[0] = debut / TAUX
            appui = 0.6 <= temps[0] < 1.6                                # touche enfoncée 1 s
            phrase = dec.ajouter(signal[debut:debut + capture.TRAME], appui)
            if phrase:
                phrases.append(phrase)
        self.assertEqual(len(phrases), 1)
        self.assertTrue(phrases[0].appel)
        self.assertAlmostEqual(phrases[0].duree, 1.0 + capture.AVANT, delta=0.1)

    def test_mise_a_niveau_d_un_micro_faible(self):
        son, crete = capture.mettre_a_niveau(voix(1, amplitude=0.05))
        self.assertAlmostEqual(crete, 0.05, delta=0.001)
        self.assertAlmostEqual(float(np.max(np.abs(son))), capture.NIVEAU_CIBLE, delta=0.01)
        bruit, _ = capture.mettre_a_niveau(voix(1, amplitude=0.001))
        self.assertLessEqual(float(np.max(np.abs(bruit))), 0.001 * capture.GAIN_MAX + 1e-6)


class Reechantillonnage(unittest.TestCase):
    def test_48k_vers_16k(self):
        taux = 48000
        t = np.arange(taux) / taux
        signal = np.sin(2 * np.pi * 440 * t).astype(np.float32)
        r = capture.Reechantillonneur(taux)
        sortie = np.concatenate([r(signal[i:i + 1536]) for i in range(0, len(signal), 1536)])
        self.assertAlmostEqual(len(sortie), TAUX, delta=3)
        spectre = np.abs(np.fft.rfft(sortie[1000:15000]))
        frequence = np.argmax(spectre) * TAUX / len(sortie[1000:15000])
        self.assertAlmostEqual(frequence, 440, delta=3)

    def test_44100_par_blocs_irreguliers(self):
        r = capture.Reechantillonneur(44100)
        total = sum(len(r(np.zeros(n, np.float32))) for n in (1411, 700, 2000, 1, 3000))
        self.assertAlmostEqual(total, (1411 + 700 + 2000 + 1 + 3000) * TAUX / 44100, delta=2)

    def test_16k_inchange(self):
        bloc = voix(0.1)
        self.assertIs(capture.Reechantillonneur(16000)(bloc), bloc)


class Touche(unittest.TestCase):
    def test_noms(self):
        self.assertEqual(capture.code_touche("F12"), 0x7B)
        self.assertEqual(capture.code_touche("souris4"), 0x05)
        self.assertEqual(capture.code_touche("Ctrl droit"), 0xA3)
        self.assertEqual(capture.code_touche("verr.num"), 0x90)
        self.assertIsNone(capture.code_touche(""))
        self.assertIsNone(capture.code_touche("touche inconnue"))


class FauxFlux:
    """Micro simulé : rend le signal par blocs, en int16, au taux et aux canaux demandés."""

    temps_reel = False          # True : rend l'audio au rythme d'un vrai micro (essais de bout en bout)

    def __init__(self, signal, taux, canaux):
        brut = signal if canaux == 1 else np.repeat(signal, 2)
        self.donnees = (np.clip(brut, -1, 1) * 32767).astype(np.int16).tobytes()
        self.pos, self.canaux, self.ferme, self.taux = 0, canaux, False, taux

    def read(self, n, exception_on_overflow=True):
        if self.temps_reel:
            time.sleep(n / self.taux)
        taille = n * 2 * self.canaux
        morceau = self.donnees[self.pos:self.pos + taille]
        self.pos += taille
        if len(morceau) < taille:
            time.sleep(0.01)
            morceau += bytes(taille - len(morceau))
        return morceau

    def stop_stream(self):
        pass

    def close(self):
        self.ferme = True


class FauxPyAudio:
    paInt16 = 8
    flux = []

    def __init__(self, signal, taux_accepte):
        self.signal, self.taux_accepte = signal, taux_accepte

    def __call__(self):
        return self

    def get_default_input_device_info(self):
        return {"name": "Micro de test", "defaultSampleRate": 48000}

    def get_device_info_by_index(self, index):
        return self.get_default_input_device_info()

    def open(self, format, channels, rate, input, input_device_index, frames_per_buffer):
        if rate != self.taux_accepte or channels != 2:
            raise OSError("format refusé")
        signal = self.signal
        if rate != TAUX:                     # le micro « enregistre » à son propre taux
            x = np.arange(int(len(signal) * rate / TAUX)) * TAUX / rate
            signal = np.interp(x, np.arange(len(signal)), signal).astype(np.float32)
        flux = FauxFlux(signal, rate, channels)
        FauxPyAudio.flux.append(flux)
        return flux

    def terminate(self):
        pass


class EcouteSimulee(unittest.TestCase):
    def setUp(self):
        pause_ecoute.PAUSE.clear()
        FauxPyAudio.flux = []

    def tearDown(self):
        pause_ecoute.PAUSE.clear()

    def test_micro_48k_stereo(self):
        signal = np.concatenate([silence(0.5), voix(1.0), silence(1.0), voix(0.8), silence(1.5)])
        faux = FauxPyAudio(signal, 48000)
        module_pyaudio = types.SimpleNamespace(PyAudio=faux, paInt16=8)
        with mock.patch.dict(sys.modules, {"pyaudio": module_pyaudio}), \
                mock.patch.object(capture.audio, "entree", return_value=None), \
                mock.patch.object(capture.audio, "index_micro", return_value=None):
            ecoute = capture.Ecoute(detecteur=detecteur_energie)
            ecoute.demarrer()
            try:
                premiere = ecoute.phrase(5)
                seconde = ecoute.phrase(5)
            finally:
                ecoute.arreter()
        self.assertIsNotNone(premiere)
        self.assertIsNotNone(seconde)
        self.assertEqual(ecoute.taux, 48000)
        self.assertEqual(ecoute.micro, "Micro de test")
        self.assertAlmostEqual(premiere.duree, 1.0 + capture.AVANT + 0.1, delta=0.2)

    def test_pause_ferme_le_micro(self):
        faux = FauxPyAudio(silence(30), 16000)
        module_pyaudio = types.SimpleNamespace(PyAudio=faux, paInt16=8)
        with mock.patch.dict(sys.modules, {"pyaudio": module_pyaudio}), \
                mock.patch.object(capture.audio, "entree", return_value=None), \
                mock.patch.object(capture.audio, "index_micro", return_value=None):
            ecoute = capture.Ecoute(detecteur=detecteur_energie)
            ecoute.demarrer()
            try:
                time.sleep(0.3)
                self.assertEqual(ecoute.etat, "ecoute")
                pause_ecoute.PAUSE.set()
                time.sleep(1.0)
                self.assertEqual(ecoute.etat, "pause")
                self.assertTrue(FauxPyAudio.flux[0].ferme)
            finally:
                ecoute.arreter()


# =====================================================================
#  CHOIX DU MODÈLE VOCAL
# =====================================================================
TOUS = {"float32", "int8", "int8_float32", "float16", "int8_float16", "bfloat16", "int8_bfloat16"}
PASCAL = {"float32", "int8", "int8_float32"}


def resume(liste):
    return [(os.path.basename(c.modele), c.device, c.calcul) for c in liste]


class ChoixDuModele(unittest.TestCase):
    G, P = os.path.basename(whisper.MODELE_GRAND), os.path.basename(whisper.MODELE_PETIT)

    def test_rtx(self):
        cartes = [whisper.Carte(0, "NVIDIA GeForce RTX 4070 Ti SUPER", (8, 9), 16376)]
        self.assertEqual(resume(whisper.candidats("auto", cartes, {0: TOUS})),
                         [(self.G, "cuda", "float16"), (self.G, "cuda", "int8_float16"),
                          (self.P, "cuda", "int8"), (self.P, "cpu", "int8")])

    def test_gtx_1650_pas_de_float16_pur(self):
        # Mesuré : grand modèle en float16 = 7,3 s par phrase sur une GTX 1650
        cartes = [whisper.Carte(0, "NVIDIA GeForce GTX 1650", (7, 5), 4096)]
        liste = resume(whisper.candidats("auto", cartes, {0: TOUS}))
        self.assertNotIn((self.G, "cuda", "float16"), liste)
        self.assertEqual(liste[0], (self.G, "cuda", "int8_float16"))
        self.assertEqual(liste[-1][1], "cpu")

    def test_gtx_1060(self):
        cartes = [whisper.Carte(0, "NVIDIA GeForce GTX 1060 6GB", (6, 1), 6144)]
        self.assertEqual(resume(whisper.candidats("auto", cartes, {0: PASCAL})),
                         [(self.G, "cuda", "int8"), (self.P, "cuda", "int8"), (self.P, "cpu", "int8")])

    def test_gtx_970_va_sur_le_processeur(self):
        cartes = [whisper.Carte(0, "NVIDIA GeForce GTX 970", (5, 2), 4096)]
        liste = whisper.candidats("auto", cartes, {0: {"float32"}})
        self.assertEqual(resume(liste), [(self.P, "cpu", "int8")])
        self.assertIn("trop ancienne", liste[0].raison)
        self.assertEqual(liste[0].faisceau, whisper.FAISCEAU_PROCESSEUR)

    def test_sans_carte(self):
        self.assertEqual(resume(whisper.candidats("auto", [], {})), [(self.P, "cpu", "int8")])

    def test_profil_processeur_force(self):
        cartes = [whisper.Carte(0, "NVIDIA GeForce RTX 3080", (8, 6), 10240)]
        self.assertEqual(resume(whisper.candidats("processeur", cartes, {0: TOUS})), [(self.P, "cpu", "int8")])

    def test_edition_gtx_sans_grand_modele(self):
        cartes = [whisper.Carte(0, "NVIDIA GeForce GTX 1650", (7, 5), 4096)]
        self.assertEqual(resume(whisper.candidats("auto", cartes, {0: TOUS}, grand_present=False)),
                         [(self.P, "cuda", "int8"), (self.P, "cpu", "int8")])

    def test_plusieurs_cartes_la_plus_puissante(self):
        cartes = [whisper.Carte(0, "NVIDIA GeForce GTX 1650", (7, 5), 4096),
                  whisper.Carte(1, "NVIDIA GeForce RTX 4070", (8, 9), 12282)]
        self.assertEqual(whisper.candidats("auto", cartes, {0: TOUS, 1: TOUS})[0].index, 1)
        self.assertEqual(whisper.candidats("auto", cartes, {0: TOUS, 1: TOUS}, index_force=0)[0].index, 0)

    def test_assez_rapide(self):
        rtx, petit = whisper.candidats("auto", [whisper.Carte(0, "RTX", (8, 9), 16000)], {0: TOUS})[0::2]
        self.assertTrue(whisper.assez_rapide(rtx, 0.09))           # RTX 4070 Ti mesurée
        self.assertFalse(whisper.assez_rapide(rtx, 1.7))           # GTX 1650 mesurée
        self.assertTrue(whisper.assez_rapide(petit, 0.39))

    def test_nvidia_smi(self):
        cartes = whisper.lire_nvidia_smi("0, NVIDIA GeForce RTX 4070 Ti SUPER, 8.9, 16376\n"
                                         "1, NVIDIA GeForce GTX 970, 5.2, 4096\n[N/A]\n")
        self.assertEqual(cartes[1], whisper.Carte(1, "NVIDIA GeForce GTX 970", (5, 2), 4096))

    def test_hallucinations(self):
        self.assertTrue(whisper.est_hallucination("Sous-titres réalisés par la communauté d'Amara.org"))
        self.assertFalse(whisper.est_hallucination("Covas, sors le train"))


class Edition(unittest.TestCase):
    def tearDown(self):
        edition.oublier()

    def test_sans_fichier(self):
        with mock.patch.object(edition, "CHEMIN", os.path.join(DOSSIER_BACKEND, "absent.json")):
            edition.oublier()
            self.assertEqual(edition.nom(), "complete")
            self.assertTrue(edition.reconnaissance_vocale())

    def test_alertes(self):
        with mock.patch("builtins.open", mock.mock_open(read_data='{"edition": "alertes"}')):
            edition.oublier()
            self.assertEqual(edition.nom(), "alertes")
            self.assertFalse(edition.reconnaissance_vocale())


if __name__ == "__main__":
    unittest.main()
