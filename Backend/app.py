"""
app.py — Application COVAS (fenêtre native, plus de navigateur).

Au lancement, la fenêtre affiche l'écran d'accueil (Frontend/interface.html?app) : le COVAS
n'est PAS encore actif (ni modèle vocal, ni micro, ni touches). Le bouton central appelle
Api.activer() : main.demarrer() tourne alors dans un thread, chaque étape du démarrage est
affichée à l'écran, puis l'interface devient le panneau de contrôle (liaison WebSocket
habituelle, voir module/interface/serveur_ws.py).

Lancement : COVAS.exe (application partagée, voir construire_application.py) ou COVAS.bat (sources).
Pas de console : les problèmes sont écrits dans data/covas.log.
Variable COVAS_DEBUG=1 : ouvre les outils de développement de la fenêtre.
"""
import json
import logging
import os
import shutil
import socket
import sys
import threading
import time

DOSSIER_BACKEND = os.path.dirname(os.path.abspath(__file__))
DOSSIER_FRONTEND = os.path.join(os.path.dirname(DOSSIER_BACKEND), "Frontend")
TITRE = "COVAS — Assistance de bord"      # même titre que macros.TITRE_INTERFACE
# Liaison du panneau (module/interface/serveur_ws.py) : port de data/config.toml [second_ecran]
PORT_PAGE = 8766                          # serveur local de la page
DOSSIER_PROFIL = os.path.join(DOSSIER_BACKEND, "data", "fenetre")   # profil WebView2 (préférences)
JOURNAL = os.path.join(DOSSIER_BACKEND, "data", "covas.log")
DELAI_FERMETURE = 5                       # secondes au plus pour fermer proprement
# Nom réservé tant que l'application tourne : l'installateur d'une mise à jour attend qu'il disparaisse
# (distribution/covas.iss, /ATTENDRE) avant de remplacer les fichiers
VERROU_APPLICATION = "COVAS_Assistance_de_bord"

sys.path.insert(0, DOSSIER_BACKEND)


def _sous_programme(arguments):
    """COVAS.exe --studio / --audio-sortie : parties du COVAS lancées dans un processus à part
    (voir module/programme.py). Ne rend pas la main."""
    if arguments[:1] == ["--audio-sortie"]:
        from module.son import audio_sortie
        sys.exit(audio_sortie.principal(arguments[1:]))
    if arguments[:1] == ["--studio"]:
        import studio_vocal
        studio_vocal.principal(arguments[1:])
        sys.exit()
    if arguments[:1] == ["--verifier-voix"]:
        # Diagnostic sans micro : charge Whisper et écrit où il tourne (COVAS.exe --verifier-voix > voix.txt)
        logging.basicConfig(stream=sys.stdout, level=logging.WARNING)
        from module.son import whisper
        from module.son import priorite
        modele = whisper.charger(print)
        print(f"Modèle vocal prêt : {modele.choix.resume()} (essai {modele.essai:.2f} s)")
        print(f"  raison : {modele.choix.raison}")
        print(f"  carte : {modele.description_carte()}")
        print(f"  priorité sur la carte : {priorite.etat_gpu() or 'non demandée'}")
        if whisper.etat_carte(modele.choix):
            print(f"  état de la carte : {whisper.etat_carte(modele.choix)}")
        if modele.allegement:
            print(f"  allégé en jeu : {modele.allegement}")
        for essai in modele.choix.secours:
            print(f"  écarté : {essai}")
        # Détecteur de voix de l'écoute (Silero, onnxruntime) : sans lui, le COVAS ne s'active pas
        import numpy as np
        from module.son import capture
        detecteur = capture.Detecteur()
        silence = detecteur(np.zeros(capture.TRAME, np.float32))
        print(f"Détecteur de voix prêt (silence : {silence:.2f})")
        sys.exit()


if __name__ == "__main__" and len(sys.argv) > 1:
    _sous_programme(sys.argv[1:])

