"""Historique local par exécution du bureau. Ne jamais enregistrer la commande."""

import os
import re
import tempfile
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path


def history(folder):
    if not folder:
        return []
    root = Path(folder) / "journaux"
    if root.is_symlink() or not root.is_dir():
        return []
    return sorted(
        (p for p in root.glob("*.log") if not p.is_symlink() and p.is_file()),
        reverse=True,
    )


def label_for_log(path):
    try:
        day, stamp = path.name.split("_", 1)
        hour, minute, second, _, action, _ = stamp.split("-", 5)
        view = datetime.strptime(day, "%Y-%m-%d").strftime("%d/%m/%Y")
        return f"{view}   {hour}:{minute}:{second}   ·   {action.capitalize()}"
    except ValueError:
        return path.stem


def public_line(line):
    line = re.sub(r"\x1b\[[0-9;]*m", "", line)
    line = re.sub(r"(?i)\b(hf_\w+|Bearer\s+\S+)\b", "[masqué]", line)
    return line.rstrip("\r\n")


class RunLog:
    """Se greffer sur la lecture de stdout sans jamais bloquer le traitement."""

    def __init__(self, folder, action):
        self.root = Path(folder)
        now = datetime.now().astimezone()
        self.prefix = f"{now:%Y-%m-%d_%H-%M-%S-%f}-{action}-"
        self.pending = [f"VideoFR · {action} · {now:%d/%m/%Y %H:%M:%S %z}"]
        self.output = None
        self.files = ExitStack()
        self.error = None

    def append(self, line):
        if self.error:
            return
        try:
            if self.output is None:
                # L'analyse crée un nouveau projet dans un dossier vide. Ne
                # jamais créer le dossier de sortie avant son manifeste.
                self.pending.append(public_line(line))
                if not (self.root / "projet.json").is_file():
                    return
                target = self.root / "journaux"
                target.mkdir(mode=0o700, exist_ok=True)
                if target.is_symlink():
                    raise OSError("Le dossier des journaux est un lien.")
                self.output = self.files.enter_context(
                    tempfile.NamedTemporaryFile(  # noqa: SIM115 — fermé par ExitStack à la fin du processus
                        mode="w",
                        encoding="utf-8",
                        buffering=1,
                        dir=target,
                        prefix=self.prefix,
                        suffix=".log",
                        delete=False,
                    )
                )
                self.output.write("\n".join(self.pending) + "\n")
                self.pending.clear()
            else:
                self.output.write(public_line(line) + "\n")
        except OSError as error:
            self.error = str(error)

    def finish(self, code):
        self.append(f"Fin · code de sortie {code}")
        try:
            self.files.close()
        except OSError as error:
            self.error = str(error)
        if self.error:
            return f"Écriture du journal impossible — {self.error}"
        if self.output is not None:
            return f"Journal local · {os.path.basename(self.output.name)}"
        return None
