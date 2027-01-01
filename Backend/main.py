"""
main.py — Cœur du COVAS : modèle vocal, écoute du micro, commandes et répliques.

Lancé par l'application (app.py) au clic sur le bouton central : rien de lourd n'est chargé
à l'import. Les problèmes sont écrits dans data/covas.log (voir app.py), et un rapport lisible
dans data/diagnostic.txt (module/diagnostic.py).

Écoute : le micro reste ouvert en permanence (module/son/capture.py) ; chaque phrase est transcrite
par Whisper (module/son/whisper.py, réglage choisi selon la carte graphique), puis comprise
(module/dialogue/conversation.py et jetons.py). Ce qui a été entendu s'affiche dans l'interface.
Édition « alertes » (module/edition.py) : ni micro ni modèle vocal, le reste fonctionne.
"""
import asyncio
import json
import logging
import os
import time

from module.pilotage.actions import executer_commande, surveiller_reactions, programme_en_cours
from module.dialogue.cerveau import obtenir_chemin_audio
from module.pilotage import macros
from module.pilotage import touches
from module.jeu import lecteur_logs as logs
from module.jeu.lecteur_logs import DOSSIER_ED, surveiller_logs, surveiller_status_json, surveiller_fichiers_auxiliaires
from module.son.voix import generer_et_jouer_voix
from module.son import sons
from module.son import whisper
from module.dialogue import conversation, jetons
from module.son import ecoute as pause_ecoute
from module import chrono, config, diagnostic, edition
from module.interface import reglages
from module.interface import serveur_ws
from module.interface.serveur_ws import demarrer_serveur_web
from module.dialogue.comprehension import (contient_reveil, est_reveil_seul, normaliser, reveil_approche,
                                          vocabulaire_pour_whisper)
from module.son import capture, priorite

_log = logging.getLogger(__name__)

DOSSIER_BACKEND = os.path.dirname(os.path.abspath(__file__))

# Clés de barks.json qui ne sont pas des commandes
CLES_IGNOREES = {"mots_reveil", "politesse"}
ATTENTE_APRES_REVEIL = 7      # s : après « Covas » seul, la phrase suivante est un ordre (sans « Covas »)
PHRASE_PERIMEE = 15           # s : une phrase restée en attente plus longtemps est abandonnée
SILENCE_AVANT_INITIATIVE = 8  # s de silence au micro avant que le COVAS prenne la parole de lui-même


# Formules de politesse : on les repère, puis on les retire de la phrase pour qu'elles
# ne gênent jamais la reconnaissance de la commande (« active le FSD s'il te plaît »).
FORMULES_POLITESSE = ("s'il te plaît", "s'il te plait", "s'il te plaîs", "s'il vous plaît",
                      "s'il vous plait", "si il te plaît", "si te plaît", "steuplaît",
                      "stp", "svp")


def separer_politesse(texte):
    """Renvoie (phrase sans la formule de politesse, True si le commandant a été poli)."""
    texte = texte.replace("’", "'").replace("`", "'")     # apostrophes de Whisper
    poli = False
    for formule in FORMULES_POLITESSE:
        if formule in texte:
            poli = True
            texte = texte.replace(formule, " ")
    return " ".join(texte.split()), poli


# Remplis par initialiser() : rien de lourd (modèle vocal, micro) n'est chargé à l'import,
# pour que l'application (app.py) s'ouvre tout de suite et n'active le COVAS qu'au clic.
barks = {}
MOTS_REVEIL = []
PROMPT_WHISPER = ""
modele_vocal = None
ecoute = None                   # capture.Ecoute : None dans l'édition « alertes »


def _signaler(progression, texte, etat="etape"):
    """Transmet une étape du démarrage à l'écran d'accueil de l'application (s'il y en a un)."""
    if progression:
        try:
            progression(texte, etat)
        except Exception:
            pass


