"""
jetons.py — Compréhension des ordres par jetons (concepts), en plus des mots-clés de barks.json.

Une phrase est découpée en jetons : « Covas, descends les roues » -> {sortir, train}. Une règle de
data/jetons.json (lire son « _lisez_moi ») dit quels jetons réunir pour une commande ou un sujet
de conversation. Ainsi « sors le train », « déploie les pattes », « baisse le train d'atterrissage »
et « descends les roues » mènent au même ordre, sans écrire chaque phrase.

Contexte : un ordre qui ne nomme pas l'objet (« rentre-le », « rallume-les ») vise le dernier objet
commandé, pendant MEMOIRE_OBJET secondes.

Module pur (ni clavier, ni micro) : il dit QUOI faire, conversation.decider() tranche.
Essai (depuis Backend/) : python -m module.dialogue.jetons "Covas, descends les roues"
"""
import json
import logging
import os

import sys
import time
from dataclasses import dataclass, field

from module.dialogue import comprehension

_log = logging.getLogger(__name__)

DOSSIER_BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHEMIN = os.path.join(DOSSIER_BACKEND, "data", "jetons.json")
CALCULES = ("sortir", "rentrer", "question")      # jetons déduits de la phrase, pas du lexique
MEMOIRE_OBJET = 60            # s : « rentre-le » vise le dernier objet commandé pendant ce temps
_PRONOMS = {"le", "la", "les", "l"}
_LIAISON = {"a", "vite", "maintenant", "stp", "svp", "tout", "de", "suite", "s", "il", "te", "plait",
            "merci", "commandant", "encore", "aussi", "donc", "alors", "moi", "nous"}

_horloge = time.monotonic


@dataclass
class Regle:
    cible: str                          # clé de barks.json ou de conversations.json
    genre: str                          # "commande" ou "sujet"
    jetons: list                        # [[jeton, ...], ...] : un jeton de CHAQUE groupe
    option: list = field(default_factory=list)
    sauf: list = field(default_factory=list)          # expressions (listes de mots)
    sauf_jetons: list = field(default_factory=list)


@dataclass
class Resultat:
    genre: str                          # "commande" ou "sujet"
    cible: str
    groupes: int                        # groupes trouvés (obligatoires + options)
    lettres: int                        # lettres reconnues (départage)
    jetons: list                        # jetons trouvés, pour le diagnostic
    raison: str = ""


_donnees = {"concepts": {}, "regles": [], "charge": False, "erreurs": []}
_memoire = {"objet": None, "quand": -1e9}


# =====================================================================
#  CHARGEMENT
# =====================================================================
def _motif(texte):
    """« train d'atterrissage » -> ['train', 'd', 'atterrissage'] (sans accents, apostrophes en espaces)."""
    return comprehension.sans_accents(texte.lower()).replace("'", " ").replace("-", " ").split()


def charger(chemin=CHEMIN, actions=None, sujets=None):
    """Lit data/jetons.json. actions / sujets (facultatifs) : clés connues, pour vérifier les règles.
    Renvoie la liste des erreurs."""
    with open(chemin, encoding="utf-8") as f:
        brut = json.load(f)
    erreurs = []
    concepts = {nom: [_motif(forme) for forme in formes if forme.strip()]
                for nom, formes in (brut.get("concepts") or {}).items()}
    regles = []
    for numero, r in enumerate(brut.get("regles") or [], 1):
        genre = "commande" if r.get("commande") else "sujet" if r.get("sujet") else None
        if not genre:
            erreurs.append(f"règle {numero} : ni « commande » ni « sujet »")
            continue
        cible = r[genre]
        connues = actions if genre == "commande" else sujets
        if connues is not None and cible not in connues:
            erreurs.append(f"règle {numero} : {genre} inconnu(e) « {cible} »")
        groupes = (r.get("jetons") or []) + (r.get("option") or [])
        for jeton in [j for g in groupes for j in g] + (r.get("sauf_jetons") or []):
            if jeton not in concepts and jeton not in CALCULES:
                erreurs.append(f"règle {numero} ({cible}) : jeton inconnu « {jeton} »")
        if not r.get("jetons"):
            erreurs.append(f"règle {numero} ({cible}) : aucun jeton obligatoire")
            continue
        regles.append(Regle(cible, genre, r["jetons"], r.get("option") or [],
                            [_motif(s) for s in r.get("sauf") or []], r.get("sauf_jetons") or []))
    _donnees.update(concepts=concepts, regles=regles, charge=True, erreurs=erreurs)
    return erreurs


def _charge():
    if not _donnees["charge"]:
        try:
            for erreur in charger():
                _log.warning(f"jetons.json : {erreur}")
        except (OSError, ValueError) as erreur:
            _log.warning(f"jetons.json illisible : {erreur}")
            _donnees["charge"] = True
    return _donnees


