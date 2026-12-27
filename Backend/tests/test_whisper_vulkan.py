"""
Tests du moteur whisper.cpp / Vulkan pour cartes AMD (module/son/whisper_vulkan.py et son choix dans whisper.py).

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_whisper_vulkan -v

Aucune carte graphique ni whisper-server : un faux serveur HTTP répond comme /inference.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import wave
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from module.son import whisper, whisper_vulkan  # noqa: E402

RX6600 = [whisper.Carte(0, "AMD Radeon RX 6600")]


class FauxServeur(BaseHTTPRequestHandler):
    recu = []

    def do_POST(self):
        corps = self.rfile.read(int(self.headers["Content-Length"]))
        FauxServeur.recu.append((self.path, self.headers["Content-Type"], corps))
        reponse = json.dumps({"text": " sors le train "}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(reponse)))
        self.end_headers()
        self.wfile.write(reponse)

    def log_message(self, *args):
        pass


class TestChoixAmd(unittest.TestCase):
    def tous(self, **kw):
        return whisper.candidats("auto", cartes_amd=RX6600, vulkan_grand=True, vulkan_petit=True, **kw)

    def test_rx6600_grand_puis_petit_puis_processeur(self):
        liste = self.tous()
        self.assertEqual([(c.profil, c.device, os.path.basename(c.modele)) for c in liste],
                         [("amd", "vulkan", "ggml-large-v3-turbo-q5_0.bin"),
                          ("amd", "vulkan", "ggml-small-q5_1.bin"),
                          ("processeur", "cpu", os.path.basename(whisper.MODELE_PETIT))])
        self.assertEqual(liste[0].carte, "AMD Radeon RX 6600")
        self.assertIn("Vulkan", liste[0].resume() + liste[0].raison)

    def test_nvidia_prioritaire_sur_amd(self):
        nv = [whisper.Carte(0, "NVIDIA GeForce RTX 3070", (8, 6), 8192)]
        tous = {"float16", "int8", "int8_float16", "float32"}
        self.assertEqual(self.tous(cartes=nv, types_cuda={0: tous})[0].device, "cuda")

    def test_amd_sans_fichiers_vulkan_reste_sur_processeur(self):
        liste = whisper.candidats("auto", cartes_amd=RX6600)
        self.assertEqual([c.device for c in liste], ["cpu"])
        self.assertIn("preparer_vulkan", liste[0].raison)

    def test_profil_processeur_force(self):
        self.assertEqual([c.device for c in whisper.candidats("processeur", cartes_amd=RX6600,
                                                              vulkan_grand=True)], ["cpu"])

    def test_profil_amd_ignore_nvidia(self):
        nv = [whisper.Carte(0, "NVIDIA GeForce RTX 3070", (8, 6), 8192)]
        liste = whisper.candidats("amd", nv, {0: {"float16"}}, cartes_amd=RX6600, vulkan_grand=True)
        self.assertEqual(liste[0].device, "vulkan")

    def test_sans_carte(self):
        self.assertEqual([c.device for c in whisper.candidats("auto")], ["cpu"])

    def test_limites_de_vitesse(self):
        grand, petit = self.tous()[:2]
        self.assertTrue(whisper.assez_rapide(grand, 0.3))
        self.assertFalse(whisper.assez_rapide(grand, 0.8))
        self.assertTrue(whisper.assez_rapide(petit, 0.8))

    def test_lecture_des_noms_windows(self):
        cartes = whisper.lire_cartes_amd("Microsoft Basic Display Adapter\nAMD Radeon RX 6600\n"
                                         "AMD Radeon(TM) Graphics\n\n")
        self.assertEqual([c.nom for c in cartes], ["AMD Radeon RX 6600", "AMD Radeon(TM) Graphics"])
        self.assertEqual(whisper.lire_cartes_amd("NVIDIA GeForce RTX 3070\nIntel(R) UHD Graphics"), [])

    def test_ryzen_integre_ne_prend_pas_la_place_de_la_rx(self):
        """Ryzen + RX 6600 : Windows peut lister l'intégré en premier. Aucune carte n'est imposée à
        whisper.cpp (index -1, il prend la carte dédiée) et c'est la RX qui est nommée."""
        cartes = whisper.lire_cartes_amd("AMD Radeon(TM) Graphics\nAMD Radeon RX 6600\n")
        choix = whisper.candidats("auto", cartes_amd=cartes, vulkan_grand=True)[0]
        self.assertEqual((choix.index, choix.carte), (-1, "AMD Radeon RX 6600"))

    def test_carte_imposee(self):
        choix = whisper.candidats("auto", cartes_amd=RX6600, index_force=1, vulkan_grand=True)[0]
        self.assertEqual((choix.index, choix.carte), (1, "carte Vulkan n° 1"))

    def test_integree_ou_dediee(self):
        for nom in ("AMD Radeon(TM) Graphics", "AMD Radeon 780M Graphics", "AMD Radeon(TM) Vega 8 Graphics"):
            self.assertTrue(whisper.integree(nom), nom)
        for nom in ("AMD Radeon RX 6600", "Radeon (TM) RX 480 Graphics", "AMD Radeon Pro W6800",
                    "AMD Radeon RX 7900 XTX"):
            self.assertFalse(whisper.integree(nom), nom)

    def test_serveur_sans_carte_imposee_ne_fixe_pas_la_variable(self):
        """index -1 -> ServeurVulkan(carte=None) : GGML_VK_VISIBLE_DEVICES n'est pas posée."""
        vus = {}

        class Faux:
            def __init__(self, modele, fils, carte):
                vus["carte"] = carte

            def demarrer(self):
                raise RuntimeError("pas de vrai serveur dans les tests")

            def fermer(self):
                pass

        choix = whisper.candidats("auto", cartes_amd=RX6600, vulkan_grand=True)[0]
        with mock.patch.object(whisper.whisper_vulkan, "ServeurVulkan", Faux):
            with self.assertRaises(RuntimeError):
                whisper._creer(choix)
        self.assertIsNone(vus["carte"])


