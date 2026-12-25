"""Arborescence du cache hors ligne utilisé par la configuration française de Pocket TTS."""

import os
import tempfile

from videofr.atelier import MODELS
from videofr.poids import resolve_model

PUBLIC = "kyutai/pocket-tts-without-voice-cloning"
REV = {
    "model.safetensors": "1e08e6a23401048648a9fdcfde2f89348215c2a7",
    "tokenizer.json": "8843db76457a91db32077edf8dfcd1c0e3e755fd",
    "embeddings/estelle.safetensors": "a7056f505a4a8ca72d8b5fb1440071d6f1a35739",
}
CACHE = MODELS / "hf"


def init():
    directory, files = resolve_model("estelle")
    hub = CACHE / "models--kyutai--pocket-tts-without-voice-cloning" / "snapshots"
    for name, revision in REV.items():
        dest = hub / revision / "languages/french" / name
        src = directory / dest.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_symlink() and dest.resolve() == src.resolve():
            continue
        if not dest.is_symlink() and dest.exists():
            raise ValueError(f"Fichier inattendu dans le cache vocal — {dest}")
        # Le chemin d’AI-Center peut changer entre deux sessions.
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            link = os.path.join(tmp, "poids")
            os.symlink(os.path.relpath(src, dest.parent), link)
            os.replace(link, dest)
    return files


if __name__ == "__main__":
    init()