def initialiser(progression=None):
    """Charge les répliques, le modèle vocal et prépare l'écoute du micro.
    `progression(texte, etat)` : rappel facultatif pour l'écran d'accueil."""
    global barks, MOTS_REVEIL, PROMPT_WHISPER, modele_vocal, ecoute

    # --- CONFIGURATION (data/config.toml, modifiable à la main) ---
    config.preparer()
    infos = edition.infos()
    diagnostic.noter("Version", edition=infos["nom"], reconnaissance_vocale="oui" if infos["voix"] else "non")

    # --- CHARGEMENT DES RÉPLIQUES ET PARAMÈTRES (BARKS) ---
    _signaler(progression, "Indexation des répliques")
    chemin_barks = os.path.join(DOSSIER_BACKEND, "data", "barks.json")
    with open(chemin_barks, "r", encoding="utf-8") as fichier:
        barks = json.load(fichier)
    reglages.lier_commandes(barks)      # modes d'énergie créés dans l'interface

    # Conversations RP (data/conversations.json) et compréhension par jetons : vérifiées au démarrage
    _signaler(progression, "Chargement des conversations")
    try:
        for erreur in conversation.charger(actions=barks):
            _log.warning(f"conversations.json : {erreur}")
    except (OSError, ValueError) as erreur:
        _log.warning(f"conversations.json illisible : {erreur}")
    try:
        for erreur in jetons.charger(actions=barks, sujets=conversation._charge()["sujets"]):
            _log.warning(f"jetons.json : {erreur}")
    except (OSError, ValueError) as erreur:
        _log.warning(f"jetons.json illisible : {erreur}")

    MOTS_REVEIL = barks["mots_reveil"]["mots_cles"]

    if not edition.reconnaissance_vocale():
        _signaler(progression, "Version alertes : pas de reconnaissance vocale")
        return

    # --- RECONNAISSANCE VOCALE (WHISPER) ---
    modele_vocal = whisper.charger(lambda texte: _signaler(progression, texte))
    choix = modele_vocal.choix
    diagnostic.noter("Modèle vocal", reglage=choix.resume(), raison=choix.raison,
                     carte=modele_vocal.description_carte(),
                     priorite_sur_la_carte=priorite.etat_gpu() or "non demandée",
                     essai_de_vitesse=f"{modele_vocal.essai:.2f} s",
                     essais_rejetes="; ".join(choix.secours) or "aucun",
                     allege_en_jeu=modele_vocal.allegement or "non")
    etat = whisper.etat_carte(choix)
    if etat:
        diagnostic.noter("Modèle vocal", carte_au_demarrage=etat)
    if getattr(modele_vocal.model, "etat_priorite", None):     # whisper-server (cartes AMD)
        diagnostic.noter("Modèle vocal", priorite_de_whisper_server=modele_vocal.model.etat_priorite)
    if choix.device == "cpu":
        _signaler(progression, f"Reconnaissance vocale sur le processeur ({choix.raison})", "attention")
    PROMPT_WHISPER = vocabulaire_pour_whisper(barks)

    # --- ÉCOUTE DU MICRO (en continu, découpée en phrases) ---
    _signaler(progression, "Ouverture du micro")
    ecoute = capture.Ecoute()
    ecoute.demarrer()