import webview  # noqa: E402

from module import programme  # noqa: E402
from module.son import audio, ecoute  # noqa: E402  (légers : ni micro, ni touches)
from module.interface import plans, reglages  # noqa: E402
from module.interface.serveur_ws import port_configure  # noqa: E402
from module.studio.pont_studio import PontStudio  # noqa: E402

_log = logging.getLogger("covas")
DOSSIER_PLANS = os.path.join(DOSSIER_FRONTEND, "vaisseaux")
TITRE_STUDIO = "COVAS — Studio vocal"     # fenêtre de STUDIO VOCAL.bat


class Api:
    """Fonctions appelables depuis la page : window.pywebview.api.<nom>()."""

    def __init__(self):
        self._fenetre = None
        self._verrou = threading.Lock()
        self._etat = "veille"          # veille -> activation -> actif (ou retour en veille si erreur)
        self._pauses = set()           # ce qui suspend l'écoute du COVAS : studio, test du micro
        self._pont = PontStudio(programme.commande("studio", "--service"))

    def _pousser(self, texte, etat="etape"):
        """Envoie une étape du démarrage à l'écran d'accueil."""
        if etat == "pret":
            self._etat = "actif"
        message = json.dumps({"texte": texte, "etat": etat}, ensure_ascii=False)
        try:
            self._fenetre.evaluate_js(f"window.COVAS_ACCUEIL && window.COVAS_ACCUEIL.recevoir({message})")
        except Exception:
            pass

    def _activation(self):
        try:
            # Un autre COVAS (autre fenêtre, autre copie de l'application...) tient déjà la liaison :
            # deux COVAS écouteraient le même micro et appuieraient deux fois sur les touches.
            port = port_configure()
            if not _port_libre(port):
                raise RuntimeError(f"un autre COVAS est déjà lancé (port {port} occupé). "
                                   "Ferme-le, puis réessaie.")
            self._pousser("Chargement des modules de bord")
            import main                             # importe macros, actions... (pas avant le clic)
            main.demarrer(progression=self._pousser)     # ne rend la main qu'à l'arrêt
        except BaseException as erreur:            # SystemExit compris : la fenêtre doit le dire
            _log.exception("Activation ou arrêt du COVAS")
            actif = self._etat == "actif"
            self._etat = "veille"
            self._pousser(("COVAS arrêté : " if actif else "Activation impossible : ")
                          + (str(erreur) or type(erreur).__name__), "erreur")

    def activer(self):
        """Bouton central de l'écran d'accueil. Renvoie l'état après l'appel."""
        with self._verrou:
            if self._etat == "veille":
                self._etat = "activation"
                threading.Thread(target=self._activation, name="COVAS", daemon=True).start()
            return self._etat

    def etat(self):
        return self._etat

    def plein_ecran(self):
        """F11 dans la fenêtre : quitte ou retrouve le plein écran."""
        self._fenetre.toggle_fullscreen()

    def quitter(self):
        """Bouton Quitter de l'interface. La suite de la fermeture est dans lancer()."""
        threading.Thread(target=self._fermer_fenetre, name="Fermeture", daemon=True).start()
        return True

    def _fermer_fenetre(self):
        time.sleep(0.1)                 # laisse la réponse repartir vers la page
        try:
            self._fenetre.destroy()
        except Exception:
            _log.exception("Fermeture")
        time.sleep(DELAI_FERMETURE)     # la fenêtre ne s'est pas fermée : on ne reste pas bloqué
        _fermer_proprement(self)
        os._exit(0)

    # --- Réglages (icône d'engrenage) -------------------------------------
    def reglages_lire(self):
        return reglages.document()

    def reglages_ecrire(self, document):
        """Réglages changés sur l'écran d'accueil (COVAS en veille : pas encore de liaison)."""
        if self._etat != "veille":
            return {"reglages": reglages.document(),
                    "erreur": "COVAS en cours de démarrage : réessaie dans un instant"}
        nouveau, erreur = reglages.enregistrer(document)
        return {"reglages": nouveau, "erreur": erreur}

    def _suspendre_ecoute(self, raison):
        with self._verrou:
            self._pauses.add(raison)
            ecoute.PAUSE.set()

    def _reprendre_ecoute(self, raison):
        with self._verrou:
            self._pauses.discard(raison)
            if not self._pauses:
                ecoute.PAUSE.clear()

    # --- Son (Réglages > Son) ---------------------------------------------
    def audio_lister(self):
        return audio.peripheriques()

    def audio_tester_sortie(self, nom=None, volume=100):
        return audio.tester_sortie(nom, volume)

    def audio_micro_demarrer(self, nom=None):
        """Test du micro : le COVAS n'écoute pas, ce qu'on dit au test n'est pas un ordre."""
        self._suspendre_ecoute("test_micro")
        resultat = audio.TEST_MICRO.demarrer(nom, apres=lambda: self._reprendre_ecoute("test_micro"))
        if resultat.get("erreur"):
            self._reprendre_ecoute("test_micro")
        return resultat

    def audio_micro_niveau(self):
        return audio.TEST_MICRO.niveau()

    def audio_micro_arreter(self):
        resultat = audio.TEST_MICRO.arreter()
        self._reprendre_ecoute("test_micro")
        return resultat

    def studio_ouvrir(self):
        """Onglet Studio affiché : lance le studio et met l'écoute du COVAS en pause."""
        if _fenetre_ouverte(TITRE_STUDIO):
            return {"erreur": "Le studio vocal est déjà ouvert dans sa propre fenêtre. "
                              "Ferme-la pour l'utiliser ici."}
        try:
            self._pont.demarrer()
        except OSError as erreur:
            return {"erreur": f"Studio vocal impossible à lancer ({erreur})"}
        self._suspendre_ecoute("studio")
        return {"ok": True}

    def studio_appel(self, nom, args=None):
        return self._pont.appeler(nom, args or [])

    def studio_veille(self):
        """Onglet quitté : le micro du studio se coupe, le COVAS réécoute."""
        self._reprendre_ecoute("studio")
        return self._pont.appeler("veille") if self._pont.actif else {"ok": True}

    def studio_fermer(self):
        self._reprendre_ecoute("studio")
        self._pont.arreter()
        return {"ok": True}

    def ouvrir_diagnostic(self):
        """Clic sur l'état du micro : ouvre data/diagnostic.txt (à envoyer quand quelque chose cloche)."""
        try:
            from module import diagnostic
            if diagnostic._infos:               # COVAS activé : rapport à jour à la seconde près
                diagnostic.ecrire()
            elif not os.path.exists(diagnostic.CHEMIN):  # sinon, on garde celui de la dernière session
                diagnostic.noter("Version", note="COVAS pas encore activé")
                diagnostic.ecrire()
            os.startfile(diagnostic.CHEMIN)
            return {"ok": True}
        except OSError as erreur:
            return {"erreur": f"rapport impossible à ouvrir ({erreur})"}

    def temps_reaction(self):
        """Réglages > Réactivité (Frontend/reactivite.html) : mesures de cette session et des précédentes."""
        from module import chrono
        return chrono.lire()

    # --- Mises à jour (écran d'accueil) : voir module/mise_a_jour.py -----------
    def maj_verifier(self, forcer=False):
        """Au lancement (forcer=False) : seulement si config.toml le permet. Bouton de l'accueil : toujours."""
        from module import config, mise_a_jour
        if not forcer and not config.valeur("mises_a_jour", "verifier"):
            locale = mise_a_jour.version_locale()
            return {"etat": "coupe" if locale else "sources",
                    "version_locale_lisible": mise_a_jour.lisible(locale["version"]) if locale else None}
        return mise_a_jour.verifier(forcer=bool(forcer))

    def maj_ignorer(self, version):
        from module import mise_a_jour
        return mise_a_jour.ignorer(version)

    def maj_telecharger(self):
        from module import mise_a_jour
        return mise_a_jour.TELECHARGEMENT.demarrer()

    def maj_progression(self):
        from module import mise_a_jour
        return mise_a_jour.TELECHARGEMENT.progression()

    def maj_annuler(self):
        from module import mise_a_jour
        return mise_a_jour.TELECHARGEMENT.annuler()

    def maj_installer(self):
        """Lance l'installateur puis ferme le COVAS : l'installateur le rouvrira."""
        from module import mise_a_jour
        resultat = mise_a_jour.installer()
        if resultat.get("ok"):
            self.quitter()
        return resultat

    def maj_page(self):
        """Ouvre la page de téléchargement dans le navigateur."""
        import webbrowser
        from module import mise_a_jour
        webbrowser.open(mise_a_jour.PAGE)
        return {"ok": True}

    def installer_plan(self, identifiant, contenu):
        """Bouton de l'atelier : remplace le plan du vaisseau (l'ancien est mis de côté)."""
        try:
            return plans.installer(DOSSIER_PLANS, identifiant, contenu)
        except ValueError as erreur:
            return {"erreur": str(erreur)}
        except OSError as erreur:
            return {"erreur": f"écriture impossible ({erreur})"}


