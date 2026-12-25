"""Contrôles locaux de l'installation. Aucun média utilisateur n'est ouvert."""

import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from videofr import VERSION_LABEL
from videofr.ai_center import require_clone, verify_files
from videofr.atelier import BASE, LOCKS
from videofr.horsligne import offline
from videofr.poids import INSTALL_MODELS, find_model


def dependencies(options):
    """S'exécute dans le Python des moteurs, sans importer PyTorch."""
    if sys.version_info[:2] != (3, 13):
        sys.exit("Python 3.13 requis dans .venv")
    missing = []
    for group in ("socle", "voix", "ambiance", "locuteurs"):
        if group != "socle" and group not in options:
            continue
        for line in (LOCKS / f"{group}.lock").read_text().splitlines():
            name, expected = line.split("==")
            try:
                if metadata.version(name) != expected:
                    missing.append(name)
            except metadata.PackageNotFoundError:
                missing.append(name)
    if "gpu" in options:
        for name in ("nvidia-cublas-cu12", "nvidia-cudnn-cu12"):
            try:
                metadata.version(name)
            except metadata.PackageNotFoundError:
                missing.append(name)
    if missing:
        sys.exit("Paquets absents ou à réinstaller — " + ", ".join(sorted(set(missing))))


def probe(python, *args):
    if not python.is_file():
        return False
    return subprocess.run([python, "-B", *args], cwd=BASE, check=False).returncode == 0


def check(options):
    print(f"{VERSION_LABEL} · Diagnostic hors ligne", flush=True)
    offline()
    issues = []

    def report(name, ok):
        print(f"[{'OK' if ok else 'À vérifier'}] {name}", flush=True)
        if not ok:
            issues.append(name)

    tools = ["ffmpeg", "ffprobe"]
    if "bureau" in options:
        tools.extend(["ffplay", "xdg-open"])
        qt = BASE / ".bureau/bin/python"
        if not qt.is_file():
            qt = Path("/usr/bin/python3")
        report(
            "Bureau PyQt6 et SVG",
            probe(
                qt,
                "-c",
                "from videofr.desktop import qt_available; raise SystemExit(not qt_available())",
            ),
        )
    for tool in tools:
        report(tool, shutil.which(tool))
    report(
        "Python 3.13 et bibliothèques des moteurs",
        probe(BASE / ".venv/bin/python", "-m", "videofr.diagnostic", "--runtime", *options),
    )
    for tool in ("bureau", "traduire", "voir-vf"):
        report(f"./{tool}", shutil.which(str(BASE / tool)))
    for option in (
        "small",
        "nllb",
        "nllb-int8",
        "voix",
        "ambiance",
        "locuteurs",
        "medium",
        "turbo",
        "large-v3",
    ):
        if option in ("small", "nllb", "nllb-int8") or option in options:
            name = INSTALL_MODELS.get(option, option)
            report(f"Modèle {name}", find_model(name))
    if "reference" in options:
        require_clone(refresh=True)
        verify_files()
        report("AI-Center et Qwen3-TTS", True)
    if issues:
        print(
            "Vérifier les prérequis, puis relancer bash installer.sh avec les options choisies. Voir docs/installation.md."
        )
        return 1
    print("Installation vérifiée pour les options demandées.")
    return 0


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--runtime"]:
            dependencies(sys.argv[2:])
        else:
            sys.exit(check(sys.argv[1:]))
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(f"Vérification incomplète — {error}")
