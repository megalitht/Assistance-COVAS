"""
priorite.py — Le COVAS passe devant le jeu sur la carte graphique et le processeur (Windows).

Windows donne la priorité, sur la carte graphique, à l'application au premier plan : le jeu. Sur une
carte moyenne (RTX 2060, 3060...) que le jeu occupe à 100 %, les calculs de Whisper attendent alors
leur tour : une phrase de 0,3 s peut en prendre 5 ou plus, et le COVAS « ne répond plus ».

  priorite_gpu()   demande à Windows une priorité haute pour les calculs du COVAS sur la carte
                   (D3DKMTSetProcessSchedulingPriorityClass, comme OBS pour l'enregistrement en jeu).
                   Ce sont de courts éclats (0,1 à 0,5 s par phrase) : le jeu perd au plus une image
                   de temps en temps, quand on parle au COVAS. Aussi pour whisper-server (cartes AMD),
                   qui tourne dans son propre processus.
  priorite_fil()   le fil qui lit le micro passe « au-dessus de la normale » sur le processeur : il
                   travaille très peu (0,2 ms toutes les 32 ms), mais s'il attend son tour quand le
                   jeu charge le processeur, le micro perd des morceaux de phrase.

Sans effet hors Windows. Désactivable : data/config.toml [voix] priorite_carte = false.
Le résultat est écrit dans le rapport de diagnostic (etat_gpu()).
"""
import logging
import os

_log = logging.getLogger(__name__)

# D3DKMT_SCHEDULINGPRIORITYCLASS (d3dkmthk.h). « Temps réel » (5) demande les droits d'administrateur.
PRIORITES_GPU = (("haute", 4), ("au-dessus de la normale", 3))
THREAD_PRIORITY_ABOVE_NORMAL = 1
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000      # pour subprocess.Popen(creationflags=...)
_etat = {"gpu": None}


def _fonction_gpu():
    """D3DKMTSetProcessSchedulingPriorityClass de gdi32 (Windows 7 et plus), ou None."""
    import ctypes
    from ctypes import wintypes
    fonction = ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass
    fonction.argtypes = [wintypes.HANDLE, ctypes.c_int]
    fonction.restype = ctypes.c_long                    # NTSTATUS : 0 = accepté
    return fonction


def _processus_courant():
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    return kernel32.GetCurrentProcess()


def demander(fonction, processus, priorites=PRIORITES_GPU):
    """Essaie les priorités dans l'ordre ; renvoie le texte du résultat (testé seul)."""
    refus = []
    for nom, valeur in priorites:
        try:
            statut = fonction(processus, valeur)
        except OSError as erreur:
            return f"impossible ({erreur})"
        if statut == 0:
            return nom + (f" ({', '.join(refus)})" if refus else "")
        refus.append(f"{nom} refusée : 0x{statut & 0xFFFFFFFF:08X}")
    return "inchangée (" + ", ".join(refus) + ")"


def priorite_gpu(processus=None):
    """Priorité haute sur la carte graphique pour ce processus (processus=None) ou un autre
    (poignée Windows, ex. whisper-server). Renvoie le résultat en texte, pour le diagnostic."""
    if os.name != "nt":
        resultat = "sans objet (hors Windows)"
    else:
        try:
            resultat = demander(_fonction_gpu(), processus if processus is not None else _processus_courant())
        except (OSError, AttributeError) as erreur:     # Windows trop ancien, gdi32 sans la fonction
            resultat = f"impossible ({erreur})"
    if processus is None:
        _etat["gpu"] = resultat
    _log.info(f"Priorité sur la carte graphique : {resultat}")
    return resultat


def etat_gpu():
    """Résultat de la dernière demande pour ce processus (None : pas demandée)."""
    return _etat["gpu"]


def priorite_fil():
    """Le fil qui appelle passe « au-dessus de la normale » sur le processeur (Windows). True si accepté."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentThread.restype = wintypes.HANDLE
        kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
        return bool(kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL))
    except (OSError, AttributeError):
        return False
