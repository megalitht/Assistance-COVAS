"""
Version optimisée pour les cartes moyennes (RTX 2060, 3060...) : choix selon la mémoire vidéo, pilote
NVIDIA trop ancien, allègement en jeu, erreurs de la carte, priorité sur la carte, filtre « pas de voix ».

Lancer depuis Backend/ :
    ..\\.venv\\Scripts\\python.exe -m unittest tests.test_carte_en_jeu -v

Aucune carte graphique ni modèle : _creer / _mesurer sont remplacés par des faux qui rendent les
durées voulues, et la mémoire du réglage va dans un dossier temporaire.
"""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DOSSIER_BACKEND)

from module.dialogue import comprehension  # noqa: E402
from module.son import priorite, whisper  # noqa: E402

TOUS = {"float32", "int8", "int8_float32", "float16", "int8_float16", "bfloat16", "int8_bfloat16"}
G, P = os.path.basename(whisper.MODELE_GRAND), os.path.basename(whisper.MODELE_PETIT)


def resume(liste):
    return [(os.path.basename(c.modele), c.device, c.calcul) for c in liste]


def carte(nom, memoire, generation=(8, 6), pilote="566.36"):
    return whisper.Carte(0, nom, generation, memoire, pilote)


# =====================================================================
#  CHOIX SELON LA MÉMOIRE VIDÉO
# =====================================================================
class MemoireVideo(unittest.TestCase):
    def test_rtx_2060_6_go_sans_float16(self):
        # nvidia-smi annonce 6144 Mo : l'ancien seuil (6000) laissait passer le float16
        liste = whisper.candidats("auto", [carte("NVIDIA GeForce RTX 2060", 6144, (7, 5))], {0: TOUS})
        self.assertNotIn((G, "cuda", "float16"), resume(liste))
        self.assertEqual(resume(liste), [(G, "cuda", "int8_float16"), (P, "cuda", "int8"), (P, "cpu", "int8")])
        self.assertEqual(liste[0].profil, "rtx")
        self.assertIn("6144 Mo", liste[0].raison)

    def test_cartes_de_8_go_compressees(self):
        for nom in ("NVIDIA GeForce RTX 3070", "NVIDIA GeForce RTX 3060", "NVIDIA GeForce RTX 4060 Ti"):
            liste = resume(whisper.candidats("auto", [carte(nom, 8192)], {0: TOUS}))
            self.assertEqual(liste[0], (G, "cuda", "int8_float16"), nom)

    def test_rtx_3060_12_go_garde_le_float16(self):
        liste = resume(whisper.candidats("auto", [carte("NVIDIA GeForce RTX 3060", 12288)], {0: TOUS}))
        self.assertEqual(liste[:2], [(G, "cuda", "float16"), (G, "cuda", "int8_float16")])

    def test_rtx_3080_10_go_garde_le_float16(self):
        liste = resume(whisper.candidats("auto", [carte("NVIDIA GeForce RTX 3080", 10240)], {0: TOUS}))
        self.assertEqual(liste[0], (G, "cuda", "float16"))


