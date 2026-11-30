"""
eloignement.py — Le vaisseau s'éloigne-t-il de l'étoile ? (voyage automatique)

Le jeu n'écrit nulle part la température du vaisseau : Status.json n'a de « Temperature »
qu'à pied (le combinaison), et le journal ne signale que la surchauffe (HeatWarning, > 100 %).
Impossible donc de voir la chaleur passer de 80 % à 60 %.

Ce qui baisse exactement comme elle quand on s'éloigne, c'est le débit de l'écope : les deux
dépendent de la distance à l'étoile. Tant que l'écope travaille, Status.json donne le carburant
(Fuel.FuelMain) : son débit chute vite quand le vaisseau s'écarte. On en tire :
  - « s'éloigne » quand le débit est tombé sous DEBIT_ELOIGNEMENT de son maximum du vol ;
  - « s'éloigne » quand l'écope s'arrête alors que le réservoir n'est pas plein (sortie de la
    zone d'écopage) et qu'aucun signe de chaleur ne revient pendant DELAI_FROID secondes.
Un écopage arrêté réservoir plein ne prouve rien : on ne conclut pas.

Module pur : ni touches, ni écran. Il se teste seul (tests/test_eloignement.py).
"""
from collections import deque

FENETRE = 4.0               # s de relevés pour mesurer le débit de l'écope
DEBIT_MIN_SIGNIFICATIF = 0.02   # t/s : en dessous, le maximum relevé ne veut rien dire
DEBIT_ELOIGNEMENT = 0.45    # débit tombé sous 45 % du maximum : on s'éloigne nettement
DELAI_FROID = 4.0           # s sans écope ni alerte de chaleur après en avoir eu
PLEIN = 0.99                # part du réservoir à partir de laquelle l'écope s'arrête d'elle-même


class Eloignement:
    def __init__(self):
        self.reinitialiser()

    def reinitialiser(self):
        """À chaque arrivée dans un système : on repart de zéro."""
        self.releves = deque()          # (instant, carburant) pendant l'écopage
        self.debit_max = 0.0
        self.chaud_vu = False           # écope, surchauffe ou alerte depuis l'arrivée
        self.dernier_chaud = None
        self.sortie_zone = None         # instant où l'écope s'est arrêtée réservoir non plein
        self.ecopait = False

    def noter(self, instant, ecope, chaud, carburant=None, part=None):
        """Un relevé (2 par seconde suffisent).
        ecope : drapeau « écopage de carburant » ; chaud : surchauffe ou alerte récente ;
        carburant : t dans le réservoir ; part : part du réservoir (0 à 1)."""
        if ecope or chaud:
            self.chaud_vu = True
            self.dernier_chaud = instant
            self.sortie_zone = None
        if ecope and carburant is not None:
            self.releves.append((instant, carburant))
            while len(self.releves) > 2 and instant - self.releves[0][0] > FENETRE:
                self.releves.popleft()
            debit = self.debit()
            if debit is not None:
                self.debit_max = max(self.debit_max, debit)
        elif self.ecopait and not ecope:
            self.releves.clear()
            if part is not None and part < PLEIN:
                self.sortie_zone = instant
        self.ecopait = ecope

    def debit(self):
        """Débit actuel de l'écope (t/s), None sans assez de relevés."""
        if len(self.releves) < 2:
            return None
        (t0, c0), (t1, c1) = self.releves[0], self.releves[-1]
        if t1 - t0 < FENETRE / 2:
            return None
        return max(0.0, (c1 - c0) / (t1 - t0))

    def s_eloigne(self, instant):
        """True si les relevés montrent que le vaisseau s'écarte de l'étoile."""
        debit = self.debit()
        if self.ecopait:
            return (debit is not None and self.debit_max >= DEBIT_MIN_SIGNIFICATIF
                    and debit < DEBIT_ELOIGNEMENT * self.debit_max)
        return (self.sortie_zone is not None and self.dernier_chaud is not None
                and instant - self.dernier_chaud >= DELAI_FROID)
