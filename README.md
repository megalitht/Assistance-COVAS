# COVAS — Assistance de bord pour Elite Dangerous

COVAS est un assistant vocal de bord pour **Elite Dangerous**, écrit en Python. Il écoute le commandant au micro, comprend ses ordres en français, appuie sur les bonnes touches du jeu et lui répond avec des répliques enregistrées. Il lit en continu les journaux du jeu pour suivre l'état du vaisseau, annoncer ce qui se passe et l'afficher dans une interface holographique aux couleurs d'Elite.

> L'assistant n'est **pas génératif** : toutes ses réponses sont des répliques préenregistrées (voir `Backend/data/SCRIPT_VOIX.md` et `SCRIPT_CONVERSATIONS.md`).

## ⬇️ Télécharger le COVAS

**[→ Dernière version (page des téléchargements)](https://github.com/megalitht/Assistance-COVAS/releases/latest)** — rien d'autre à installer, ni Python ni bibliothèques.

| Ta carte graphique | Fichier(s) à télécharger | Taille |
|---|---|---|
| 🟢 **NVIDIA RTX** (2060, 3070, 4070…) — le plus juste | `Installer COVAS RTX.exe` **+** `Installer COVAS RTX-1.bin` **+** `Installer COVAS RTX-2.bin` (les trois dans le même dossier) | 3,0 Go |
| 🔴 **AMD Radeon** (RX 6600, 7800…) — reconnaissance vocale sur la carte (Vulkan) | `Installer COVAS AMD.exe` **+** `Installer COVAS AMD-1.bin` **+** `Installer COVAS AMD-2.bin` (les trois dans le même dossier) | 2,3 Go |
| 🟡 **GTX** (970, 1060, 1660…) ou **Intel** — léger et rapide | `Installer COVAS GTX.exe` | 1,6 Go |
| ⚪ **Sans reconnaissance vocale** — alertes, interface, boutons | `Installer COVAS Alertes.exe` | 0,1 Go |

Au premier démarrage, le COVAS mesure la vitesse du PC et choisit tout seul le meilleur réglage. Mode d'emploi complet : [`distribution/LISEZ-MOI.txt`](distribution/LISEZ-MOI.txt).

---

## Fonctionnalités

- **Commandes vocales** avec mot de réveil (« Covas… ») ou touche « appuyer pour parler », reconnaissance vocale locale via Whisper (`faster-whisper`). Le micro reste ouvert en continu, un détecteur de voix (Silero) découpe les phrases sans en manger le début, et le réglage du modèle (grand ou petit, carte graphique ou processeur) est **mesuré** au premier lancement selon la vitesse du PC.
- **Compréhension par jetons** (`data/jetons.json`) : une phrase est découpée en concepts (« sortir » + « train »), si bien que *« descends les roues »*, *« déploie les pattes »* ou *« baisse le train d'atterrissage »* mènent au même ordre, et *« il est quelle heure ? »* comme *« tu peux me donner l'heure ? »* à la même réponse. Le COVAS se souvient du dernier objet commandé (*« éteins-les »* après les phares). Tolérance aux erreurs d'écoute (sigles épelés, mots approchés, « Covas » entendu de travers devant un ordre clair), sans jamais deviner un ordre risqué (décollage, fuite…).
- **Macros de pilotage** : NVG, phares, armement, mode HUD, mode silencieux, vitesse zéro / plein gaz, décollage et appontage complets, services de la station, cartes, fuite, puce thermique, ciblage, ordres au chasseur, drones, autopilote station et de route, modes d'énergie (pips)… et une commande **« stop »** qui interrompt tout.
- **Lecture automatique des touches** depuis le fichier `.binds` du jeu (AZERTY ou QWERTY détecté). Une commande sans touche clavier reçoit une **touche virtuelle** (F13 à F20) qu'on ne peut pas déclencher par erreur.
- **Suivi du jeu en temps réel** : `Journal.*.log`, `Status.json`, `NavRoute.json`, `ModulesInfo.json`, `Cargo.json`.
- **Annonces et réactions automatiques** : alertes de combat, dégâts, chasse aux primes, scans d'exploration, exobiologie… Réactions optionnelles (surchauffe → puce thermique, boucliers tombés ou interdiction → énergie aux systèmes).
- **Conversations « RP »** : le COVAS répond à des questions sur l'univers et le vaisseau, et peut lancer la conversation tout seul selon le contexte du jeu.
- **Politesse détectée** : « s'il te plaît » change la réplique choisie.
- **Interface holographique** (HTML / CSS / JS) : navigation, combat (la page bascule en mode combat dès qu'on prend des dégâts), surface, journal de bord, communications, hologramme du vaisseau vu de dessus.
- **Temps de réaction** (Réglages > Réactivité) : graphique en flammes de chaque action, étape par étape, pour voir ce qui fait attendre.
- **Réglages intégrés** : modes d'énergie par vaisseau, commandes et séquences, choix du micro et de la sortie audio, **studio vocal** (enregistrement des répliques), **hangar des hologrammes** et **atelier des plans** (création d'un plan de vaisseau à partir d'une capture d'écran).

---

## Prérequis

- **Windows** (envoi des touches, gestion des fenêtres et de l'audio propres à Windows)
- **Python 3** avec un environnement virtuel `.venv` à la racine
- **Carte graphique NVIDIA** conseillée (CUDA, génération 5.3 et plus) : le meilleur réglage est choisi et mémorisé au premier lancement (voir *Modèle vocal*). Sans elle, ou avec une GTX 900 (trop ancienne pour CTranslate2 4), le petit modèle tourne sur le processeur.
- Un **micro**
- Elite Dangerous installé (le COVAS fonctionne aussi jeu fermé : il attend son journal)
- Un deuxième écran est conseillé : l'application s'ouvre en plein écran sur l'écran secondaire, le jeu reste sur le principal

### Carte AMD (RX 6000 / 7000…) — reconnaissance vocale en Vulkan

Sans NVIDIA, si une carte AMD est détectée **et** que `Backend/module/modele_vocal_vulkan/` contient `whisper-server.exe` et les modèles GGML, le COVAS fait tourner Whisper sur la carte avec **whisper.cpp (Vulkan)**, sinon sur le processeur. Pour préparer ce dossier : `python distribution/preparer_vulkan.py` (compile whisper.cpp avec Vulkan, télécharge `ggml-large-v3-turbo-q5_0` et `ggml-small-q5_1`). Le réglage est mesuré au premier lancement (grand modèle → petit modèle → processeur) ; `data/config.toml` `[voix] profil = "amd"` force ce moteur, `"processeur"` le désactive. L'installateur `Installer COVAS AMD.exe` l'embarque.

### Dépendances Python

Bibliothèques utilisées par le projet :

```
faster-whisper
onnxruntime
PyAudio
sounddevice
numpy
pydirectinput
websockets
pywebview
pygame
segno
nvidia-cublas-cu12
nvidia-cudnn-cu12
```

```bat
python -m venv .venv
.venv\Scripts\pip install -r Backend\requirements.txt
```

Les bibliothèques NVIDIA (cuBLAS, cuDNN) installées dans le `.venv` sont trouvées automatiquement au lancement.

### Modèle vocal

Le modèle Whisper (format CTranslate2) se place dans `Backend/module/` :

| Dossier | Modèle |
|---|---|
| `module/modele_vocal_turbo/` | `large-v3-turbo` (grand modèle, le plus juste) |
| `module/modele_vocal_fr/` | `small` (petit modèle : cartes plus anciennes, processeur) |

Chaque dossier doit contenir un fichier `model.bin`.

Au premier lancement, `module/son/whisper.py` essaie les réglages du plus juste au plus léger (grand modèle en `float16`, grand modèle compressé, petit modèle sur la carte, processeur) et garde le premier assez rapide ; le résultat est mémorisé dans `data/voix_reglage.json`. Mesures du 29/11/2026 (temps par phrase) : RTX 4070 Ti, grand modèle 0,1 à 0,4 s ; GTX 1650, petit modèle 0,6 à 0,8 s (le grand modèle y prend 1,9 s, et 7 s en `float16`) ; processeur, petit modèle 1,3 à 1,5 s.

Le profil se force dans `data/config.toml`, section `[voix]` (`profil = "rtx"`, `"gtx"` ou `"processeur"`, `carte = 0` pour choisir la carte).

#### En jeu, sur une carte moyenne (RTX 2060, 3060…)

L'essai de vitesse se fait souvent jeu fermé ; en jeu, Elite Dangerous occupe la carte et Windows donne la priorité à l'application au premier plan. Sur une carte moyenne, une phrase de 0,3 s pouvait en prendre plusieurs, et le COVAS semblait ne plus répondre. Pour l'éviter :

- **Priorité sur la carte** (`module/son/priorite.py`) : le COVAS demande à Windows une priorité haute pour ses calculs sur la carte (et `whisper-server` en version AMD) ; le fil du micro passe « au-dessus de la normale » sur le processeur. `[voix] priorite_carte = false` le désactive.
- **Mémoire vidéo** : sous 10 Go (cartes de 6 et 8 Go), le grand modèle est chargé compressé (`int8_float16`, ~1 Go au lieu de ~2) pour ne pas déborder en mémoire système quand le jeu remplit la carte.
- **Allègement en jeu** (`whisper.alleger`) : si 3 des 4 dernières phrases ont pris plus de 2 s, le COVAS mesure sur place l'actuel et les modèles plus légers, prend le premier nettement plus rapide (30 % au moins) et le retient dans `data/voix_reglage.json`. `[voix] alleger_en_jeu = false` le désactive ; supprimer `voix_reglage.json` refait la mesure.
- **Erreur de la carte** (mémoire vidéo pleine, `whisper-server` arrêté) : le COVAS passe au réglage suivant et réécoute la même phrase, au lieu d'arrêter l'écoute.
- **Pilote NVIDIA trop ancien** pour CUDA 12 (avant 527.41) : signalé au démarrage, avec la version lue par `nvidia-smi`.

Le rapport de diagnostic donne la carte (mémoire, pilote), la priorité obtenue, l'occupation de la carte au démarrage et lors d'un allègement.

---

## Lancement

### Application (recommandé)

Double-clic sur **`COVAS.bat`** (sans console), ou :

```bat
.venv\Scripts\python.exe Backend\app.py
```

La fenêtre s'ouvre sur l'écran d'accueil, **COVAS en veille** (ni micro, ni touches, ni modèle chargé). Le bouton central **Activer** lance le démarrage : chaque étape s'affiche (répliques, modèle vocal, ouverture du micro, sous-systèmes), puis l'écran laisse place au panneau de contrôle.

Au démarrage, le COVAS vérifie le serveur d'interface, le dossier des journaux, le fichier `.binds`, le micro, et que le jeu n'est pas lancé en administrateur (Windows bloquerait alors ses touches). Si tout va bien, il annonce « systèmes opérationnels » ; sinon il affiche la liste des problèmes.

### Application à partager (quatre versions)

```bat
"CONSTRUIRE APPLICATION.bat" --installateur
```

Fabrique `Application/COVAS/COVAS.exe` puis quatre installateurs (`distribution/covas.iss`, Inno Setup 6) :

| Installateur | Contenu |
|---|---|
| `Installer COVAS RTX.exe` | grand modèle + petit modèle de secours (cartes RTX) |
| `Installer COVAS GTX.exe` | petit modèle seulement (GTX 10xx/16xx/9xx, Intel) |
| `Installer COVAS AMD.exe` | whisper.cpp Vulkan + grand modèle compressé + petit modèle de secours (cartes AMD ; demande `distribution/preparer_vulkan.py` avant la construction) |
| `Installer COVAS Alertes.exe` | sans reconnaissance vocale : alertes, interface, boutons, phrases tapées |

`--edition gtx` n'en fabrique qu'un. La version installée est écrite dans `data/edition.json` (`module/edition.py`) ; les bibliothèques NVIDIA ne sont copiées que pour une carte NVIDIA utilisable. Le mode d'emploi pour les joueurs est `distribution/LISEZ-MOI.txt`.

### Publier une mise à jour

Les COVAS installés regardent au lancement la dernière publication GitHub (Releases) et proposent de se mettre à jour : **Mettre à jour / Plus tard / Ignorer cette version** (`Backend/module/mise_a_jour.py`, `Frontend/mise_a_jour.js`). Rien n'est installé sans l'accord du joueur, et chaque fichier est vérifié (taille et empreinte SHA-256) avant d'être lancé.

1. Écris les nouveautés dans `distribution/NOUVEAUTES.txt` (lignes « - … », montrées dans la fenêtre).
2. `"CONSTRUIRE APPLICATION.bat" --installateur` : en plus des quatre installateurs, il fabrique `COVAS-mise-a-jour.exe` (mise à jour légère, ~0,1 Go : tout sauf les modèles vocaux et NVIDIA) et `covas-version.json`. Le numéro de version est la date et l'heure de construction (`2026.12.05.1430`).
3. Sur GitHub : *Releases > Draft a new release*, étiquette `v` + numéro de version, et joins **tous** les fichiers listés à la fin de la construction, `covas-version.json` compris.

Si les modèles vocaux ou les bibliothèques NVIDIA n'ont pas changé (même « socle »), les joueurs ne téléchargent que `COVAS-mise-a-jour.exe`. Sinon, l'installateur complet de leur version (RTX, GTX, AMD, Alertes). L'installateur attend que le COVAS soit fermé (`/ATTENDRE`), garde réglages et version installée, puis le relance (`/RELANCER`). Pour couper la recherche au lancement : `[mises_a_jour] verifier = false` dans `data/config.toml`.

### Faire tester une version à un joueur (sans la proposer aux autres)

Les COVAS installés ne regardent que la dernière publication **officielle** (`releases/latest` de l'API GitHub), qui ne compte jamais les *pre-releases*. Une version de test publiée en *pre-release* n'est donc proposée à personne :

1. Sur la branche à tester : `"CONSTRUIRE APPLICATION.bat" --installateur --edition maj` (seulement la mise à jour légère, ~0,1 Go). Ne vide pas `distribution/NOUVEAUTES.txt` : il servira à la vraie version.
2. Sur GitHub : *Releases > Draft a new release*, étiquette `v` + numéro de version affiché, cocher **Set as a pre-release**, joindre `Application/COVAS-mise-a-jour.exe`.
3. Envoyer au joueur le lien de cette publication et `distribution/TEST-JOUEUR.txt` (protocole : jeu fermé, puis en jeu, et les fichiers à renvoyer).

Le rapport `diagnostic.txt` donne alors les temps de transcription **en jeu et hors jeu** (jeu au premier plan ou non), la carte, son pilote, la priorité obtenue et les allègements. Quand la vraie version sortira, plus récente, le COVAS du joueur la proposera comme d'habitude.

### Studio vocal seul

**`STUDIO VOCAL.bat`** ouvre le studio dans sa propre fenêtre. Pendant que le studio est ouvert, l'écoute du COVAS est en pause.

---

## Utilisation

- Dire **« Covas »** suivi d'une commande : *« Covas, sors le train »*, *« Covas, active les NVG s'il te plaît »*.
- Dire seulement **« Covas »** : il répond, et la phrase suivante (dans les 7 secondes) est prise comme un ordre, sans redire « Covas ».
- **Appuyer pour parler** (Réglages > Son) : le COVAS n'écoute que touche enfoncée (F12, bouton de souris…), sans « Covas ». Conseillé avec Discord : les conversations ne sont plus transcrites.
- L'interface montre l'état du micro (« Micro : écoute », « Analyse… ») et la **dernière phrase entendue**, même sans « Covas » ; un clic sur l'état du micro ouvre le rapport de diagnostic.
- Quand le COVAS vient de poser une question, on peut lui répondre **sans** redire « Covas » (8 secondes).
- **« Covas, stop »** interrompt une macro ou un programme en cours (décollage, autopilote…).
- On peut aussi **écrire** au COVAS dans le champ « Communications » de l'interface, ou utiliser les **boutons** du panneau.
- Les réactions automatiques sont désactivées au lancement : *« Covas, active les réactions »*.

---

## Structure du projet

```
Assistance-COVAS/
├── COVAS.bat                  Lance l'application (sans console)
├── STUDIO VOCAL.bat           Lance le studio vocal seul
├── Backend/
│   ├── app.py                 Application (fenêtre native pywebview, écran d'accueil)
│   ├── main.py                Cœur du COVAS : écoute, Whisper, files d'actions et de voix
│   ├── studio_vocal.py        Studio d'enregistrement des répliques
│   ├── data/
│   │   ├── barks.json             Commandes, mots-clés et répliques associées
│   │   ├── conversations.json     Sujets de conversation et initiatives du COVAS
│   │   ├── jetons.json            Concepts et règles de la compréhension par jetons
│   │   ├── exobiologie.json       Données d'exobiologie (espèces, valeurs)
│   │   ├── reglages.json          Réglages enregistrés depuis l'interface
│   │   ├── SCRIPT_VOIX.md         Script des répliques à enregistrer
│   │   ├── SCRIPT_CONVERSATIONS.md
│   │   └── son/                   Répliques enregistrées (.mp3)
│   └── module/
│       ├── dialogue/          Compréhension (jetons, mots-clés), conversations, choix des répliques
│       ├── jeu/               Lecture des journaux, exploration, chasse, avaries, commerce, minage
│       ├── pilotage/          Macros, lecture du .binds, touches virtuelles, pips, actions
│       ├── externe/           Services en ligne : EDSM, Spansh, Inara
│       ├── interface/         Serveur WebSocket et second écran, réglages, plans
│       ├── son/               Micro, sortie audio, lecture des voix
│       ├── chrono.py          Temps de réaction, étape par étape
│       └── studio/            Studio vocal (effet de voix, prises) et son pont avec l'application
└── Frontend/
    ├── interface.html / .css / .js   Panneau holographique principal
    ├── hologramme.js                 Hologramme du vaisseau (vue de dessus)
    ├── vaisseaux/                    Plans des vaisseaux (un fichier .js par type)
    ├── reglages*.js                  Fenêtre des réglages (énergie, commandes, son)
    ├── studio.html / .js / .css      Studio vocal
    ├── reactivite.html / .js / .css  Graphique en flammes des temps de réaction
    ├── hangar.html                   Hangar des hologrammes
    ├── atelier.html / .js            Atelier des plans
    └── demo.js                       Simulation sans jeu ni backend
```

### Fonctionnement en bref

```
Micro ──► capture (Silero) ──► Whisper ──► jetons / mots-clés ──► file des actions ──► macros ──► touches du jeu
                                    │                                   │
                                    └────► conversation ──► file des voix ──► haut-parleurs
Journaux du jeu ──► lecteur_logs ──► état du vaisseau ──► WebSocket (ws://localhost:8765) ──► interface
```

L'interface envoie au backend des actions (`{"action": "train_atterrissage"}`), des phrases (`{"question": "..."}`) et des réglages ; le backend lui renvoie l'état du vaisseau et les événements du journal.

---

## Configuration

### Variables d'environnement

| Variable | Rôle |
|---|---|
| `COVAS_DOSSIER_ED` | Dossier des journaux du jeu, s'il n'est pas dans `Parties enregistrées\Frontier Developments\Elite Dangerous` (le vrai dossier « Parties enregistrées » est demandé à Windows, même déplacé sur OneDrive ou un autre disque) |
| `COVAS_DOSSIER_BINDS` | Dossier des fichiers `.binds`, s'il n'est pas dans `%LOCALAPPDATA%\Frontier Developments\Elite Dangerous\Options\Bindings` |
| `COVAS_DEBUG=1` | Ouvre les outils de développement de la fenêtre |

### Ports utilisés

| Port | Usage |
|---|---|
| `8765` | Liaison WebSocket entre le backend et l'interface, et pages du second écran. Ouvert au réseau local (jamais à Internet) quand `[second_ecran] actif = true` dans `data/config.toml`, ce qui est le cas par défaut ; sinon `localhost` uniquement. `[second_ecran] port` le change |
| `8766` | Petit serveur local qui sert l'interface à la fenêtre de l'application |

Un seul COVAS peut tourner à la fois : si ce premier port est déjà pris, l'activation est refusée.

### Touches virtuelles

Si une commande utilisée par le COVAS n'a pas de touche clavier dans le jeu, le COVAS lui en attribue une (F13 à F20, seule ou avec Maj droite / Ctrl gauche) et l'écrit dans le `.binds` (une sauvegarde `.bak` est faite avant). **Redémarrer le jeu** ensuite pour qu'il les prenne en compte.

### Confidentialité

La reconnaissance vocale, les conversations et le suivi du jeu fonctionnent en local. Seuls ces services sont contactés, tous désactivables dans `Backend/data/config.toml` :

| Service | Ce qui est envoyé | Quand | Réglage |
|---|---|---|---|
| **EDSM** (`edsm.net`) | nom du système actuel (et portée de saut) | à chaque nouveau système | `[externe] edsm` |
| **Spansh** (`spansh.co.uk`) | départ, arrivée, caractéristiques de saut du vaisseau | quand tu demandes une route | `[externe] spansh` |
| **Inara** (`inara.cz`) | ta clé et ton nom de commandant | seulement si tu as mis ta clé | `[externe] inara_cle` |
| **GitHub** | rien : la dernière version publiée est lue | au lancement de l'application installée | `[mises_a_jour] verifier` |

`[externe] actif = false` coupe d'un coup EDSM, Spansh et Inara. Depuis un autre appareil du réseau local, les commandes exigent le code `[second_ecran] pin`.

---

## Ajouter ou enregistrer des répliques

1. Ajouter la commande et ses mots-clés dans `Backend/data/barks.json`, ou le sujet de conversation dans `conversations.json`.
2. Compléter le script correspondant (`SCRIPT_VOIX.md` ou `SCRIPT_CONVERSATIONS.md`).
3. Enregistrer les phrases dans le **studio vocal** (onglet des réglages ou `STUDIO VOCAL.bat`) ; les fichiers vont dans `Backend/data/son/`.

---

## Diagnostic

Depuis `Backend/` :

```bat
:: Touches lues dans le fichier .binds (ajouter --assigner pour écrire les touches virtuelles)
python module\pilotage\touches.py

:: Vérifier conversations.json sans micro ni jeu
python -m module.dialogue.conversation --verifier

:: Tester la réponse à une phrase
python -m module.dialogue.conversation "comment va le vaisseau"
```

```bat
:: Compréhension par jetons d'une phrase
python -m module.dialogue.jetons "Covas, descends les roues"

:: Réglage du modèle vocal choisi sur ce PC (application : COVAS.exe --verifier-voix)
python app.py --verifier-voix
```

### Tests automatiques

Sans micro, sans carte graphique, sans jeu et sans aucune touche envoyée. Depuis `Backend/`, un fichier à la fois :

```bat
for %f in (tests\test_*.py) do ..\.venv\Scripts\python.exe -m unittest tests.%~nf
```

### Journaux

Les erreurs sont écrites dans `Backend/data/covas.log`, et un rapport lisible dans `Backend/data/diagnostic.txt` (version, réglage et temps de réponse du modèle vocal, micro, dossiers du jeu, dernières phrases entendues avec la décision prise, derniers boutons). C'est ce fichier qu'un joueur doit envoyer quand « le COVAS ne comprend rien ».

### Temps de réaction (graphique en flammes)

**Réglages > Réactivité** montre, pour chaque action, le temps entre la fin de ta phrase (ou le clic) et la réaction du COVAS : la première touche envoyée au jeu, ou le premier son. Plus un bloc est large, plus l'étape prend de temps ; un clic sur une action l'agrandit et liste ses exécutions.

- Chaque action est représentée par son exécution **médiane** (une vraie, pas une moyenne).
- Étapes mesurées : silence de fin de phrase (`[voix] fin_de_phrase`), Whisper, compréhension, files d'attente, touches, attente du jeu, choix et chargement de la réplique.
- Une phrase ignorée, ou un événement du journal que le COVAS ne commente pas, n'est pas gardé. Pour un événement du jeu, le chronomètre part quand le COVAS lit la ligne du journal (relu toutes les 0,5 s). Les alertes tirées de `Status.json` et les réactions automatiques ne sont pas mesurées.
- Un programme (décollage, voyage…) est mesuré jusqu'à sa première touche ou parole.
- Les 300 dernières mesures sont dans `Backend/data/temps_reaction.json`, phrases entendues comprises, sur ce PC seulement. Un joueur peut envoyer ce fichier : **Ouvrir un fichier** l'affiche, y compris dans un navigateur (`Frontend/reactivite.html`).

Dans le code, `module/chrono.py` : `with chrono.etape("Nom", "famille"):` suffit pour ajouter une étape.

Si Whisper comprend mal un mot qui revient souvent, ajouter une correction dans la liste `CORRECTIONS` de `module/dialogue/comprehension.py`, en s'aidant de la ligne « Entendu » de l'interface ou du rapport. Pour un synonyme ou une nouvelle façon de dire un ordre, compléter `data/jetons.json`.

---

## Avertissement

Projet de fan, non affilié à Frontier Developments. *Elite Dangerous* est une marque de Frontier Developments plc. Le COVAS envoie des appuis clavier au jeu : à utiliser en connaissance de cause.
