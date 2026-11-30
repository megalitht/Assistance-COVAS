"""
Tests des mises à jour de l'application (module/mise_a_jour.py). Aucun accès à Internet :
GitHub est remplacé par de fausses réponses, les téléchargements par des fichiers en mémoire.

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_mise_a_jour -v
"""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DOSSIER_BACKEND)

from module import mise_a_jour as maj  # noqa: E402
from module.externe import reseau  # noqa: E402

DEBUT = maj.DEBUT_TELECHARGEMENT + "v2026.12.05.1430/"
LEGER = b"installateur leger" * 1000
COMPLET = b"installateur complet" * 500
MORCEAU = b"morceau bin" * 800


def empreinte(octets):
    return hashlib.sha256(octets).hexdigest()


def asset(nom, octets, digest=True):
    publie = nom.replace(" ", ".")                    # GitHub remplace les espaces par des points
    a = {"name": publie, "size": len(octets), "browser_download_url": DEBUT + publie}
    if digest:
        a["digest"] = "sha256:" + empreinte(octets)
    return a


def decrit(nom, octets):
    return {"nom": nom, "taille": len(octets), "sha256": empreinte(octets)}


class Base(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp(prefix="covas_test_maj_")
        self.addCleanup(shutil.rmtree, self.dossier, ignore_errors=True)
        for nom, valeur in (("CHEMIN_VERSION", os.path.join(self.dossier, "version.json")),
                            ("CHEMIN_CHOIX", os.path.join(self.dossier, "mise_a_jour.json")),
                            ("DOSSIER_TELECHARGEMENTS", os.path.join(self.dossier, "telechargements")),
                            ("DOSSIER_BACKEND", self.dossier)):
            patch = mock.patch.object(maj, nom, valeur)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(maj, "_edition", lambda: "rtx")
        patch.start()
        self.addCleanup(patch.stop)
        maj._offre.clear()
        maj.TELECHARGEMENT = maj.Telechargement()
        self.contenus = {}
        self.publication = None
        self.distante = None

    def installe(self, version="2026.11.29.2300", socle="abc"):
        with open(maj.CHEMIN_VERSION, "w", encoding="utf-8") as f:
            json.dump({"version": version, "socle": socle}, f)

    def publie(self, version="2026.12.05.1430", socle="abc", digest=True, sans_fichier_version=False):
        self.contenus = {"COVAS-mise-a-jour.exe": LEGER, "Installer COVAS RTX.exe": COMPLET,
                         "Installer COVAS RTX-1.bin": MORCEAU}
        self.distante = {
            "version": version, "socle": socle, "nouveautes": ["Le COVAS dit le nombre de sauts restants."],
            "legere": [decrit("COVAS-mise-a-jour.exe", LEGER)],
            "complete": {"rtx": [decrit("Installer COVAS RTX.exe", COMPLET),
                                 decrit("Installer COVAS RTX-1.bin", MORCEAU)]},
        }
        assets = [asset(n, o, digest) for n, o in self.contenus.items()]
        if not sans_fichier_version:
            assets.append(asset("covas-version.json", b"{}"))
        self.publication = {"tag_name": "v" + version, "assets": assets}

    def requete_json(self, url, delai=None, **_):
        if url == maj.URL_API:
            return 200, self.publication
        if url.endswith("covas-version.json"):
            return 200, self.distante
        raise AssertionError(url)

    def verifier(self, forcer=False):
        with mock.patch.object(reseau, "requete_json", self.requete_json):
            return maj.verifier(forcer)


class Versions(unittest.TestCase):
    def test_comparaison(self):
        self.assertTrue(maj.plus_recente("2026.12.05.1430", "2026.11.29.2300"))
        self.assertTrue(maj.plus_recente("2026.11.29.0900", "v2026.11.29"))   # même jour, plus précis
        self.assertFalse(maj.plus_recente("v2026.11.29", "2026.11.29.0900"))
        self.assertFalse(maj.plus_recente("2026.11.29.2300", "2026.11.29.2300"))
        self.assertTrue(maj.plus_recente("2026.11.29.1000", "2026.11.29.0959"))

    def test_lisible(self):
        self.assertEqual(maj.lisible("2026.12.05.1430"), "05/12/2026 14:30")
        self.assertEqual(maj.lisible("v2026.11.29"), "29/11/2026")


class Recherche(Base):
    def test_depuis_les_sources(self):
        self.assertEqual(self.verifier()["etat"], "sources")

    def test_a_jour(self):
        self.installe("2026.12.05.1430")
        self.publie("2026.12.05.1430")
        self.assertEqual(self.verifier()["etat"], "a_jour")

    def test_legere_si_meme_socle(self):
        self.installe()
        self.publie()
        offre = self.verifier()
        self.assertEqual((offre["etat"], offre["type"], offre["taille"]), ("disponible", "legere", len(LEGER)))
        self.assertEqual(offre["nouveautes"], ["Le COVAS dit le nombre de sauts restants."])
        self.assertEqual(offre["version_lisible"], "05/12/2026 14:30")
        self.assertFalse(offre["ignoree"])

    def test_complete_si_socle_change(self):
        self.installe(socle="ancien")
        self.publie()
        offre = self.verifier()
        self.assertEqual((offre["type"], offre["taille"]), ("complete", len(COMPLET) + len(MORCEAU)))
        # Noms d'origine gardés : l'installateur RTX retrouve ses morceaux .bin
        self.assertEqual([f["nom"] for f in maj._offre["fichiers"]],
                         ["Installer COVAS RTX.exe", "Installer COVAS RTX-1.bin"])

    def test_socle_vulkan(self):
        """La partie Vulkan (whisper-server, modèles GGML) ne compte que pour la version AMD : son arrivée
        n'impose pas l'installateur complet aux COVAS RTX/GTX, mais un AMD dont elle change le prend."""
        self.assertTrue(maj._meme_socle({"socle": "abc", "socle_vulkan": "v2"}, {"socle": "abc"}))
        with mock.patch.object(maj, "_edition", lambda: "amd"):
            self.assertFalse(maj._meme_socle({"socle": "abc", "socle_vulkan": "v2"},
                                             {"socle": "abc", "socle_vulkan": "v1"}))
            self.assertTrue(maj._meme_socle({"socle": "abc", "socle_vulkan": "v1"},
                                            {"socle": "abc", "socle_vulkan": "v1"}))
            self.assertFalse(maj._meme_socle({"socle": "abc", "socle_vulkan": "v1"},
                                             {"socle": "autre", "socle_vulkan": "v1"}))

    def test_page_si_fichier_manquant(self):
        self.installe(socle="ancien")
        self.publie()
        self.publication["assets"] = [a for a in self.publication["assets"] if not a["name"].endswith(".bin")]
        self.assertEqual(self.verifier()["type"], "page")

    def test_ancienne_publication_sans_fichier_de_version(self):
        self.installe("2026.11.28.1200")
        self.publie("2026.11.29", sans_fichier_version=True)
        offre = self.verifier()
        self.assertEqual((offre["etat"], offre["type"]), ("disponible", "page"))
        self.installe("2026.11.29.2300")
        self.assertEqual(self.verifier()["etat"], "a_jour")

    def test_taille_differente_refusee(self):
        self.installe()
        self.publie()
        self.distante["legere"][0]["taille"] += 1
        self.distante["complete"] = {}
        self.assertEqual(self.verifier()["type"], "page")

    def test_lien_hors_du_depot_refuse(self):
        self.installe()
        self.publie()
        for a in self.publication["assets"]:
            a["browser_download_url"] = a["browser_download_url"].replace("megalitht", "quelquun")
        self.assertEqual(self.verifier()["type"], "page")

    def test_empreinte_du_fichier_de_version_sans_celle_de_github(self):
        self.installe()
        self.publie(digest=False)
        self.verifier()
        self.assertEqual(maj._offre["fichiers"][0]["sha256"], empreinte(LEGER))

    def test_ignorer_cette_version(self):
        self.installe()
        self.publie()
        self.assertEqual(maj.ignorer("2026.12.05.1430"), {"ok": True})
        self.assertTrue(self.verifier()["ignoree"])
        self.assertFalse(self.verifier(forcer=True)["ignoree"])     # bouton « Rechercher »
        self.publie("2026.12.06.0900")
        self.assertFalse(self.verifier()["ignoree"])                 # une version encore plus récente

    def test_github_injoignable(self):
        self.installe()

        def panne(*_, **__):
            raise reseau.ErreurExterne("injoignable")
        with mock.patch.object(reseau, "requete_json", panne):
            self.assertEqual(maj.verifier()["etat"], "erreur")

    def test_vieux_telechargements_retires(self):
        self.installe("2026.12.05.1430")
        self.publie("2026.12.05.1430")
        for nom in ("2026.11.29.2300", "2026.12.05.1430", "2026.12.06.0900"):
            os.makedirs(os.path.join(maj.DOSSIER_TELECHARGEMENTS, nom))
        self.verifier()
        self.assertEqual(os.listdir(maj.DOSSIER_TELECHARGEMENTS), ["2026.12.06.0900"])


class FauxServeur:
    """urlopen de remplacement : sert self.contenus, gère Range, peut couper ou abîmer."""

    def __init__(self, contenus, coupure=None, abime=False):
        self.contenus, self.coupure, self.abime = contenus, coupure, abime
        self.plages = []

    def __call__(self, requete, timeout=None):
        nom = requete.full_url.rsplit("/", 1)[1]
        octets = next(o for n, o in self.contenus.items() if n.replace(" ", ".") == nom)
        if self.abime:
            octets = b"X" + octets[1:]
        debut = 0
        plage = requete.get_header("Range")
        self.plages.append(plage)
        if plage:
            debut = int(plage.split("=")[1].rstrip("-"))
        if self.coupure and not plage:
            octets = octets[:self.coupure]           # la connexion s'arrête en cours de route
        return _Reponse(octets[debut:], 206 if plage else 200)


class _Reponse(io.BytesIO):
    def __init__(self, octets, statut):
        super().__init__(octets)
        self.status = statut


class Telechargement(Base):
    def lancer(self, serveur):
        with mock.patch("urllib.request.urlopen", serveur):
            self.assertEqual(maj.TELECHARGEMENT.demarrer(), {"ok": True})
            maj.TELECHARGEMENT.attendre(10)
        return maj.TELECHARGEMENT.progression()

    def test_legere_puis_installation(self):
        self.installe()
        self.publie()
        self.verifier()
        etat = self.lancer(FauxServeur(self.contenus))
        self.assertEqual(etat["etat"], "pret", etat)
        self.assertEqual(etat["fait"], len(LEGER))
        lances = []
        self.assertEqual(maj.installer(lancer=lambda args, **o: lances.append(args)), {"ok": True})
        programme, *options = lances[0]
        self.assertTrue(programme.endswith("COVAS-mise-a-jour.exe"))
        self.assertIn("/ATTENDRE", options)
        self.assertIn("/RELANCER", options)
        self.assertNotIn("/PROCESSEUR", options)

    def test_complete_avec_morceaux(self):
        self.installe(socle="ancien")
        self.publie()
        self.verifier()
        etat = self.lancer(FauxServeur(self.contenus))
        self.assertEqual(etat["etat"], "pret", etat)
        dossier = os.path.dirname(maj.TELECHARGEMENT.chemins[0])
        self.assertEqual(sorted(os.listdir(dossier)), ["Installer COVAS RTX-1.bin", "Installer COVAS RTX.exe"])
        lances = []
        maj.installer(lancer=lambda args, **o: lances.append(args))
        self.assertTrue(lances[0][0].endswith("Installer COVAS RTX.exe"))
        self.assertIn("/PROCESSEUR", lances[0])        # pas de dossier nvidia dans l'installation

    def test_reprise_apres_coupure(self):
        self.installe()
        self.publie()
        self.verifier()
        etat = self.lancer(FauxServeur(self.contenus, coupure=5000))
        self.assertEqual(etat["etat"], "erreur")
        self.assertIn("reprendra", etat["message"])
        serveur = FauxServeur(self.contenus)
        etat = self.lancer(serveur)
        self.assertEqual(etat["etat"], "pret", etat)
        self.assertEqual(serveur.plages, ["bytes=5000-"])

    def test_fichier_abime_refuse(self):
        self.installe()
        self.publie()
        self.verifier()
        etat = self.lancer(FauxServeur(self.contenus, abime=True))
        self.assertEqual(etat["etat"], "erreur")
        self.assertIn("abîmé", etat["message"])
        self.assertEqual(maj.installer(lancer=lambda *a, **o: None)["erreur"],
                         "la mise à jour n'est pas encore téléchargée")

    def test_github_refuse(self):
        self.installe()
        self.publie()
        self.verifier()

        def refus(requete, timeout=None):
            raise urllib.error.HTTPError(requete.full_url, 404, "absent", {}, None)
        etat = self.lancer(refus)
        self.assertEqual(etat["etat"], "erreur")
        self.assertIn("HTTP 404", etat["message"])

    def test_page_ne_se_telecharge_pas(self):
        self.installe("2026.11.28.1200")
        self.publie("2026.11.29", sans_fichier_version=True)
        self.verifier()
        self.assertIn("erreur", maj.TELECHARGEMENT.demarrer())


if __name__ == "__main__":
    unittest.main()
