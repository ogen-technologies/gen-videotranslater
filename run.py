"""Entrée commune aux lanceurs et aux processus isolés, quel que soit le répertoire courant."""

import runpy
import sys

from videofr import VERSION_LABEL

COMMANDS = {"video", "apercu", "verifier_vf", "synthese", "ai_center", "moteurs", "separation"}


if __name__ == "__main__":
    command = sys.argv.pop(1) if len(sys.argv) > 1 else "bureau"
    if command == "--version" or (command == "bureau" and sys.argv[1:] == ["--version"]):
        print(VERSION_LABEL)
        sys.exit(0)
    if command == "bureau":
        if sys.argv[1:] in (["-h"], ["--help"]):
            print(f"""{VERSION_LABEL} · Atelier de doublage
Usage : ./bureau [VIDÉO [DOSSIER_DU_PROJET]]
Sans argument, le bureau reprend la dernière session disponible.
  --version   Afficher la version
  --help      Afficher cette aide

Première installation avec bash installer.sh complet""")
            sys.exit(0)
        if len(sys.argv) > 3 or (len(sys.argv) > 1 and sys.argv[1].startswith("--")):
            sys.exit("Utiliser ./bureau [VIDÉO [DOSSIER_DU_PROJET]] ou ./bureau --help.")
        from videofr.desktop import qt_available

        if not qt_available():
            sys.exit("PyQt6 et le support SVG de Qt sont requis. Lancer bash installer.sh bureau")
        command = "desktop.bureau"
    elif command not in COMMANDS:
        sys.exit("Utiliser ./bureau ou ./traduire --help.")
    runpy.run_module(f"videofr.{command}", run_name="__main__", alter_sys=True)
