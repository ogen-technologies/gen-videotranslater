"""Séparation CPU hors ligne. Les deux stems sont publiés ensemble."""

import os
import sys
import time
from pathlib import Path

from videofr.atelier import digest, extract, read, save, timing
from videofr.horsligne import offline
from videofr.poids import DATA, model_dir

((DEMUCS, EXPECTED),) = DATA["demucs"]["files"].items()


def ready(d):
    stems = d / "htdemucs/mix"
    try:
        record = read(stems / "ok.json")
        return record["modele"] == EXPECTED and all(
            (stems / name).is_file() and digest(stems / name) == record[name]
            for name in ("vocals.wav", "no_vocals.wav")
        )
    except (FileNotFoundError, TypeError, ValueError, KeyError):
        return False


def separate(video, d, track, limit):
    offline()
    stems = d / "htdemucs/mix"
    record = stems / "ok.json"
    if ready(d):
        print("Pistes Demucs réutilisées")
        return
    os.environ["TORCH_HOME"] = str(model_dir("demucs"))
    os.environ["OMP_NUM_THREADS"] = "4"
    os.environ["MKL_NUM_THREADS"] = "4"
    start = time.perf_counter()
    extract(video, d / "mix.wav", track, limit, 44100, 2)
    from demucs.separate import main

    main(
        [
            "-d",
            "cpu",
            "--two-stems",
            "vocals",
            "--shifts",
            "0",
            "-n",
            "htdemucs",
            "-o",
            str(d),
            str(d / "mix.wav"),
        ]
    )
    files = {f: digest(stems / f) for f in ("vocals.wav", "no_vocals.wav")}
    save(record, dict(modele=EXPECTED, **files))
    (d / "mix.wav").unlink()
    timing(d, "separation", start)


if __name__ == "__main__":
    v, folder, track, limit = sys.argv[1:]
    separate(Path(v), Path(folder), int(track), int(limit))