class CovasBackend:
    def __init__(self, progression=None):
        self.progression = progression    # écran d'accueil de l'application (app.py)
        self.tts_queue = chrono.FileSuivie()        # files qui transmettent la mesure du temps de réaction
        self.action_queue = chrono.FileSuivie()
        # Le COVAS parle-t-il ? (sa voix peut revenir dans le micro par les haut-parleurs)
        self.parole = {"en_cours": False, "fin": 0.0}
        self.phrases_en_cours = 0       # phrases du commandant en cours de traitement
        self.derniere_voix = 0.0        # fin de la dernière phrase entendue au micro (même pas pour lui)
        self.etat_ecoute = None
        self.panne_annoncee = False     # modèle vocal en panne sans réglage de rechange : dit une fois

    async def tache_lecture_audio(self):
        while True:
            texte_a_dire = await self.tts_queue.get()
            self.parole["en_cours"] = True
            try:
                with self.tts_queue.suivre("File des répliques"):
                    await generer_et_jouer_voix(texte_a_dire)
            finally:
                self.parole.update(en_cours=False, fin=time.monotonic())
                self.tts_queue.task_done()

    def a_parle_depuis(self, instant):
        """True si le COVAS parlait à un moment depuis `instant` (time.monotonic)."""
        return self.parole["en_cours"] or self.parole["fin"] > instant or not self.tts_queue.empty()

    def occupe(self):
        """Le COVAS ne lance pas de conversation pendant qu'on lui parle ou qu'il parle, ni
        pendant que le commandant parle à quelqu'un d'autre : il attend son tour."""
        en_phrase = ecoute is not None and ecoute.decoupeur is not None and ecoute.decoupeur.en_phrase
        return (pause_ecoute.PAUSE.is_set()      # studio vocal ouvert : on ne parle pas sur une prise
                or self.phrases_en_cours > 0 or self.parole["en_cours"] or not self.tts_queue.empty()
                or not self.action_queue.empty()
                or en_phrase or time.monotonic() - self.derniere_voix < SILENCE_AVANT_INITIATIVE)

    # --- Conversations -------------------------------------------------------
    async def dire_et_attendre(self, chemin):
        await self.tts_queue.put(chemin)
        await self.tts_queue.join()

    async def afficher_covas(self, texte, detail=None):
        await logs.dialogue("COVAS", texte, detail)

    async def commander(self, commande):
        """Commande lancée par une réplique (« oui » -> rapport d'avarie, ravitaillement...)."""
        action, _, texte = commande.partition("|")
        await self.action_queue.put((action, texte, False))
        await self.action_queue.join()

    async def jouer_replique(self, replique):
        await conversation.jouer(replique, logs.ETAT, dire=self.dire_et_attendre,
                                 afficher=self.afficher_covas, commander=self.commander)

    async def traiter_phrase(self, texte, reveil=True, debut_ecoute=None):
        """Phrase du commandant (micro ou interface) : commande, conversation, ou rien.
        reveil=False : phrase dite sans « Covas », acceptée seulement si le COVAS attend
        une réponse. debut_ecoute : instant où la phrase a commencé (écho de la voix du COVAS).
        Renvoie la décision (pour le diagnostic)."""
        self.phrases_en_cours += 1
        try:
            texte_min, poli = separer_politesse(texte.lower())
            echo = debut_ecoute is not None and self.a_parle_depuis(debut_ecoute)
            with chrono.etape("Compréhension", "comprehension"):
                decision = conversation.decider(texte_min, barks, CLES_IGNOREES, logs.ETAT,
                                                reveil=reveil, echo_possible=echo)
            if decision.type == "ignore":
                return decision

            if decision.type == "conversation":
                chrono.nommer(f"conversation:{decision.sujet}", texte.strip())
                await logs.dialogue("CMDR", texte.strip())
                await self.jouer_replique(decision.replique)
                return decision

            if decision.type == "commande":
                chrono.nommer(decision.action, texte.strip())
                await logs.dialogue("CMDR", texte.strip(), _libelle_commande(decision.action))
                await self.action_queue.put((decision.action, texte_min, poli))
                # On attend la fin de la commande et de la réponse avant de passer à la phrase suivante
                await self.action_queue.join()
                await self.tts_queue.join()
                return decision

            # Rien de reconnu : on le montre, pour que le commandant sache ce que le COVAS a entendu
            chrono.nommer("pas_compris", texte.strip())
            await logs.dialogue("CMDR", texte.strip(), "pas compris — " + (decision.raison or "aucun ordre reconnu"))
            if poli:
                await self.dire("commande_incomprise")
            return decision
        finally:
            self.phrases_en_cours -= 1

    async def question_ecrite(self, texte):
        """Phrase tapée dans l'interface : traitée comme si elle suivait « Covas »."""
        with chrono.mesurer("ecrit", jeu=jeu_au_premier_plan()):
            await self.traiter_phrase(texte)

    async def dire(self, *cles, poli=False):
        """Joue la première réplique disponible parmi les clés de barks.json données.
        Accepte aussi le chemin d'un son (.mp3, .wav)."""
        for cle in cles:
            if sons.est_son(cle) and sons.trouver(cle):
                await self.tts_queue.put(sons.trouver(cle))
                return True
            chemin = await obtenir_chemin_audio(cle, polite=poli)
            if chemin:
                await self.tts_queue.put(chemin)
                return True
        return False

    async def tache_execution_macros(self):
        """Exécute les commandes (voix ou boutons de l'interface), une à la fois."""
        while True:
            commande = await self.action_queue.get()
            action, texte, poli = commande if isinstance(commande, tuple) else (commande, "", False)
            bouton = not isinstance(commande, tuple)
            if "|" in action:          # bouton de l'interface : "chasseur|rappel"
                action, texte = action.split("|", 1)
            try:
                with self.action_queue.suivre("File des commandes"), chrono.etape("Commande", "commande"):
                    await executer_commande(action, texte, self.dire, poli)
                if bouton:
                    diagnostic.bouton(action, "exécuté")
            except Exception as erreur:
                _log.exception(f"Erreur pendant « {action} »")
                if bouton:
                    diagnostic.bouton(action, f"erreur : {erreur}")
                await logs.annoncer(f"Commande « {action} » interrompue par une erreur ({erreur})", "attention")
            finally:
                self.action_queue.task_done()

    def lancer_tache(self, coroutine, nom):
        """Lance une tâche de fond en gardant une référence dessus (sinon Python peut
        la supprimer en pleine exécution) et note son erreur si elle plante."""
        tache = asyncio.create_task(coroutine, name=nom)
        self.taches.add(tache)

        def fin_de_tache(finie):
            self.taches.discard(finie)
            if not finie.cancelled() and finie.exception():
                _log.error(f"La tâche « {nom} » s'est arrêtée", exc_info=finie.exception())

        tache.add_done_callback(fin_de_tache)
        return tache

    async def verifier_systemes(self, serveur_web):
        """Contrôle de démarrage. Si tout est bon, le COVAS annonce « systèmes opérationnels » ;
        sinon il affiche ce qui ne va pas, sans rien dire."""
        await asyncio.sleep(1.5)          # laisse le serveur web ouvrir son port, et le micro s'ouvrir
        problemes = []
        if serveur_web.done():
            problemes.append("serveur de l'interface arrêté (port déjà utilisé ?)")
        if not os.path.isdir(DOSSIER_ED):
            problemes.append(f"dossier des journaux du jeu introuvable ({DOSSIER_ED})")
        if not touches.ETAT["fichier"]:
            problemes.append("fichier de touches du jeu (.binds) introuvable")
        if ecoute is not None and ecoute.etat == "erreur":
            problemes.append(f"micro inaccessible ({ecoute.erreur})")
        conseil = getattr(getattr(modele_vocal, "choix", None), "conseil", None)
        if conseil:                         # pilote NVIDIA trop ancien : reconnaissance sur le processeur
            problemes.append(f"Reconnaissance vocale sur le processeur, plus lente en jeu. {conseil}.")
        if await asyncio.to_thread(macros.jeu_administrateur):
            problemes.append("Elite Dangerous est lancé en administrateur : Windows bloque les touches "
                             "du COVAS. Relance le jeu normalement (ou le COVAS en administrateur).")
        diagnostic.noter("Jeu", journaux=f"{DOSSIER_ED} ({'trouvé' if os.path.isdir(DOSSIER_ED) else 'INTROUVABLE'})",
                         touches=touches.ETAT["fichier"] or "INTROUVABLES")
        if ecoute is not None:
            son = reglages.audio()
            diagnostic.noter("Micro", nom=ecoute.micro or "?", taux=f"{ecoute.taux} Hz", etat=ecoute.etat,
                             sensibilite=f"{son['sensibilite']} %", appuyer_pour_parler=son["parler"] or "non",
                             priorite_du_fil="au-dessus de la normale" if getattr(ecoute, "priorite", False)
                             else "normale")

        reseau = serveur_ws.infos_second_ecran()
        if reseau["actif"] and not serveur_web.done():
            for adresse in reseau["adresses"][:1]:
                await logs.annoncer(f"Second écran : ouvre {adresse} sur le téléphone (même Wi-Fi)")

        if problemes:
            for probleme in problemes:
                _log.warning(f"Démarrage : {probleme}")
                _signaler(self.progression, probleme, "attention")
                await logs.annoncer(probleme, "attention")
            diagnostic.noter("Démarrage", problemes=" | ".join(problemes))
            _signaler(self.progression, "Systèmes dégradés — COVAS en ligne", "pret")
            return
        diagnostic.noter("Démarrage", problemes="aucun")
        _signaler(self.progression, "Système COVAS opérationnel", "pret")
        await self.dire("système_vocal_opérationnel")
        await self.tts_queue.join()

    async def signaler_ecoute(self, etat, **details):
        """État de l'écoute affiché dans l'interface (micro, phrase en cours d'analyse...)."""
        if etat == self.etat_ecoute and not details:
            return
        self.etat_ecoute = etat
        message = {"type": "ecoute", "etat": etat, "edition": edition.nom()}
        if ecoute is not None:
            message["micro"] = ecoute.micro
        if modele_vocal is not None:
            message["modele"] = modele_vocal.choix.resume()
            latence = modele_vocal.latence_moyenne()
            if latence is not None:
                message["latence"] = round(latence, 2)
            if getattr(modele_vocal, "allegement", None):
                message["allege"] = modele_vocal.allegement
        message.update(details)
        serveur_ws.retenir_ecoute(message)
        await serveur_ws.envoyer_donnees_web(message)

    async def surveiller_etat_ecoute(self):
        """L'interface voit si le micro écoute, est en pause ou en panne (vérifié 2 fois par seconde)."""
        while True:
            if ecoute is None:
                await self.signaler_ecoute("alertes")
                return
            await self.signaler_ecoute("pause" if pause_ecoute.PAUSE.is_set() else
                                       "erreur" if ecoute.etat == "erreur" else
                                       "parole" if ecoute.decoupeur and ecoute.decoupeur.en_phrase else "ecoute")
            await asyncio.sleep(0.5)

    async def transcrire(self, audio):
        """Phrase -> (texte, durée, erreur). Une erreur de la carte graphique (mémoire vidéo pleine,
        whisper-server arrêté...) n'arrête plus l'écoute : le COVAS passe au réglage suivant et
        réessaie la MÊME phrase, pour que l'ordre ne soit pas perdu."""
        try:
            texte, duree = await asyncio.to_thread(whisper.transcrire, modele_vocal, audio, PROMPT_WHISPER)
            return texte, duree, None
        except Exception as erreur:
            _log.exception("Transcription impossible")
            premiere = f"{type(erreur).__name__} : {str(erreur)[:150]}"
        if not await self.changer_modele(f"erreur de la carte ({premiere})", pour_erreur=True):
            return "", 0.0, premiere
        try:
            texte, duree = await asyncio.to_thread(whisper.transcrire, modele_vocal, audio, PROMPT_WHISPER)
            return texte, duree, None
        except Exception as erreur:
            _log.exception("Transcription impossible, même avec le réglage suivant")
            return "", 0.0, f"{type(erreur).__name__} : {str(erreur)[:150]}"

    async def changer_modele(self, raison, pour_erreur=False):
        """Passe à un réglage plus léger du modèle vocal (whisper.alleger), le dit dans l'interface
        et le note au diagnostic. True si le modèle a changé."""
        global modele_vocal
        ancien = modele_vocal
        if not isinstance(ancien, whisper.Modele):
            return False
        await self.signaler_ecoute("reglage")
        etat = await asyncio.to_thread(whisper.etat_carte, ancien.choix)
        if etat:
            raison = f"{raison} ; carte {etat}"
        charge = ancien.model
        nouveau = await asyncio.to_thread(whisper.alleger, ancien, raison, pour_erreur)
        self.etat_ecoute = None                 # l'interface doit recevoir le nouveau réglage
        if nouveau is None and pour_erreur and ancien.model is not None and ancien.model is not charge:
            # Rien d'autre ne fonctionne, mais le même réglage a pu être rechargé : la phrase est réessayée
            diagnostic.noter("Modèle vocal", recharge=f"même réglage rechargé ({raison})")
            await self.signaler_ecoute("ecoute")
            return True
        if nouveau is None:
            diagnostic.noter("Modèle vocal", dernier_essai_d_allegement=f"aucun réglage plus léger retenu ({raison})")
            if pour_erreur and not self.panne_annoncee:
                self.panne_annoncee = True
                await logs.annoncer("Reconnaissance vocale en panne : aucun réglage du modèle vocal ne fonctionne. "
                                    "Relance le COVAS ; si ça recommence, envoie le rapport de diagnostic.",
                                    "attention")
            await self.signaler_ecoute("ecoute")
            return False
        modele_vocal = nouveau
        diagnostic.noter("Modèle vocal", reglage=nouveau.choix.resume(), carte=nouveau.description_carte(),
                         essai_de_vitesse=f"{nouveau.essai:.2f} s", allege_en_jeu=nouveau.allegement)
        await logs.annoncer(f"Reconnaissance vocale allégée : {nouveau.choix.nom_modele}, "
                            f"{'processeur' if nouveau.choix.device == 'cpu' else 'carte graphique'} "
                            f"({'erreur de la carte graphique' if pour_erreur else 'réponses trop lentes en jeu'})",
                            "attention")
        await self.signaler_ecoute("ecoute")
        return True

    @staticmethod
    def chronometrer(phrase, en_jeu):
        """Mesure du temps de réaction (module/chrono.py), depuis le moment où le commandant s'est tu :
        le silence qui prouve la fin de la phrase fait partie de ce qu'il attend."""
        fin = chrono.depuis_monotonic(phrase.fin)
        tu = fin if phrase.fin_voix is None else chrono.depuis_monotonic(phrase.fin_voix)
        chrono.commencer("voix", debut=tu, jeu=en_jeu)
        if fin - tu >= chrono.ATTENTE_VISIBLE:
            chrono.ajouter("Silence de fin de phrase", "ecoute", tu, fin)
        if chrono.horloge() - fin >= chrono.ATTENTE_VISIBLE:
            chrono.ajouter("File des phrases", "attente", fin)

    async def boucle_ecoute(self):
        """Phrases du micro -> Whisper -> commande ou conversation."""
        if ecoute is None:                       # édition « alertes »
            await asyncio.Future()
        attente_ordre = 0.0                      # « Covas » seul : l'ordre suivant jusqu'à cet instant
        while True:
            chrono.terminer()                    # mesure de la phrase précédente, s'il y en a une
            # Le jeu occupe la carte au point de faire attendre le commandant : réglage plus léger,
            # mesuré sur place (après la phrase précédente, pour ne pas retarder son ordre)
            if whisper.trop_lent(modele_vocal) and config.valeur("voix", "alleger_en_jeu"):
                lentes = ", ".join(f"{t:.1f}" for t in modele_vocal.recentes).replace(".", ",")
                await self.changer_modele(f"réponses lentes en jeu : {lentes} s")
            phrase = await asyncio.to_thread(ecoute.phrase, 0.5)
            if phrase is None or pause_ecoute.PAUSE.is_set():
                continue
            en_jeu = jeu_au_premier_plan()          # diagnostic : temps de réponse en jeu / hors jeu
            self.derniere_voix = time.monotonic()   # quelqu'un parle : pas d'initiative tout de suite
            attente = time.monotonic() - phrase.fin
            if attente > PHRASE_PERIMEE:
                diagnostic.phrase(phrase.duree, 0.0, "", f"abandonnée (attendait depuis {attente:.0f} s)", attente,
                                  jeu=en_jeu)
                continue
            self.chronometrer(phrase, en_jeu)
            await self.signaler_ecoute("analyse")
            with chrono.etape("Transcription (Whisper)", "transcription"):
                texte, duree, erreur = await self.transcrire(phrase.audio)
            await self.signaler_ecoute("ecoute", derniere=texte, duree=round(duree, 2))
            if not texte or pause_ecoute.PAUSE.is_set():
                diagnostic.phrase(phrase.duree, duree, texte,
                                  f"erreur de transcription : {erreur}" if erreur else "rien entendu", attente,
                                  jeu=en_jeu)
                continue
            # « Covas » entendu de travers en tête d'un ordre clair (« Kovasse, sors le train »)
            if not phrase.appel and not contient_reveil(texte, MOTS_REVEIL):
                with chrono.etape("Recherche de « Covas »", "comprehension"):
                    texte = reveil_approche(texte, barks, CLES_IGNOREES, conversation.ordre_clair) or texte
            text_min = texte.lower()

            # Le micro reste ouvert pendant que le COVAS parle : sur haut-parleurs, il s'entend
            # lui-même (« Système COVAS opérationnel » contient « Covas » et « système »). Une phrase
            # commencée pendant qu'il parlait n'est gardée que si elle COMMENCE par « Covas »
            # (ou si elle a été dite touche « appuyer pour parler » enfoncée).
            debut_voix = phrase.debut + capture.AVANT
            if not phrase.appel and self.a_parle_depuis(debut_voix) and not commence_par_reveil(text_min):
                diagnostic.phrase(phrase.duree, duree, texte, "pendant que le COVAS parlait : écho ignoré", attente,
                                  jeu=en_jeu)
                continue

            if phrase.appel or contient_reveil(text_min, MOTS_REVEIL) or time.monotonic() < attente_ordre:
                if est_reveil_seul(text_min, MOTS_REVEIL):
                    # « Covas » seul : le COVAS répond, puis la phrase suivante est un ordre
                    chrono.nommer("mot_de_reveil", texte)
                    chemin_reveil = await obtenir_chemin_audio("mots_reveil")
                    if chemin_reveil:
                        await self.tts_queue.put(chemin_reveil)
                        await self.tts_queue.join()
                    attente_ordre = time.monotonic() + ATTENTE_APRES_REVEIL
                    diagnostic.phrase(phrase.duree, duree, texte, "mot de réveil seul", attente, jeu=en_jeu)
                    continue
                attente_ordre = 0.0
                # Commande ou conversation (voir module/dialogue/conversation.py). La politesse est
                # notée puis retirée : la commande est toujours exécutée.
                decision = await self.traiter_phrase(texte, debut_ecoute=phrase.debut)
            elif conversation.attend_reponse():
                # Le COVAS vient de poser une question : on peut lui répondre sans « Covas »
                decision = await self.traiter_phrase(texte, reveil=False, debut_ecoute=phrase.debut)
            else:
                diagnostic.phrase(phrase.duree, duree, texte, "sans « Covas » : ignorée", attente,
                                  jeu=en_jeu)
                continue
            diagnostic.phrase(phrase.duree, duree, texte, _resume_decision(decision), attente, jeu=en_jeu)

    async def boucle_principale(self):
        self.taches = set()
        _signaler(self.progression, "Lancement des sous-systèmes")
        # Le serveur de l'interface d'abord, pour que l'écran se connecte au plus vite
        serveur_web = self.lancer_tache(demarrer_serveur_web(self.action_queue), "serveur web")
        self.lancer_tache(self.tache_lecture_audio(), "lecture audio")
        self.lancer_tache(self.tache_execution_macros(), "macros")

        self.lancer_tache(surveiller_logs(self.tts_queue, obtenir_chemin_audio), "journal")
        self.lancer_tache(surveiller_status_json(), "Status.json")
        self.lancer_tache(surveiller_fichiers_auxiliaires(), "fichiers auxiliaires")
        self.lancer_tache(surveiller_reactions(self.dire), "réactions automatiques")
        # Conversations : phrases tapées dans l'interface, et le COVAS qui prend la parole
        serveur_ws.definir_questions(self.question_ecrite)
        conversation.configurer(programme_en_cours=programme_en_cours)
        logs.ecouter_evenements(conversation.observer_evenement)
        self.lancer_tache(conversation.surveiller_initiatives(logs.ETAT, self.jouer_replique,
                                                              self.occupe), "conversations")
        self.lancer_tache(self.surveiller_etat_ecoute(), "état de l'écoute")

        await self.verifier_systemes(serveur_web)
        diagnostic.ecrire()
        await asyncio.sleep(0.3)        # laisse les modules annoncer leur démarrage
        if ecoute is not None:
            ecoute.vider()              # ce qui a été dit pendant le démarrage n'est pas un ordre
        await self.boucle_ecoute()


