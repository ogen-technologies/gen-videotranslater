"""Résoudre les modèles hors ligne sans modifier les caches partagés d’AI-Center."""

from functools import lru_cache
from pathlib import Path

from videofr.ai_center import speech_dir
from videofr.atelier import LOCKS, MODELS, digest, read

DATA = read(LOCKS / "modeles.lock.json")
DATA["estelle"] = {"files": {Path(f).name: sha for f, sha in DATA["voix"].items()}}
INSTALL_MODELS = {"voix": "estelle", "ambiance": "demucs"}
OPTIONS = {name: option for option, name in INSTALL_MODELS.items()}


def candidates(name):
    """Un seul répertoire par modèle. Ne jamais mélanger deux révisions."""
    meta = DATA[name]
    speech = speech_dir()
    if "repo" in meta and all(meta["files"].values()):
        repo = "models--" + meta["repo"].replace("/", "--")
        yield speech / "huggingface/hub" / repo / "snapshots" / meta["revision"]
    yield speech / "models" / name
    yield MODELS / name


@lru_cache(maxsize=64)
def _digest(path, device, inode, size, modified, changed):
    return digest(path)


def verified_files(name, directory, *, tokenizer_only=False):
    """Retourner les empreintes des fichiers réellement utilisés, ou refuser le lot."""
    spec = DATA[name]["files"].copy()
    if name == "nllb":
        if tokenizer_only:
            del spec["pytorch_model.bin"]
        elif (directory / "model.safetensors").exists():
            del spec["pytorch_model.bin"]
            spec["model.safetensors"] = DATA[name]["safetensors_sha256"]
    result = {}
    for filename, expected in spec.items():
        path = directory / filename
        if not path.is_file():
            return None
        s = path.stat()
        sha = _digest(path, s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if sha != expected:
            return None
        result[filename] = sha
    return result


def find_model(name, *, tokenizer_only=False):
    for directory in candidates(name):
        files = verified_files(name, directory, tokenizer_only=tokenizer_only)
        if files:
            return directory, files
    return None


def resolve_model(name, *, tokenizer_only=False):
    model = find_model(name, tokenizer_only=tokenizer_only)
    if model is None:
        raise ValueError(
            f"Modèle {name} absent ou modifié. Vérifier VIDEOFR_AI_CENTER "
            f"ou exécuter bash installer.sh {OPTIONS.get(name, name)}."
        )
    return model


def model_dir(name, *, tokenizer_only=False):
    return resolve_model(name, tokenizer_only=tokenizer_only)[0]