class TestEditionAmd(unittest.TestCase):
    def test_edition_amd_connue(self):
        from module import edition
        self.assertTrue(edition.EDITIONS["amd"]["voix"])
        self.assertEqual(edition.EDITIONS["amd"]["nom"], "COVAS AMD")


class TestServeurVulkan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = HTTPServer(("127.0.0.1", 0), FauxServeur)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()

    def setUp(self):
        FauxServeur.recu.clear()
        self.serveur = whisper_vulkan.ServeurVulkan("modele.bin")
        self.serveur.port = self.http.server_port

    def test_transcribe_envoie_un_wav_et_lit_le_texte(self):
        segments, _ = self.serveur.transcribe(np.zeros(16000, np.float32), language="fr", beam_size=5,
                                              initial_prompt="Covas", vad_filter=False, max_new_tokens=8)
        self.assertEqual([(s.text, s.no_speech_prob) for s in segments], [("sors le train", 0.0)])
        chemin, type_contenu, corps = FauxServeur.recu[0]
        self.assertEqual(chemin, "/inference")
        self.assertTrue(type_contenu.startswith("multipart/form-data; boundary="))
        for morceau in (b'name="language"\r\n\r\nfr', b'name="beam_size"\r\n\r\n5',
                        b'name="prompt"\r\n\r\nCovas', b"RIFF"):
            self.assertIn(morceau, corps)

    def test_fichier_wav_reechantillonne(self):
        with tempfile.TemporaryDirectory() as dossier:
            chemin = os.path.join(dossier, "prise.wav")
            with wave.open(chemin, "wb") as f:
                f.setnchannels(2)
                f.setsampwidth(2)
                f.setframerate(48000)
                f.writeframes(np.zeros(48000 * 2, "<i2").tobytes())
            self.assertEqual(len(whisper_vulkan.lire_wav(chemin)), 16000)
            segments, _ = self.serveur.transcribe(chemin, language="fr")
        self.assertEqual(segments[0].text, "sors le train")

    def test_wav_octets(self):
        with wave.open(__import__("io").BytesIO(whisper_vulkan.wav_octets(np.array([0, 1.5, -2], np.float32)))) as f:
            self.assertEqual((f.getframerate(), f.getnchannels(), f.getsampwidth()), (16000, 1, 2))
            self.assertEqual(np.frombuffer(f.readframes(3), "<i2").tolist(), [0, 32767, -32767])

    def test_commande_et_fichiers_absents(self):
        commande = self.serveur.commande(8123)
        self.assertEqual(commande[commande.index("-m") + 1], "modele.bin")
        self.assertEqual(commande[commande.index("--port") + 1], "8123")
        with self.assertRaises(FileNotFoundError):
            self.serveur.demarrer()

    def test_demarrage_trop_long_dit_pourquoi(self):
        """Le message garde la fin du journal de whisper-server (lue avant de fermer le journal)."""
        with tempfile.TemporaryDirectory() as dossier:
            faux = os.path.join(dossier, "faux")
            with open(faux, "w") as f:
                f.write("x")
            serveur = whisper_vulkan.ServeurVulkan(faux)
            serveur.executable = faux

            def lancer(commande, stdout=None, **_options):
                stdout.write(b"ggml_vulkan: aucune carte")
                return mock.Mock(poll=lambda: None, _handle=None)
            with mock.patch.object(whisper_vulkan.subprocess, "Popen", lancer):
                with self.assertRaisesRegex(TimeoutError, "aucune carte"):
                    serveur.demarrer(delai=0)

    def test_texte_vide_donne_aucun_segment(self):
        self.serveur._envoyer = lambda champs, wav: ""
        self.assertEqual(self.serveur.transcribe(np.zeros(160, np.float32))[0], [])

    def test_transcrire_de_whisper_utilise_le_serveur(self):
        modele = whisper.Modele(self.serveur, whisper_vulkan_choix())
        texte, _ = whisper.transcrire(modele, np.zeros(16000, np.float32))
        self.assertEqual(texte, "sors le train")


def whisper_vulkan_choix():
    return whisper.candidats("amd", cartes_amd=RX6600, vulkan_grand=True)[0]


if __name__ == "__main__":
    unittest.main()
