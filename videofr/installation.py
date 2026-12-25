"""Seul le téléchargement explicite des modèles utilise le réseau. Ne lit aucun média."""

import os
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

from videofr.atelier import BASE, MODELS, digest, lock
from videofr.cache_voix import PUBLIC, REV, init
from videofr.poids import DATA, INSTALL_MODELS, find_model, model_dir, verified_files
from videofr.separation import DEMUCS, EXPECTED


def fetch(url, dest, expected):
    if not expected:
        raise ValueError(f"Empreinte manquante pour {dest.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and digest(dest) == expected:
        return
    print("Téléchargement", dest.name, flush=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urlopen(url, timeout=90) as response, tmp.open("wb") as stream:
            shutil.copyfileobj(response, stream, 2**20)
        if not tmp.stat().st_size or digest(tmp) != expected:
            raise ValueError(f"Empreinte invalide pour {dest.name}")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def compact_nllb(directory):
    """Cette révision distribue en float32 des valeurs exactement représentables en float16."""
    import torch
    from safetensors.torch import save_file

    source = directory / "pytorch_model.bin"
    if digest(source) != DATA["nllb"]["files"][source.name]:
        raise ValueError("Poids NLLB non validés.")
    tensors = torch.load(source, map_location="cpu", weights_only=True, mmap=True)
    shared = tensors["model.shared.weight"]
    compact = {}
    for name, tensor in tensors.items():
        if name != "model.shared.weight" and tensor.data_ptr() == shared.data_ptr():
            continue
        half = tensor.half()
        if not torch.equal(half.float().view(torch.int32), tensor.view(torch.int32)):
            raise ValueError(f"Conversion NLLB non exacte pour {name}.")
        compact[name] = half
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        output = Path(tmp) / "model.safetensors"
        save_file(compact, output, metadata={"format": "pt"})
        if digest(output) != DATA["nllb"]["safetensors_sha256"]:
            raise ValueError("Empreinte invalide après conversion NLLB.")
        output.replace(directory / output.name)
    source.unlink()


def install(name):
    model = INSTALL_MODELS.get(name, name)
    found = find_model(model)
    if found:
        if name == "voix":
            init()
        print("Réutilisé", name, found[0], flush=True)
        return
    # Un cache partagé incomplet ne doit jamais devenir une destination d'écriture.
    dest = MODELS / model
    if not dest.resolve().is_relative_to(MODELS):
        raise ValueError(f"Dossier de modèles externe en lecture seule — {dest}")
    if name == "ambiance":
        fetch(
            "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/" + Path(DEMUCS).name,
            dest / DEMUCS,
            EXPECTED,
        )
    elif name == "voix":
        for filename, rev in REV.items():
            fetch(
                f"https://huggingface.co/{PUBLIC}/resolve/{rev}/languages/french/{filename}",
                dest / Path(filename).name,
                DATA["voix"][filename],
            )
        init()
    elif name == "nllb-int8":
        with tempfile.TemporaryDirectory(dir=MODELS) as tmp:
            out = Path(tmp) / "ct2"
            sp.run(
                [
                    BASE / ".venv/bin/ct2-transformers-converter",
                    "--model",
                    model_dir("nllb"),
                    "--output_dir",
                    out,
                    "--quantization",
                    "int8",
                ],
                check=True,
                env={**os.environ, "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "6"},
            )
            if not verified_files(name, out):
                raise ValueError("Conversion NLLB int8 incomplète ou modifiée.")
            dest.mkdir(exist_ok=True)
            for filename in DATA[name]["files"]:
                (out / filename).replace(dest / filename)
    else:
        meta = DATA[name]
        url = f"https://huggingface.co/{meta['repo']}/resolve/{meta['revision']}/"
        for filename, sha in meta["files"].items():
            remote = "voxceleb_resnet34_LM.onnx" if name == "locuteurs" else filename
            fetch(url + remote, dest / filename, sha)
        if name == "nllb":
            compact_nllb(dest)
    print("Disponible localement", name, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        MODELS.mkdir(exist_ok=True)
        with lock(MODELS):
            for name in sys.argv[1:]:
                install(name)
    except (OSError, ValueError, sp.SubprocessError) as error:
        sys.exit(f"Installation incomplète. Les poids déjà validés sont conservés. {error}")