def _nettoyer(api):
    """Ne laisse ni touche enfoncée dans le jeu, ni studio vocal en arrière-plan.
    macros n'est utilisé que s'il est déjà chargé : son import peut écrire le fichier de touches."""
    try:
        audio.TEST_MICRO.arreter()
    except Exception:
        _log.exception("Fermeture")
    macros = sys.modules.get("module.pilotage.macros")
    if macros:
        try:
            macros.STOP.set()           # un appui en cours se termine et relâche sa touche
            time.sleep(0.1)
            macros.relacher_tout()
        except Exception:
            _log.exception("Fermeture")
    chrono = sys.modules.get("module.chrono")
    if chrono:
        chrono.ecrire()             # mesures des dernières secondes
    try:
        api._pont.arreter()
    except Exception:
        _log.exception("Fermeture")


def _fermer_proprement(api):
    """Nettoyage avec une limite de temps : la fermeture ne doit jamais rester bloquée."""
    nettoyage = threading.Thread(target=_nettoyer, args=(api,), name="Nettoyage", daemon=True)
    nettoyage.start()
    nettoyage.join(DELAI_FERMETURE)


def _vider_cache_page():
    """Sans cela, WebView2 peut remettre d'anciennes versions de l'interface après une mise à jour :
    le serveur de pywebview ne lui demande pas de les revérifier. Préférences conservées."""
    profil = os.path.join(DOSSIER_PROFIL, "EBWebView", "Default")
    for dossier in ("Cache", "Code Cache"):
        shutil.rmtree(os.path.join(profil, dossier), ignore_errors=True)


