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

    def test_covas_entendu_de_travers_devant_un_ordre_clair(self):
        self.assertEqual(self.ecouter([phrase("Canvas, descends les roues.")]), ["train_atterrissage"])
        self.assertEqual(self.ecouter([phrase("Kevin, descends les roues.")]), [])
        self.assertEqual(self.ecouter([phrase("Canvas, le train est sorti ?")]), [])     # pas un ordre
        self.assertEqual(self.ecouter([phrase("Canvas, ouvre la soute.")]), ["soute"])

    def _vrai_modele(self, recentes=()):
        from module.son import whisper
        tous = whisper.candidats("auto", [whisper.Carte(0, "NVIDIA GeForce RTX 3060", (8, 6), 12288)],
                                 {0: {"float16", "int8_float16", "int8", "float32"}})
        modele = whisper.Modele(object(), tous[0], 0.2, suite=tous[1:])
        modele.recentes.extend(recentes)
        return modele

    def test_erreur_de_la_carte_n_arrete_plus_l_ecoute(self):
        """CUDA out of memory pendant une phrase : réglage suivant, la MÊME phrase est réessayée,
        l'ordre passe, et l'écoute continue pour la phrase d'après."""
        from module.son import whisper
        self.main.modele_vocal = ancien = self._vrai_modele()
        nouveau = self._vrai_modele()
        appels = []
        textes = ["Covas, sors le train.", "Covas, allume les phares."]

        def transcrire(modele, audio, prompt=""):
            appels.append(modele)
            if modele is ancien:
                raise RuntimeError("CUDA failed with error out of memory")
            return textes.pop(0), 0.2

        allegements = []

        def alleger(modele, raison, pour_erreur=False, signaler=None):
            allegements.append((modele, pour_erreur))
            return nouveau

        self.main.ecoute = FausseEcoute([phrase(""), phrase("")])
        backend = self.main.CovasBackend()

        async def scenario():
            backend.taches = set()
            macros = asyncio.create_task(backend.tache_execution_macros())
            try:
                await backend.boucle_ecoute()
            except asyncio.CancelledError:
                pass
            await backend.action_queue.join()
            macros.cancel()

        with mock.patch.object(whisper, "transcrire", transcrire), mock.patch.object(whisper, "alleger", alleger), \
                mock.patch.object(whisper, "etat_carte", lambda choix: None), \
                mock.patch.object(self.main.diagnostic, "ecrire"):
            asyncio.run(scenario())
        self.assertEqual(allegements, [(ancien, True)])
        self.assertEqual(appels, [ancien, nouveau, nouveau])
        self.assertIs(self.main.modele_vocal, nouveau)
        self.assertEqual([a for a, _ in self.lancees], ["train_atterrissage", "phares"])

    def test_meme_reglage_recharge_la_phrase_est_reessayee(self):
        """Aucun autre réglage, mais l'actuel a pu être rechargé : l'ordre passe quand même."""
        from module.son import whisper
        self.main.modele_vocal = modele = self._vrai_modele()
        casse = modele.model

        def transcrire(m, audio, prompt=""):
            if m.model is casse:
                raise RuntimeError("erreur passagère")
            return "Covas, sors le train.", 0.2

        def alleger(m, raison, pour_erreur=False, signaler=None):
            m.model = object()
            return None

        backend = self.main.CovasBackend()
        with mock.patch.object(whisper, "transcrire", transcrire), mock.patch.object(whisper, "alleger", alleger), \
                mock.patch.object(whisper, "etat_carte", lambda choix: None):
            texte, _, erreur = asyncio.run(backend.transcrire(object()))
        self.assertEqual((texte, erreur), ("Covas, sors le train.", None))
        self.assertFalse(backend.panne_annoncee)

    def test_reponses_lentes_en_jeu_allegent_le_modele(self):
        from module.son import whisper
        self.main.modele_vocal = ancien = self._vrai_modele([3.1, 2.7, 0.5, 4.0])
        nouveau = self._vrai_modele()
        raisons = []

        def alleger(modele, raison, pour_erreur=False, signaler=None):
            raisons.append((raison, pour_erreur))
            return nouveau

        with mock.patch.object(whisper, "alleger", alleger), \
                mock.patch.object(whisper, "etat_carte", lambda choix: "occupée à 99 %"):
            self.assertEqual(self.ecouter([phrase("Covas, sors le train.")]), ["train_atterrissage"])
        self.assertEqual(len(raisons), 1)
        self.assertFalse(raisons[0][1])
        self.assertIn("3,1, 2,7, 0,5, 4,0 s", raisons[0][0])
        self.assertIn("occupée à 99 %", raisons[0][0])
        self.assertIsNot(self.main.modele_vocal, ancien)

    def test_temps_de_reaction_mesure(self):
        """De la fin de la voix à la première touche, silence et transcription compris (module/chrono.py)."""
        chrono = self.main.chrono
        gardees = []

        async def executer_commande(action, texte, dire, poli=False):
            chrono.effet("touche")

        p = phrase("Covas, sors le train.")
        p.fin_voix = p.fin - 0.6
        with mock.patch.object(chrono, "_garder", lambda m: gardees.append(m.document())), \
                mock.patch.object(self.main, "executer_commande", executer_commande):
            self.ecouter([phrase("On sort le train ce soir ?"), p, phrase("Covas, allume les phares.")])
        self.assertEqual([m["action"] for m in gardees], ["train_atterrissage", "phares"])
        m = gardees[0]
        self.assertEqual((m["genre"], m["texte"]), ("voix", "Covas, sors le train."))
        etapes = {e[0]: e for e in m["etapes"]}
        self.assertLessEqual({"Silence de fin de phrase", "Transcription (Whisper)", "Compréhension", "Commande"},
                             set(etapes))
        self.assertAlmostEqual(etapes["Silence de fin de phrase"][4], 600, delta=1)
        self.assertGreaterEqual(m["reaction"], etapes["Commande"][3])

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
