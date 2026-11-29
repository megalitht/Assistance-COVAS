"""
Boucle d'écoute de main.py : phrase du micro -> Whisper -> décision -> file des commandes.

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_main_ecoute -v

main.py importe actions.py et macros.py, dont l'import peut réécrire le fichier de touches du jeu :
ils sont REMPLACÉS ici par des faux (comme la voix et le micro). Whisper aussi : chaque phrase
« entendue » est donnée en texte.
"""
import asyncio
import importlib
import os
import sys
import types
import unittest
from unittest import mock

import numpy as np

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DOSSIER_BACKEND)


def _faux_modules(lancees):
    async def executer_commande(action, texte, dire, poli=False):
        lancees.append((action, texte))

    async def surveiller_reactions(dire):
        return None

    async def jouer(chemin):
        return None

    async def chemin_audio(cle, polite=False):
        return None

    actions = types.ModuleType("module.pilotage.actions")
    actions.executer_commande = executer_commande
    actions.surveiller_reactions = surveiller_reactions
    actions.programme_en_cours = lambda: None
    macros = types.ModuleType("module.pilotage.macros")
    macros.jeu_administrateur = lambda: False
    voix = types.ModuleType("module.son.voix")
    voix.generer_et_jouer_voix = jouer
    cerveau = types.ModuleType("module.dialogue.cerveau")
    cerveau.obtenir_chemin_audio = chemin_audio
    return {"module.pilotage.actions": actions, "module.pilotage.macros": macros,
            "module.son.voix": voix, "module.dialogue.cerveau": cerveau}


class FausseEcoute:
    """Rend des phrases toutes prêtes ; leur « texte » est ce que Whisper aurait écrit."""

    def __init__(self, phrases):
        self.file = list(phrases)
        self.etat, self.micro, self.taux, self.decoupeur, self.erreur = "ecoute", "Faux micro", 16000, None, None

    def phrase(self, delai=None):
        if not self.file:
            raise asyncio.CancelledError          # plus rien à dire : fin de l'essai
        return self.file.pop(0)

    def vider(self):
        pass


def phrase(texte, appel=False):
    from module.son.capture import Phrase
    import time
    p = Phrase(np.zeros(16000, np.float32), time.monotonic() - 1, time.monotonic(), appel=appel)
    p.texte_essai = texte
    return p


class BoucleEcoute(unittest.TestCase):
    def setUp(self):
        self.lancees = []
        self.avant = set(sys.modules)
        self.modules = mock.patch.dict(sys.modules, _faux_modules(self.lancees))
        self.modules.start()
        sys.modules.pop("main", None)
        self.main = importlib.import_module("main")
        import json
        with open(os.path.join(DOSSIER_BACKEND, "data", "barks.json"), encoding="utf-8") as f:
            self.main.barks = json.load(f)
        self.main.MOTS_REVEIL = self.main.barks["mots_reveil"]["mots_cles"]
        from module.dialogue import conversation, jetons
        conversation.charger(actions=self.main.barks)
        conversation.annuler_attente()
        jetons.oublier()
        self.main.modele_vocal = types.SimpleNamespace(choix=types.SimpleNamespace(resume=lambda: "faux"),
                                                       latence_moyenne=lambda: 0.1)

    def tearDown(self):
        """Remet l'état d'avant le test : les autres tests remplacent eux aussi des modules
        (test_sens) et ne doivent pas tomber sur ceux importés ici."""
        self.main.ecoute = None
        self.main.serveur_ws._ecoute = None
        nouveaux = set(sys.modules) - self.avant
        sys.modules.pop("main", None)
        self.modules.stop()
        for nom in nouveaux:
            parent, _, enfant = nom.rpartition(".")
            paquet = sys.modules.get(parent)
            if paquet is not None:
                paquet.__dict__.pop(enfant, None)

    def ecouter(self, phrases, covas_parle=False):
        self.main.ecoute = FausseEcoute(phrases)
        transcrire = lambda modele, audio, prompt="": (audio_texte.pop(0), 0.1)   # noqa: E731
        audio_texte = [p.texte_essai for p in phrases]
        backend = self.main.CovasBackend()
        backend.parole["en_cours"] = covas_parle
        deja = len(self.lancees)

        async def scenario():
            backend.taches = set()
            macros = asyncio.create_task(backend.tache_execution_macros())
            voix = asyncio.create_task(backend.tache_lecture_audio())
            try:
                await backend.boucle_ecoute()
            except asyncio.CancelledError:
                pass
            await backend.action_queue.join()
            macros.cancel()
            voix.cancel()

        with mock.patch.object(self.main.whisper, "transcrire", transcrire), \
                mock.patch.object(self.main.diagnostic, "ecrire"):
            asyncio.run(scenario())
        return [action for action, _ in self.lancees[deja:]]

    def test_ordre_avec_covas(self):
        self.assertEqual(self.ecouter([phrase("Covas, descends les roues.")]), ["train_atterrissage"])

    def test_sans_covas_ignore(self):
        self.assertEqual(self.ecouter([phrase("On sort le train ce soir ?")]), [])

    def test_covas_seul_puis_l_ordre(self):
        self.assertEqual(self.ecouter([phrase("Covas ?"), phrase("Sors le train.")]), ["train_atterrissage"])

    def test_appuyer_pour_parler_sans_covas(self):
        self.assertEqual(self.ecouter([phrase("Allume les phares.", appel=True)]), ["phares"])

    def test_pronom_apres_un_ordre(self):
        self.assertEqual(self.ecouter([phrase("Covas, allume les phares."), phrase("Covas, éteins-les.")]),
                         ["phares", "phares"])
        self.assertIn("eteins", self.lancees[1][1].replace("é", "e"))       # le sens vient de la phrase

    def test_le_covas_qui_s_entend_lui_meme(self):
        # Sur haut-parleurs : sa propre réplique revient dans le micro pendant qu'il parle
        self.assertEqual(self.ecouter([phrase("Système COVAS opérationnel.")], covas_parle=True), [])
        # ... mais on peut lui donner un ordre pendant qu'il parle, en commençant par « Covas »
        self.assertEqual(self.ecouter([phrase("Covas, sors le train.")], covas_parle=True), ["train_atterrissage"])
        self.assertEqual(self.ecouter([phrase("Allume les phares.", appel=True)], covas_parle=True), ["phares"])

    def test_bouton_de_l_interface_note_au_diagnostic(self):
        backend = self.main.CovasBackend()
        notes = []

        async def scenario():
            tache = asyncio.create_task(backend.tache_execution_macros())
            await backend.action_queue.put("soute")            # comme serveur_ws pour un bouton
            await backend.action_queue.join()
            tache.cancel()

        with mock.patch.object(self.main.diagnostic, "bouton", lambda a, r: notes.append((a, r))):
            asyncio.run(scenario())
        self.assertEqual(self.lancees, [("soute", "")])
        self.assertEqual(notes, [("soute", "exécuté")])


if __name__ == "__main__":
    unittest.main()