def _fenetre_ouverte(titre):
    if os.name != "nt":
        return False
    import ctypes
    return bool(ctypes.windll.user32.FindWindowW(None, titre))


def _ecran_secondaire():
    """L'écran qui n'est pas le principal (le principal a toujours son coin en 0,0 sous
    Windows). Plusieurs écrans secondaires : le plus grand. Un seul écran : celui-là."""
    ecrans = list(webview.screens)
    secondaires = [e for e in ecrans if (e.x, e.y) != (0, 0)]
    if secondaires:
        return max(secondaires, key=lambda e: e.width * e.height)
    return ecrans[0] if ecrans else None


def _port_libre(port):
    """True si aucun programme n'écoute sur ce port de ce PC (IPv4 comme IPv6)."""
    # Windows laisse réserver 127.0.0.1 alors qu'un autre COVAS écoute sur toutes les cartes réseau
    # (second écran) : on demande d'abord si quelqu'un répond.
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return False
    except OSError:
        pass
    for famille, hote in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        with socket.socket(famille) as essai:
            try:
                essai.bind((hote, port))
            except OSError as erreur:
                if famille == socket.AF_INET6 and erreur.errno == 10049:   # pas d'IPv6 sur ce PC
                    continue
                return False
    return True


def _port_page():
    """Port du petit serveur local qui sert Frontend/ à la fenêtre. Toujours le même si
    possible : les préférences de l'interface (vue choisie...) sont liées à l'adresse."""
    return PORT_PAGE if _port_libre(PORT_PAGE) else None   # pris : pywebview en choisit un autre


