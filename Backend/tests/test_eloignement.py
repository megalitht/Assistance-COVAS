"""
Tests de module/jeu/eloignement.py : le vaisseau s'éloigne-t-il de l'étoile ?

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_eloignement -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from module.jeu.eloignement import Eloignement  # noqa: E402


def ecoper(suivi, debut, fin, debit, carburant=10.0, part=0.5):
    """Relevés toutes les 0,5 s, l'écope au débit donné (t/s). Renvoie le carburant final."""
    t = debut
    while t <= fin:
        suivi.noter(t, ecope=True, chaud=False, carburant=carburant, part=part)
        carburant += debit * 0.5
        t += 0.5
    return carburant


class TestEloignement(unittest.TestCase):
    def test_debit_stable_on_ne_s_eloigne_pas(self):
        e = Eloignement()
        ecoper(e, 0, 10, 0.5)
        self.assertFalse(e.s_eloigne(10))

    def test_debit_qui_chute_on_s_eloigne(self):
        e = Eloignement()
        c = ecoper(e, 0, 10, 0.5)
        ecoper(e, 10.5, 20, 0.1, carburant=c)
        self.assertTrue(e.s_eloigne(20))

    def test_debit_minuscule_ne_prouve_rien(self):
        e = Eloignement()
        c = ecoper(e, 0, 10, 0.01)
        ecoper(e, 10.5, 20, 0.001, carburant=c)
        self.assertFalse(e.s_eloigne(20))

    def test_sortie_de_zone_reservoir_non_plein(self):
        e = Eloignement()
        ecoper(e, 0, 5, 0.3)
        e.noter(5.5, ecope=False, chaud=False, carburant=12, part=0.6)
        self.assertFalse(e.s_eloigne(6))            # trop tôt
        e.noter(9.5, ecope=False, chaud=False, carburant=12, part=0.6)
        self.assertTrue(e.s_eloigne(9.5))

    def test_reservoir_plein_ne_prouve_rien(self):
        e = Eloignement()
        ecoper(e, 0, 5, 0.3, part=0.995)
        e.noter(5.5, ecope=False, chaud=False, carburant=32, part=1.0)
        self.assertFalse(e.s_eloigne(20))

    def test_la_chaleur_qui_revient_annule(self):
        e = Eloignement()
        ecoper(e, 0, 5, 0.3)
        e.noter(5.5, ecope=False, chaud=False, carburant=12, part=0.6)
        e.noter(8, ecope=False, chaud=True, carburant=12, part=0.6)      # alerte de chaleur
        self.assertFalse(e.s_eloigne(11))

    def test_jamais_chaud_rien_a_conclure(self):
        e = Eloignement()
        for t in range(20):
            e.noter(t, ecope=False, chaud=False, carburant=10, part=0.5)
        self.assertFalse(e.s_eloigne(20))

    def test_reinitialiser(self):
        e = Eloignement()
        c = ecoper(e, 0, 10, 0.5)
        ecoper(e, 10.5, 20, 0.1, carburant=c)
        e.reinitialiser()
        self.assertFalse(e.s_eloigne(20))


if __name__ == "__main__":
    unittest.main()
