"""app.py : détection d'un COVAS déjà lancé. Sans fenêtre et sans rien lancer."""
import os
import socket
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class PortLibre(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(sys.modules, {"webview": types.ModuleType("webview")}):
            import app
        self.app = app

    def test_covas_deja_lance_sur_toutes_les_cartes_reseau(self):
        """Second écran actif : l'autre COVAS écoute sur 0.0.0.0. Windows laisserait réserver 127.0.0.1."""
        with socket.socket() as serveur:
            serveur.bind(("0.0.0.0", 0))
            serveur.listen()
            port = serveur.getsockname()[1]
            with mock.patch.object(self.app.socket, "socket") as reservation:      # réserver réussirait
                reservation.return_value.__enter__.return_value.bind.return_value = None
                with mock.patch.object(self.app.socket, "create_connection") as connexion:
                    self.assertFalse(self.app._port_libre(port))
            connexion.assert_called_once_with(("127.0.0.1", port), timeout=0.5)
            self.assertFalse(self.app._port_libre(port))

    def test_personne_n_ecoute(self):
        with mock.patch.object(self.app.socket, "create_connection", side_effect=ConnectionRefusedError()), \
                mock.patch.object(self.app.socket, "socket"):
            self.assertTrue(self.app._port_libre(8765))


if __name__ == "__main__":
    unittest.main()
