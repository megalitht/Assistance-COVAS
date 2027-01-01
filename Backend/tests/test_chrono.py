"""
Temps de réaction (module/chrono.py) : étapes imbriquées, files, fils, programmes, fichier.

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_chrono -v
"""
import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from module import chrono  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.addCleanup(self.dossier.cleanup)
        for cible, valeur in (("CHEMIN", os.path.join(self.dossier.name, "temps.json")),
                              ("_fichier", {"lu": False, "ecrit": -1e9})):
            remplacement = mock.patch.object(chrono, cible, valeur)
            remplacement.start()
            self.addCleanup(remplacement.stop)
        chrono._mesures.clear()
        self.addCleanup(chrono._mesures.clear)
        chrono._courante.set((None, None))

    def mesures(self):
        return chrono.lire()["mesures"]

    def noms(self, mesure):
        return [e[0] for e in mesure["etapes"]]


class Etapes(Base):
    def test_imbrication_et_reaction(self):
        with chrono.mesurer("voix", "train", debut=chrono.horloge() - 1):
            with chrono.etape("Commande", "commande"):
                with chrono.etape("Touche", "touche"):
                    chrono.effet("touche")
                chrono.effet("son")
        m, = self.mesures()
        self.assertEqual([(e[0], e[2]) for e in m["etapes"]], [("Commande", None), ("Touche", 0)])
        self.assertAlmostEqual(m["reaction"], 1000, delta=200)
        self.assertEqual(m["reaction"], m["touche"])
        self.assertLessEqual(m["touche"], m["son"])
        self.assertTrue(all(0 <= e[3] <= e[4] <= m["duree"] for e in m["etapes"]))

    def test_sans_effet_rien_n_est_garde(self):
        with chrono.mesurer("voix"):
            with chrono.etape("Transcription"):
                pass
        self.assertEqual(self.mesures(), [])

    def test_sans_mesure_rien_ne_casse(self):
        with chrono.etape("Seule"):
            chrono.effet("touche")
            chrono.ajouter("Passée", "attente", 0)
            chrono.nommer("x")
            chrono.suspendre()()
        chrono.terminer()
        self.assertEqual(self.mesures(), [])

    def test_nombre_d_etapes_limite(self):
        with chrono.mesurer("bouton", "x"):
            chrono.effet("touche")
            for _ in range(chrono.ETAPES_MAX + 50):
                with chrono.etape("Touche"):
                    pass
        self.assertEqual(len(self.mesures()[0]["etapes"]), chrono.ETAPES_MAX)

    def test_erreur_dans_une_etape(self):
        with self.assertRaises(ValueError), chrono.mesurer("bouton", "x"):
            chrono.effet("touche")
            with chrono.etape("Casse"):
                raise ValueError
        self.assertEqual(self.noms(self.mesures()[0]), ["Casse"])
        self.assertEqual(chrono._ouverte(), (None, None))


class Files(Base):
    def test_la_mesure_traverse_la_file_et_les_fils(self):
        def touche():
            with chrono.etape("Touche", "touche"):
                chrono.effet("touche")

        async def scenario():
            file = chrono.FileSuivie()

            async def lecteur():
                while True:
                    await file.get()
                    with file.suivre("Attente"), chrono.etape("Commande"):
                        await asyncio.to_thread(touche)
                    file.task_done()

            await file.put("sans mesure")
            with chrono.mesurer("bouton", "a"):
                await file.put("a")
            with chrono.mesurer("bouton", "b"):
                await file.put("b")
            time.sleep(0.01)
            tache = asyncio.create_task(lecteur())
            await file.join()
            tache.cancel()

        asyncio.run(scenario())
        a, b = self.mesures()
        self.assertEqual((a["action"], b["action"]), ("a", "b"))
        for m in (a, b):
            self.assertEqual(self.noms(m), ["Attente", "Commande", "Touche"])
            self.assertEqual(m["etapes"][2][2], 1)

    def test_annonce_urgente_garde_sa_mesure(self):
        """lecteur_logs._devant fait tourner la liste interne de la file."""
        from module.jeu import lecteur_logs as logs

        async def scenario():
            file = chrono.FileSuivie()
            await file.put("ancienne")
            with chrono.mesurer("jeu", "urgent"):
                logs._devant(file, "urgente")
            self.assertEqual(await file.get(), "urgente")
            with file.suivre("Attente"):
                chrono.effet("son")
            self.assertEqual(await file.get(), "ancienne")
            with file.suivre("Attente"):
                chrono.effet("son")

        asyncio.run(scenario())
        self.assertEqual([m["action"] for m in self.mesures()], ["urgent"])


class Programmes(Base):
    def lancer(self, programme):
        async def scenario():
            with chrono.mesurer("voix", "decollage"):
                fin = chrono.suspendre()

                async def enveloppe():
                    try:
                        await programme()
                    finally:
                        fin()
                tache = asyncio.create_task(enveloppe())
            self.assertEqual(self.mesures(), [])         # le programme n'a encore rien fait
            await tache
        asyncio.run(scenario())

    def test_mesure_jusqu_au_premier_effet(self):
        async def programme():
            await asyncio.sleep(0.02)
            chrono.effet("touche")
            self.assertEqual(len(self.mesures()), 1)     # gardée sans attendre la fin du programme
            with chrono.etape("Trop tard"):
                chrono.effet("son")
        self.lancer(programme)
        m, = self.mesures()
        self.assertGreaterEqual(m["reaction"], 15)
        self.assertEqual((m["etapes"], m["son"]), ([], None))

    def test_programme_sans_effet(self):
        async def programme():
            await asyncio.sleep(0)
        self.lancer(programme)
        self.assertEqual(self.mesures(), [])


class Fichier(Base):
    def mesurer(self, action):
        with chrono.mesurer("bouton", action):
            chrono.effet("touche")

    def relancer(self):
        chrono._mesures.clear()
        chrono._fichier.update(lu=False, ecrit=-1e9)

    def test_gardees_d_un_lancement_a_l_autre(self):
        self.mesurer("a")
        self.mesurer("b")
        chrono.ecrire()
        self.relancer()
        self.mesurer("c")
        self.assertEqual([m["action"] for m in self.mesures()], ["a", "b", "c"])

    def test_fichier_abime(self):
        for contenu in ("{", "[]", '{"version": 1}', '{"version": 1, "mesures": [3]}', '{"version": 99, "mesures": [{}]}'):
            with open(chrono.CHEMIN, "w", encoding="utf-8") as f:
                f.write(contenu)
            self.relancer()
            with self.assertNoLogs(level="ERROR"):
                self.assertEqual(self.mesures(), [], contenu)

    def test_fichier_lisible_par_la_page(self):
        self.mesurer("a")
        with open(chrono.CHEMIN, encoding="utf-8") as f:
            document = json.load(f)
        self.assertEqual(document["version"], chrono.VERSION)
        self.assertEqual(document["session"], document["mesures"][0]["session"])


if __name__ == "__main__":
    unittest.main()
