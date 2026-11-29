"""
Tests de la compréhension par jetons (module/dialogue/jetons.py + data/jetons.json).

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_jetons -v

Aucun micro, aucune touche : macros.py et actions.py ne sont pas importés.
"""
import json
import os
import sys
import unittest
from unittest import mock

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DOSSIER_BACKEND)

from module.dialogue import conversation, jetons  # noqa: E402
from module.dialogue.comprehension import Correspondance  # noqa: E402

with open(os.path.join(DOSSIER_BACKEND, "data", "barks.json"), encoding="utf-8") as _f:
    BARKS = json.load(_f)
IGNOREES = {"mots_reveil", "politesse"}
ETAT = {"status": {"flags": (1 << 24) | (1 << 3)}, "vaisseau": {}, "position": {}, "route": {"etapes": []},
        "modules": {"liste": []}, "soute": {"total": 0, "inventaire": []}, "cible": {}, "combat": {},
        "missions": {"liste": []}, "commandant": {}}


def decider(phrase):
    return conversation.decider(phrase, BARKS, IGNOREES, ETAT)


class Base(unittest.TestCase):
    def setUp(self):
        conversation.charger(actions=BARKS)
        conversation.annuler_attente()
        conversation._memoire["paroles"].clear()
        jetons.oublier()


class Fichier(Base):
    def test_jetons_json_sans_erreur(self):
        with open(conversation.CHEMIN_CONVERSATIONS, encoding="utf-8") as f:
            sujets = json.load(f)["sujets"]
        self.assertEqual(jetons.charger(actions=BARKS, sujets=sujets), [])


class Ordres(Base):
    def test_meme_ordre_dit_autrement(self):
        for phrase, action in [
            ("descends les roues", "train_atterrissage"), ("déploie les pattes", "train_atterrissage"),
            ("baisse le train d'atterrissage", "train_atterrissage"), ("remonte les roues", "train_atterrissage"),
            ("tu peux rentrer le train s'il te plaît", "train_atterrissage"),
            ("allume les lumières", "phares"), ("éteins les projecteurs", "phares"),
            ("ouvre la trappe", "soute"), ("rentre l'écope", "soute"),
            ("passe en vision de nuit", "NVG"), ("active l'infrarouge", "NVG"),
            ("passe en mode furtif", "silencieux"),
            ("range les points d'emport", "armement"), ("déploie les hardpoints", "armement"),
            ("arrête le moteur", "vitesse_zero"), ("coupe les moteurs", "vitesse_zero"),
            ("mets les gaz à zéro", "vitesse_zero"), ("stoppe le vaisseau, vitesse zéro", "vitesse_zero"),
            ("les gaz à fond", "plein_gaz"), ("moteurs à fond", "plein_gaz"),
            ("énergie aux moteurs", "energie_mtr"), ("pips aux boucliers", "energie_sys"),
            ("toute la puissance aux armes", "energie_arm"),
        ]:
            with self.subTest(phrase=phrase):
                d = decider(f"Covas {phrase}")
                self.assertEqual((d.type, d.action), ("commande", action), d.raison)

    def test_le_sens_vient_de_la_phrase(self):
        from module.dialogue.comprehension import intention
        self.assertEqual(intention("descends les roues"), "sortir")
        self.assertEqual(intention("remonte les pattes"), "rentrer")

    def test_une_question_n_est_pas_un_ordre(self):
        for phrase in ("est-ce que le train est sorti", "comment vont les boucliers",
                       "la soute est ouverte ?"):
            with self.subTest(phrase=phrase):
                self.assertNotEqual(decider(f"Covas {phrase}").type, "commande")

    def test_pas_de_faux_ordres(self):
        for phrase in ("on est en train de sortir", "ouvre la porte", "à tout à l'heure",
                       "ouvre l'affichage"):
            with self.subTest(phrase=phrase):
                d = decider(f"Covas {phrase}")
                self.assertNotIn(d.action, ("train_atterrissage", "soute", "phares"), d.raison)


class Questions(Base):
    def test_heure_de_plusieurs_facons(self):
        for phrase in ("donne-moi l'heure", "il est quelle heure", "quelle heure il est",
                       "tu peux me donner l'heure d'aujourd'hui", "t'as l'heure",
                       "dis-moi l'heure s'il te plaît", "tu connais l'heure", "l'heure"):
            with self.subTest(phrase=phrase):
                d = decider(f"Covas {phrase}")
                self.assertEqual((d.type, d.sujet), ("conversation", "heure"), d.raison)

    def test_a_tout_a_l_heure_reste_un_au_revoir(self):
        self.assertEqual(decider("Covas à tout à l'heure").sujet, "au_revoir")

    def test_date_carburant_position(self):
        for phrase, sujet in [("c'est quoi la date", "date"), ("on est quel jour aujourd'hui", "date"),
                              ("il reste combien d'essence", "carburant"),
                              ("tu peux me dire le niveau du réservoir", "carburant"),
                              ("on est dans quel système", "ou_sommes_nous")]:
            with self.subTest(phrase=phrase):
                d = decider(f"Covas {phrase}")
                self.assertEqual((d.type, d.sujet), ("conversation", sujet), d.raison)


class Contexte(Base):
    def test_rentre_le_vise_le_dernier_objet(self):
        self.assertEqual(decider("Covas sors le train").action, "train_atterrissage")
        d = decider("Covas rentre-le")
        self.assertEqual((d.type, d.action), ("commande", "train_atterrissage"), d.raison)
        self.assertEqual(decider("Covas allume les phares").action, "phares")
        self.assertEqual(decider("Covas tu peux les éteindre").action, "phares")

    def test_memoire_limitee_dans_le_temps(self):
        horloge = [1000.0]
        with mock.patch.object(jetons, "_horloge", lambda: horloge[0]):
            decider("Covas sors le train")
            horloge[0] += jetons.MEMOIRE_OBJET + 1
            self.assertNotEqual(decider("Covas rentre-le").action, "train_atterrissage")

    def test_sans_objet_recent_rien(self):
        self.assertNotEqual(decider("Covas rentre-le").type, "commande")


class Risques(Base):
    def test_ordre_risque_pas_sur_un_a_peu_pres(self):
        # « décolage » mal entendu : ressemble, mais décoller ne se devine pas
        a_peu_pres = Correspondance("decollage", "decollage", False, 0.85)
        with mock.patch.object(conversation, "trouver_action_detail", return_value=a_peu_pres):
            d = decider("Covas des collages")
        self.assertNotEqual(d.type, "commande")


if __name__ == "__main__":
    unittest.main()