# =====================================================================
#  NVIDIA-SMI ET PILOTE
# =====================================================================
class PiloteNvidia(unittest.TestCase):
    def test_lecture_avec_pilote(self):
        cartes = whisper.lire_nvidia_smi("0, NVIDIA GeForce RTX 2060, 7.5, 6144, 566.36\n")
        self.assertEqual(cartes, [whisper.Carte(0, "NVIDIA GeForce RTX 2060", (7, 5), 6144, "566.36")])
        self.assertEqual(cartes[0].decrire(), "NVIDIA GeForce RTX 2060 (6144 Mo, pilote 566.36)")

    def test_lecture_pilote_ancien_sans_generation(self):
        cartes = whisper.lire_nvidia_smi("0, NVIDIA GeForce RTX 2060, 6144, 456.71\n", generation=False)
        self.assertEqual(cartes, [whisper.Carte(0, "NVIDIA GeForce RTX 2060", None, 6144, "456.71")])

    def test_repli_si_compute_cap_inconnu(self):
        """Un pilote d'avant 2022 refuse la requête avec compute_cap : on la refait sans."""
        reponses = [None, "0, NVIDIA GeForce RTX 2060, 6144, 456.71\n"]
        with mock.patch.object(whisper, "_nvidia_smi", lambda *a: reponses.pop(0)):
            self.assertEqual(whisper.cartes_nvidia()[0].pilote, "456.71")

    def test_sans_nvidia_smi(self):
        with mock.patch.object(whisper.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(whisper.cartes_nvidia(), [])

    def test_pilote_trop_ancien(self):
        for version, ancien in (("456.71", True), ("527.40", True), ("527.41", False), ("566.36", False),
                                (None, False), ("[N/A]", False)):
            self.assertEqual(whisper.pilote_trop_ancien(whisper.Carte(0, "RTX", pilote=version)), ancien, version)

    def test_carte_nvidia_sans_cuda_pilote_ancien(self):
        liste = whisper.candidats("auto", [carte("NVIDIA GeForce RTX 2060", 6144, None, "456.71")], {})
        self.assertEqual(resume(liste), [(P, "cpu", "int8")])
        self.assertIn("pilote NVIDIA 456.71 trop ancien", liste[0].raison)
        self.assertEqual(liste[0].conseil, liste[0].raison)          # montré au démarrage

    def test_carte_nvidia_sans_cuda_pilote_recent(self):
        liste = whisper.candidats("auto", [carte("NVIDIA GeForce RTX 3060", 12288)], {})
        self.assertIn("CUDA indisponible", liste[0].raison)
        self.assertIsNotNone(liste[0].conseil)

    def test_gtx_970_sans_cuda_pas_de_conseil_de_pilote(self):
        """Même à jour, son pilote ne la rendrait pas utilisable : on ne fait pas chercher pour rien."""
        liste = whisper.candidats("auto", [carte("NVIDIA GeForce GTX 970", 4096, (5, 2), "456.71")], {})
        self.assertIn("trop ancienne", liste[0].raison)
        self.assertIsNone(liste[0].conseil)

    def test_sans_carte_pas_de_conseil(self):
        self.assertIsNone(whisper.candidats("auto")[0].conseil)

    def test_etat_carte(self):
        self.assertEqual(whisper.lire_etat_carte("97, 5712, 6144\n"), "occupée à 97 %, mémoire vidéo 5712 / 6144 Mo")
        self.assertIsNone(whisper.lire_etat_carte("[N/A]"))
        self.assertIsNone(whisper.etat_carte(whisper.candidats("auto")[0]))      # processeur


# =====================================================================
#  CHARGEMENT ET MÉMOIRE DU RÉGLAGE
# =====================================================================
class FauxModele:
    def __init__(self, choix):
        self.choix = choix
        self.ferme = False
        self.model = types.SimpleNamespace(unload_model=self.decharger)
        self.decharge = False

    def decharger(self):
        self.decharge = True

    def fermer(self):
        self.ferme = True

    def transcribe(self, *args, **kwargs):
        return [], None


class Chargement(unittest.TestCase):
    """charger() sur une RTX 2060 simulée : _creer rend (faux modèle, durée de l'essai voulue)."""

    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.essais = {}
        self.crees = []
        self.memoire = os.path.join(self.dossier.name, "voix_reglage.json")

        def creer(choix):
            self.crees.append(resume([choix])[0])
            duree = self.essais.get(resume([choix])[0], 0.1)
            if isinstance(duree, Exception):
                raise duree
            return FauxModele(choix), duree

        cartes = [carte("NVIDIA GeForce RTX 2060", 6144, (7, 5))]
        self.correctifs = [
            mock.patch.object(whisper, "CHEMIN_MEMOIRE", self.memoire),
            mock.patch.object(whisper, "_creer", creer),
            mock.patch.object(whisper, "_preparer_cuda", lambda: None),
            mock.patch.object(whisper, "_types_cuda", lambda ct: {0: TOUS}),
            mock.patch.object(whisper, "cartes_nvidia", lambda: cartes),
            mock.patch.object(whisper, "cartes_amd", lambda: []),
            mock.patch.object(whisper, "_existe", lambda m: True),
            mock.patch.object(whisper.whisper_vulkan, "modele_present", lambda m: False),
            mock.patch.object(whisper, "_priorite_demandee", lambda: True),
            mock.patch.object(priorite, "priorite_gpu", lambda processus=None: "haute"),
        ]
        for correctif in self.correctifs:
            correctif.start()

    def tearDown(self):
        for correctif in self.correctifs:
            correctif.stop()
        self.dossier.cleanup()

    def charger(self):
        self.crees.clear()
        return whisper.charger(demande="auto", index_force=-1)

    def test_premier_lancement_puis_memoire(self):
        modele = self.charger()
        self.assertEqual(resume([modele.choix])[0], (G, "cuda", "int8_float16"))
        self.assertEqual(resume(modele.suite), [(P, "cuda", "int8"), (P, "cpu", "int8")])
        with open(self.memoire, encoding="utf-8") as f:
            self.assertEqual(json.loads(json.load(f)["cle"])[0], whisper.VERSION_REGLAGE)
        # Lancement suivant : droit au réglage retenu, sans nouvel essai même s'il est lent aujourd'hui
        self.essais[(G, "cuda", "int8_float16")] = 5.0
        self.assertEqual(resume([self.charger().choix])[0], (G, "cuda", "int8_float16"))
        self.assertEqual(self.crees, [(G, "cuda", "int8_float16")])

    def test_reglage_retenu_disparu_refait_l_essai(self):
        """La mémoire désigne un réglage qui n'est plus proposé (float16 sur 6 Go, anciennes règles) :
        le premier candidat doit passer l'essai de vitesse, et non être pris d'office."""
        self.charger()
        with open(self.memoire, encoding="utf-8") as f:
            lu = json.load(f)
        lu["choix"].update(calcul="float16")
        with open(self.memoire, "w", encoding="utf-8") as f:
            json.dump(lu, f)
        self.essais[(G, "cuda", "int8_float16")] = 1.0              # trop lent pour le grand modèle
        modele = self.charger()
        self.assertEqual(resume([modele.choix])[0], (P, "cuda", "int8"))
        self.assertIn("trop lent", modele.choix.secours[0])

    def test_allegement_retenu_au_lancement_suivant(self):
        modele = self.charger()
        modele.recentes.extend([2.5, 3.0, 2.8, 0.4])
        with mock.patch.object(whisper, "_mesurer", lambda m: 1.5):
            nouveau = whisper.alleger(modele, "réponses lentes en jeu")
        self.assertEqual(resume([nouveau.choix])[0], (P, "cuda", "int8"))
        relance = self.charger()
        self.assertEqual(resume([relance.choix])[0], (P, "cuda", "int8"))
        self.assertIn("réponses lentes en jeu", relance.allegement)
        self.assertEqual(self.crees, [(P, "cuda", "int8")])


# =====================================================================
#  EN JEU : LENTEUR ET ERREURS
# =====================================================================
def modele_rtx_3060(recentes=()):
    tous = whisper.candidats("auto", [carte("NVIDIA GeForce RTX 3060", 12288)], {0: TOUS})
    modele = whisper.Modele(FauxModele(tous[0]), tous[0], 0.2, cle=None, suite=tous[1:])
    modele.recentes.extend(recentes)
    return modele


class Lenteur(unittest.TestCase):
    def test_trop_lent(self):
        self.assertTrue(whisper.trop_lent(modele_rtx_3060([2.5, 0.3, 2.4, 3.0])))
        self.assertFalse(whisper.trop_lent(modele_rtx_3060([2.5, 0.3, 0.4, 3.0])))   # 2 sur 4 seulement
        self.assertFalse(whisper.trop_lent(modele_rtx_3060([3.0, 3.0, 3.0])))        # pas encore 4 phrases
        self.assertFalse(whisper.trop_lent(types.SimpleNamespace(choix=None)))      # faux modèle des tests

    def test_rien_de_plus_leger(self):
        modele = modele_rtx_3060([3.0] * 4)
        modele.suite = []
        self.assertFalse(whisper.trop_lent(modele))

    def test_lenteur_passe_au_petit_modele(self):
        """Le même modèle compressé n'est pas essayé (guère plus rapide) ; le petit modèle, mesuré
        sur place, est nettement plus rapide que le grand mesuré juste avant : il est pris."""
        modele = modele_rtx_3060([3.0] * 4)
        ancien = modele.model
        crees = []

        def creer(choix):
            crees.append(resume([choix])[0])
            return FauxModele(choix), 0.4

        with mock.patch.object(whisper, "_mesurer", lambda m: 1.5), mock.patch.object(whisper, "_creer", creer):
            nouveau = whisper.alleger(modele, "réponses lentes en jeu")
        self.assertEqual(crees, [(P, "cuda", "int8")])
        self.assertEqual(resume([nouveau.choix])[0], (P, "cuda", "int8"))
        self.assertEqual(resume(nouveau.suite), [(P, "cpu", "int8")])
        self.assertTrue(ancien.decharge)                        # mémoire vidéo rendue
        self.assertIsNone(modele.model)
        self.assertIn("1.50 s -> 0.40 s", nouveau.allegement)

    def test_rien_de_plus_rapide_garde_l_actuel(self):
        modele = modele_rtx_3060([3.0] * 4)
        essais = {(P, "cuda", "int8"): 1.3, (P, "cpu", "int8"): 2.0}

        def creer(choix):
            return FauxModele(choix), essais[resume([choix])[0]]

        with mock.patch.object(whisper, "_mesurer", lambda m: 1.5), mock.patch.object(whisper, "_creer", creer):
            self.assertIsNone(whisper.alleger(modele, "lent"))
        self.assertIsNotNone(modele.model)                      # l'actuel continue
        self.assertEqual(len(modele.recentes), 0)               # 4 nouvelles phrases lentes avant un autre essai
        self.assertEqual(modele.tentatives, 1)

    def test_nombre_d_essais_limite(self):
        modele = modele_rtx_3060([3.0] * 4)
        modele.tentatives = whisper.TENTATIVES_MAX
        self.assertFalse(whisper.trop_lent(modele))
        self.assertIsNone(whisper.alleger(modele, "lent"))

    def test_erreur_de_la_carte(self):
        """Mémoire vidéo pleine : l'actuel est libéré d'abord, puis le premier réglage qui marche est
        pris, le même modèle compressé compris, quelle que soit sa vitesse."""
        modele = modele_rtx_3060()
        ancien = modele.model
        crees = []

        def creer(choix):
            crees.append(resume([choix])[0])
            self.assertTrue(ancien.decharge)                    # libéré AVANT de charger le suivant
            return FauxModele(choix), 3.0

        with mock.patch.object(whisper, "_creer", creer):
            nouveau = whisper.alleger(modele, "CUDA out of memory", pour_erreur=True)
        self.assertEqual(crees, [(G, "cuda", "int8_float16")])
        self.assertEqual(resume([nouveau.choix])[0], (G, "cuda", "int8_float16"))

    def test_erreur_puis_echec_du_suivant(self):
        modele = modele_rtx_3060()
        resultats = [RuntimeError("CUDA out of memory"), 0.3]

        def creer(choix):
            resultat = resultats.pop(0)
            if isinstance(resultat, Exception):
                raise resultat
            return FauxModele(choix), resultat

        with mock.patch.object(whisper, "_creer", creer):
            nouveau = whisper.alleger(modele, "erreur", pour_erreur=True)
        self.assertEqual(resume([nouveau.choix])[0], (P, "cuda", "int8"))
        self.assertIn("échec", nouveau.choix.secours[0])

    def test_erreur_sans_autre_reglage_recharge_l_actuel(self):
        """Déjà au réglage le plus léger (processeur) : une erreur passagère ne rend pas le COVAS sourd."""
        modele = modele_rtx_3060()
        modele.suite = []
        ancien = modele.model
        with mock.patch.object(whisper, "_creer", lambda choix: (FauxModele(choix), 0.4)):
            self.assertIsNone(whisper.alleger(modele, "erreur", pour_erreur=True))
        self.assertIsNotNone(modele.model)
        self.assertIsNot(modele.model, ancien)


# =====================================================================
#  TRANSCRIPTION : FILTRE « PAS DE VOIX »
# =====================================================================
class Transcription(unittest.TestCase):
    def modele(self, *segments):
        faux = mock.Mock()
        faux.transcribe.return_value = ([types.SimpleNamespace(text=t, no_speech_prob=p) for t, p in segments],
                                        None)
        return whisper.Modele(faux, whisper.candidats("auto")[0])

    def test_ordre_sur_garde_malgre_une_probabilite_de_silence_haute(self):
        """faster-whisper a déjà écarté les passages sans voix ET peu sûrs : ce qu'il rend est gardé."""
        modele = self.modele((" Covas, sors le train.", 0.72))
        texte, _ = whisper.transcrire(modele, np.zeros(16000, np.float32))
        self.assertEqual(texte, "Covas, sors le train.")
        self.assertEqual(len(modele.recentes), 1)

    def test_longue_phrase_ne_compte_pas_comme_lente(self):
        """10 s de conversation Discord prennent plus de temps sans qu'un ordre attende."""
        modele = self.modele((" Bon alors on fait quoi ce soir, on va miner ou on part explorer ?", 0.0))
        whisper.transcrire(modele, np.zeros(16000 * 10, np.float32))
        self.assertEqual(len(modele.recentes), 0)
        self.assertEqual(len(modele.mesures), 1)

    def test_hallucination_toujours_ecartee(self):
        modele = self.modele((" Sous-titres réalisés par la communauté d'Amara.org", 0.1))
        self.assertEqual(whisper.transcrire(modele, np.zeros(16000, np.float32))[0], "")

    def test_reglages_de_whisper_inchanges(self):
        modele = self.modele((" Covas", 0.0))
        whisper.transcrire(modele, np.zeros(16000, np.float32), "amorce")
        options = modele.model.transcribe.call_args.kwargs
        self.assertEqual((options["no_speech_threshold"], options["initial_prompt"], options["language"]),
                         (0.6, "amorce", "fr"))


# =====================================================================
#  RAPPORT DE DIAGNOSTIC : EN JEU / HORS JEU
# =====================================================================
class DiagnosticEnJeu(unittest.TestCase):
    def setUp(self):
        from module import diagnostic
        self.diagnostic = diagnostic
        self.correctif = mock.patch.object(diagnostic, "ecrire_bientot", lambda *a: None)
        self.correctif.start()
        self.avant = (list(diagnostic._phrases), {k: list(v) for k, v in diagnostic._temps.items()})
        diagnostic._phrases.clear()
        for liste in diagnostic._temps.values():
            liste.clear()

    def tearDown(self):
        self.diagnostic._phrases.clear()
        self.diagnostic._phrases.extend(self.avant[0])
        for cle, valeurs in self.avant[1].items():
            self.diagnostic._temps[cle][:] = valeurs
        self.correctif.stop()

    def test_resume_en_jeu_et_hors_jeu(self):
        d = self.diagnostic
        for temps in (0.3, 0.4, 0.35):
            d.phrase(1.5, temps, "Covas, quelle heure est-il ?", "conversation heure", jeu=False)
        for temps in (1.2, 2.5, 3.1, 0.9):
            d.phrase(1.5, temps, "Covas, sors le train", "commande train_atterrissage", jeu=True)
        d.phrase(1.5, 0.0, "", "abandonnée", jeu=True)                  # sans transcription : pas comptée
        texte = d.texte()
        self.assertIn("en jeu (jeu au premier plan) : 4 phrases, médiane 1,85 s, maximum 3,10 s, "
                      "plus de 2 s : 2", texte)
        self.assertIn("hors jeu : 3 phrases, médiane 0,35 s, maximum 0,40 s, plus de 2 s : 0", texte)
        self.assertIn("· 2.50 s · en jeu · « Covas, sors le train » -> commande train_atterrissage", texte)

    def test_lieu_inconnu(self):
        self.diagnostic.phrase(1.0, 0.2, "Covas", "mot de réveil seul")
        texte = self.diagnostic.texte()
        self.assertIn("· 0.20 s · ? · « Covas »", texte)
        self.assertNotIn("Temps de transcription de la session", texte)


# =====================================================================
#  PRIORITÉ SUR LA CARTE (Windows)
# =====================================================================
class Priorite(unittest.TestCase):
    def test_haute_acceptee(self):
        demandes = []
        self.assertEqual(priorite.demander(lambda p, v: demandes.append(v) or 0, -1), "haute")
        self.assertEqual(demandes, [4])

    def test_haute_refusee_puis_au_dessus_de_la_normale(self):
        statuts = [0xC0000022 - 2 ** 32, 0]          # STATUS_ACCESS_DENIED (NTSTATUS signé), puis accepté
        resultat = priorite.demander(lambda p, v: statuts.pop(0), -1)
        self.assertEqual(resultat, "au-dessus de la normale (haute refusée : 0xC0000022)")

    def test_tout_refuse(self):
        self.assertTrue(priorite.demander(lambda p, v: 1, -1).startswith("inchangée"))

    @unittest.skipIf(os.name == "nt", "hors Windows seulement")
    def test_hors_windows(self):
        self.assertEqual(priorite.priorite_gpu(), "sans objet (hors Windows)")
        self.assertFalse(priorite.priorite_fil())


# =====================================================================
#  « COVAS » ENTENDU DE TRAVERS
# =====================================================================
class ReveilApproche(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(DOSSIER_BACKEND, "data", "barks.json"), encoding="utf-8") as f:
            cls.barks = json.load(f)
        cls.ignorees = {"mots_reveil", "politesse"}

    def approche(self, texte):
        return comprehension.reveil_approche(texte, self.barks, self.ignorees)

    def test_premier_mot_proche_et_ordre_clair(self):
        self.assertEqual(self.approche("Canvas, ouvre la soute."), "Covas, ouvre la soute.")
        self.assertEqual(self.approche("Hé Calvas, mets les NVG"), "Covas, mets les NVG")

    def test_refus(self):
        for texte in ("Kevin, sors le train", "Cobra, sors le train", "Coach, sors le train",
                      "Canvas, c'est joli", "Canvas", "Nova, sors le train",
                      "Canvas, tu peux sortir le train tout à l'heure quand on sera arrivés là-bas"):
            self.assertIsNone(self.approche(texte), texte)

    def test_variantes_corrigees(self):
        for texte in ("Kovasse, sors le train", "Cobasse, sors le train", "Co vas, sors le train"):
            self.assertEqual(comprehension.normaliser(texte), "covas sors le train", texte)
        for mot in ("cobaye", "coca", "covalent", "cobalt"):
            self.assertEqual(comprehension.normaliser(mot), mot)


if __name__ == "__main__":
    unittest.main()
