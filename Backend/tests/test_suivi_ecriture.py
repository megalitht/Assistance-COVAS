"""
Écriture des suivis pendant la relecture de tous les journaux (premier lancement).

Bug vu le 25/11/2026 dans data/covas.log de l'application : la relecture tourne dans un autre fil,
la tâche « fichiers auxiliaires » enregistrait le suivi en même temps -> « dictionary changed size
during iteration », et la tâche s'arrêtait pour de bon (route, soute, modules plus mis à jour).

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_suivi_ecriture -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DOSSIER_BACKEND)

from module.jeu import suivi  # noqa: E402


class Compteur(suivi.Suivi):
    NOM = "compteur"
    EVENEMENTS = frozenset({"Scan"})

    def vierge(self):
        return {"corps": {}}

    def _appliquer(self, evenement):
        self.donnees["corps"][evenement["BodyName"]] = evenement.get("timestamp")
        return []


def journal(dossier, nombre):
    """Journal écrit comme le jeu : JSON compact (« \"event\":\"Scan\" », sans espace)."""
    chemin = os.path.join(dossier, "Journal.2026-11-25T120000.01.log")
    with open(chemin, "w", encoding="utf-8") as f:
        for i in range(nombre):
            f.write(json.dumps({"timestamp": f"2026-11-25T12:{i // 3600 % 60:02d}:{i // 60 % 60:02d}Z",
                                "event": "Scan", "BodyName": f"Corps {i}"}, separators=(",", ":")) + "\n")
    return chemin


class EcriturePendantRelecture(unittest.TestCase):
    def test_pas_d_ecriture_pendant_la_relecture(self):
        with tempfile.TemporaryDirectory() as dossier:
            c = Compteur(os.path.join(dossier, "compteur.json"))
            c.en_relecture, c.modifie = True, True
            c.enregistrer(forcer=True)
            self.assertFalse(os.path.exists(c.chemin))
            c.en_relecture = False
            c.enregistrer(forcer=True)
            self.assertTrue(os.path.exists(c.chemin))

    def test_une_ligne_imprevue_ne_perd_pas_l_historique(self):
        with tempfile.TemporaryDirectory() as dossier:
            chemin = journal(dossier, 3)
            with open(chemin, encoding="utf-8") as f:
                lignes = f.readlines()
            # Un événement sans nom de corps (erreur dans le suivi), puis une ligne qui n'est pas un objet
            lignes[1:1] = ['{"timestamp":"2026-11-25T12:00:00Z","event":"Scan"}\n', '["\\"event\\":", {"event":"Scan"}]\n']
            with open(chemin, "w", encoding="utf-8") as f:
                f.writelines(lignes)
            c = Compteur(os.path.join(dossier, "compteur.json"))
            with self.assertLogs(suivi._log, "WARNING"):
                suivi.reconstruire([c], [chemin])
            self.assertEqual(list(c.donnees["corps"]), ["Corps 0", "Corps 1", "Corps 2"])

    def test_relecture_et_enregistrement_en_meme_temps(self):
        with tempfile.TemporaryDirectory() as dossier:
            chemin = journal(dossier, 60000)
            c = Compteur(os.path.join(dossier, "compteur.json"))
            erreurs = []

            def ecrire_sans_cesse():
                while fil.is_alive():
                    try:
                        c.modifie = True
                        c.enregistrer(forcer=True)
                    except Exception as erreur:          # le bug : RuntimeError ici
                        erreurs.append(erreur)
                        return

            fil = threading.Thread(target=suivi.reconstruire, args=([c], [chemin]))
            fil.start()
            ecrire_sans_cesse()
            fil.join()
            self.assertEqual(erreurs, [])
            with open(c.chemin, encoding="utf-8") as f:
                self.assertEqual(len(json.load(f)["donnees"]["corps"]), 60000)
            self.assertFalse(c.en_relecture)

    def test_donnees_modifiees_pendant_l_ecriture(self):
        c = Compteur(os.path.join(tempfile.gettempdir(), "covas_compteur_test.json"))
        c.modifie = True

        class Changeant(dict):
            def items(self):
                raise RuntimeError("dictionary changed size during iteration")

        c.donnees = {"corps": Changeant(a=1)}
        c.enregistrer(forcer=True)               # ne lève rien : réessai au prochain passage
        self.assertTrue(c.modifie)


if __name__ == "__main__":
    unittest.main()