def jeu_au_premier_plan():
    """True si Elite Dangerous a le clavier (Windows lui donne alors la priorité sur la carte
    graphique), False sinon, None si on ne peut pas savoir (hors Windows, essais)."""
    test = getattr(macros, "jeu_au_premier_plan", None)
    if test is None or os.name != "nt":
        return None
    try:
        return bool(test())
    except Exception:
        return None


def commence_par_reveil(texte):
    """La phrase commence-t-elle par « Covas » (« Hé Covas, ... ») ?"""
    return conversation.sans_reveil(normaliser(texte)) != normaliser(texte)


def _libelle_commande(action):
    """Ce qui s'affiche sous la phrase du commandant : « commande : train_atterrissage »."""
    return f"commande : {action}"


def _resume_decision(decision):
    if decision is None:
        return "?"
    if decision.type == "commande":
        return f"commande {decision.action} ({decision.raison})"
    if decision.type == "conversation":
        return f"conversation {decision.sujet} ({decision.raison})"
    return f"{decision.type} ({decision.raison})"


def demarrer(progression=None):
    """Active le COVAS : chargements, puis boucle d'écoute (ne rend la main qu'à l'arrêt)."""
    initialiser(progression)
    try:
        asyncio.run(CovasBackend(progression).boucle_principale())
    finally:
        if ecoute is not None:
            ecoute.arreter()
        diagnostic.ecrire()
        chrono.ecrire()