# =====================================================================
#  DÉCOUPAGE EN JETONS
# =====================================================================
def _mot_va(forme, mot):
    return mot.startswith(forme[:-1]) if forme.endswith("*") else mot == forme


def _trouve(motif, mots):
    """Nombre de lettres du motif s'il apparaît dans la suite de mots, sinon 0."""
    n = len(motif)
    for i in range(len(mots) - n + 1):
        if all(_mot_va(f, m) for f, m in zip(motif, mots[i:i + n])):
            return sum(len(f.rstrip("*")) for f in motif)
    return 0


def mots_de(texte):
    """Phrase -> mots comparables (normalisée comme les mots-clés, sans « Covas » en tête)."""
    texte_norm = comprehension.normaliser(texte).replace("'", " ").replace("-", " ")
    mots = texte_norm.split()
    while mots and (mots[0] in ("covas", "corvus", "kovas", "he", "hey", "eh", "ok", "dis")
                    and (mots[0] in ("covas", "corvus", "kovas") or len(mots) > 1
                         and mots[1] in ("covas", "corvus", "kovas"))):
        mots.pop(0)
    return mots


def jetons(texte):
    """{jeton: lettres reconnues} de la phrase."""
    donnees = _charge()
    mots = mots_de(texte)
    trouves = {}
    for nom, motifs in donnees["concepts"].items():
        meilleur = max((_trouve(m, mots) for m in motifs), default=0)
        if meilleur:
            trouves[nom] = meilleur
    phrase = " ".join(mots)
    sens = comprehension.intention(phrase)
    if sens:
        trouves[sens] = 1
    if _est_question(phrase):
        trouves["question"] = 1
    return trouves


def _est_question(phrase):
    from module.dialogue.conversation import est_question    # import tardif : pas de boucle
    return est_question(phrase)


# =====================================================================
#  RÈGLES
# =====================================================================
def _evaluer(regle, trouves, mots):
    if any(_trouve(s, mots) for s in regle.sauf) or any(j in trouves for j in regle.sauf_jetons):
        return None
    lettres, groupes = 0, 0
    for groupe in regle.jetons:
        presents = [trouves[j] for j in groupe if j in trouves]
        if not presents:
            return None
        lettres += max(presents)
        groupes += 1
    for groupe in regle.option:
        presents = [trouves[j] for j in groupe if j in trouves]
        if presents:
            lettres += max(presents)
            groupes += 1
    return groupes, lettres


def reconnaitre(texte):
    """Meilleure règle pour la phrase (Resultat), ou None."""
    donnees = _charge()
    mots = mots_de(texte)
    if not mots:
        return None
    trouves = jetons(texte)
    meilleur, cle = None, None
    for regle in donnees["regles"]:
        score = _evaluer(regle, trouves, mots)
        if score and (cle is None or score > cle):
            meilleur, cle = regle, score
    if meilleur:
        return Resultat(meilleur.genre, meilleur.cible, cle[0], cle[1], sorted(trouves),
                        f"jetons {'+'.join(sorted(trouves))}")
    return _pronom(mots, trouves)


def _pronom(mots, trouves):
    """« Rentre-le », « rallume-les », « tu peux le ressortir » : le dernier objet commandé
    (MEMOIRE_OBJET secondes). Rien d'autre qu'un mot de liaison ne doit suivre (« ouvre la porte »
    n'est pas « ouvre-la »)."""
    objet = _memoire["objet"]
    if not objet or _horloge() - _memoire["quand"] > MEMOIRE_OBJET:
        return None
    if not ("sortir" in trouves or "rentrer" in trouves) or len(mots) > 7:
        return None
    for i, mot in enumerate(mots):
        if not comprehension.intention(mot):
            continue
        apres = mots[i + 1:]
        if apres and apres[0] in _PRONOMS:                         # « rentre le »
            apres = apres[1:]
        elif not (i > 0 and mots[i - 1] in _PRONOMS and mot.endswith(("er", "ir", "re"))):
            continue                                               # « le rentrer », pas « l'affichage »
        if all(m in _LIAISON for m in apres):
            return Resultat("commande", objet, 2, 0, sorted(trouves),
                            f"« {' '.join(mots)} » : dernier objet commandé ({objet})")
    return None


def noter_commande(action):
    """Commande lancée : sert de référence à « rentre-le » si c'est un objet qui sort et rentre."""
    objets = {r.cible for r in _charge()["regles"] if r.genre == "commande"
              and any("sortir" in g for g in r.option + r.jetons)}
    if action in objets:
        _memoire.update(objet=action, quand=_horloge())


def oublier():
    _memoire.update(objet=None, quand=-1e9)


if __name__ == "__main__":       # python -m module.dialogue.jetons "sors les roues"
    for phrase in sys.argv[1:] or ["Covas, descends les roues"]:
        print(f"{phrase!r} -> jetons {jetons(phrase)} -> {reconnaitre(phrase)}")