def _ramener_fenetre_existante():
    """Application déjà ouverte : on ramène sa fenêtre devant et on renvoie True.
    (Deux fenêtres ne peuvent pas partager le même profil WebView2.)"""
    if os.name != "nt":
        return False
    import ctypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    fenetre = user32.FindWindowW(None, TITRE)
    if not fenetre:
        return False
    fenetre = ctypes.c_void_p(fenetre)
    if user32.IsIconic(fenetre):
        user32.ShowWindow(fenetre, 9)              # restaure la fenêtre réduite
    user32.keybd_event(0x12, 0, 0, 0)              # Alt : lève le verrou de SetForegroundWindow
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(fenetre)
    return True


def _reserver_nom():
    """Signale aux installateurs que le COVAS tourne (libéré par Windows à la fermeture)."""
    if os.name != "nt":
        return None
    import ctypes
    return ctypes.windll.kernel32.CreateMutexW(None, False, VERROU_APPLICATION)


def _ouvrir_journal():
    """Pas de console : les problèmes (et les erreurs imprévues des threads) vont dans data/covas.log."""
    os.makedirs(os.path.dirname(JOURNAL), exist_ok=True)
    journal = open(JOURNAL, "w", encoding="utf-8", buffering=1)
    sys.stderr = journal
    if sys.stdout is None:                  # .exe ou pythonw : une bibliothèque qui écrit ne doit pas planter
        sys.stdout = open(os.devnull, "w")
    logging.basicConfig(stream=journal, level=logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s : %(message)s", datefmt="%d/%m %H:%M:%S")


def lancer():
    if _ramener_fenetre_existante():
        return
    _ouvrir_journal()
    verrou = _reserver_nom()      # noqa: F841  (gardé jusqu'à la fin du programme)
    _vider_cache_page()
    api = Api()
    # Servie en http (et non en file://) : WebView2 garde ainsi le « ?app » de l'adresse.
    # ws= : port de la liaison, réglable dans data/config.toml
    page = os.path.join(DOSSIER_FRONTEND, "interface.html") + f"?app&ws={port_configure()}"
    # Toujours en plein écran sur l'écran secondaire (le jeu reste sur le principal).
    # La fenêtre est d'abord centrée sur cet écran : le plein écran prend l'écran où elle se trouve.
    ecran = _ecran_secondaire()
    largeur, hauteur = (min(1600, ecran.width), min(900, ecran.height)) if ecran else (1600, 900)
    fenetre = webview.create_window(TITRE, url=page, js_api=api, background_color="#070403",
                                    width=largeur, height=hauteur, min_size=(1100, 650),
                                    screen=ecran, fullscreen=True, text_select=True)
    api._fenetre = fenetre
    webview.start(gui="edgechromium", debug=os.environ.get("COVAS_DEBUG") == "1",
                  http_server=True, http_port=_port_page(), private_mode=False,
                  storage_path=DOSSIER_PROFIL)
    # Fenêtre fermée (bouton Quitter, Alt+F4...) : on coupe tout (micro, audio, journaux...)
    _fermer_proprement(api)
    os._exit(0)


if __name__ == "__main__":
    lancer()
