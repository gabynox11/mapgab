"""Temps perdu par les ralentissements (écran de la VM figé, lecture d'écran sans réponse).

Un PC chargé peut figer une VM plusieurs secondes à chaque image. Ce temps n'est la faute ni de WinOLS ni d'ECM : il est
retiré des délais de pilotage, avec un maximum absolu pour ne jamais attendre sans fin."""
import threading
import time

_perdu = 0.0
_verrou = threading.Lock()


def ajouter(secondes):
    global _perdu
    with _verrou:
        _perdu += max(0.0, float(secondes))


def total():
    return _perdu


class Delai:
    """« while d.reste(): » — duree secondes utiles, maxi secondes en tout."""

    def __init__(self, duree, maxi=None):
        self.duree, self.maxi = duree, maxi or duree * 3
        self.debut, self.avant = time.time(), total()

    def passe(self):
        return time.time() - self.debut

    def utile(self):
        return self.passe() - (total() - self.avant)

    def reste(self):
        return self.utile() < self.duree and self.passe() < self.maxi
