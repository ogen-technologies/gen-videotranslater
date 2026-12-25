"""Contrats des lanceurs, des fichiers publics et des instructions de téléchargement."""

import os
import re
import shutil
import subprocess as sp
import tempfile
import tomllib
import unittest
from pathlib import Path

from videofr import VERSION_LABEL, __license__, __version__
from videofr.atelier import BASE
from videofr.poids import DATA


class Distribution(unittest.TestCase):
    def setUp(self):
        # Reproduire une extraction ZIP sans exécutables, environnement ni modèles.
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Version d’été"
        self.root.mkdir()
        for name in ("run.py", "pyproject.toml", "installer.sh", "bureau", "voir-vf", "traduire"):
            shutil.copyfile(BASE / name, self.root / name)
        for name in ("videofr", "locks"):
            shutil.copytree(
                BASE / name, self.root / name, ignore=shutil.ignore_patterns("__pycache__")
            )
        self.env = {
            **os.environ,
            "VIDEOFR_AI_CENTER": str(self.root / "aucun"),
            "PIP_NO_INDEX": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.env.pop("PYTHONPATH", None)

    def launch(self, name, *args, success=True):
        result = sp.run(
            ["bash", self.root / name, *args],
            cwd=self.root.parent,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout + result.stderr

    def test_versions_et_aide_avant_installation(self):
        for command in ("traduire", "bureau", "voir-vf", "installer.sh"):
            with self.subTest(command=command):
                self.assertEqual(self.launch(command, "--version").strip(), VERSION_LABEL)
                self.assertIn(command, self.launch(command, "--help"))
        self.assertFalse((self.root / ".venv").exists())

    def test_diagnostic_et_option_inconnue_sans_ecritures(self):
        self.assertIn(
            "Option inconnue", self.launch("installer.sh", "complet", "faute", success=False)
        )
        self.assertIn(
            "Modèle small", self.launch("installer.sh", "--check", "complet", success=False)
        )
        for name in (".venv", ".bureau", "modeles", "resultats"):
            self.assertFalse((self.root / name).exists())
        self.assertIn("installer.sh", self.launch("traduire", "film.mkv", success=False))

    def test_version_et_licence(self):
        project = tomllib.loads((BASE / "pyproject.toml").read_text())["project"]
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")
        self.assertEqual(project["version"], __version__)
        self.assertEqual(__license__, "GPL-3.0-only")
        self.assertIn("Version 3, 29 June 2007", (BASE / "LICENSE").read_text())
        self.assertIn(VERSION_LABEL, (BASE / "README.md").read_text())
        self.assertIn(f"## v{__version__}", (BASE / "CHANGELOG.md").read_text())
        for license_file in ("icons/LICENSE", "fonts/dm-sans/LICENSE", "fonts/manrope/LICENSE"):
            self.assertTrue((BASE / "videofr/desktop/assets" / license_file).is_file())

    def test_empreintes_des_modeles(self):
        for model, config in DATA.items():
            if model == "voix":
                continue  # Les mêmes fichiers sont normalisés sous le nom « estelle ».
            for name, digest in config["files"].items():
                with self.subTest(model=model, name=name):
                    self.assertRegex(digest, r"^[a-f0-9]{64}$")

    def test_liens_locaux(self):
        for path in [*BASE.glob("*.md"), *(BASE / "docs").glob("*.md")]:
            for target in re.findall(r"\]\(([^)]+)\)", path.read_text()):
                if not target.startswith(("https://", "http://", "#")):
                    dest = path.parent / target.split("#")[0]
                    self.assertTrue(dest.is_file(), f"Lien rompu — {path.name} vers {target}")


if __name__ == "__main__":
    unittest.main()
