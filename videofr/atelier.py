"""Entrées, sorties et verrouillage locaux, sans dépendance d'IA."""

import contextlib
import fcntl
import hashlib
import json
import os
import subprocess as sp
import tempfile
import time
import wave
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
MODELS = BASE / "modeles"
LOCKS = BASE / "locks"
LANG = {"de": "deu_Latn", "en": "eng_Latn", "ru": "rus_Cyrl", "ar": "arb_Arab", "he": "heb_Hebr"}
THREADS = min(6, max(1, (os.cpu_count() or 2) // 2))


def worker_python(tool, legacy):
    """Les anciennes installations peuvent encore avoir deux environnements auxiliaires."""
    if (BASE / ".venv/bin" / tool).is_file():
        return BASE / ".venv/bin/python"
    return BASE / legacy / "bin/python"


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def key(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".videofr-", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content.encode("utf8"))
            f.flush()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def save(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


@contextlib.contextmanager
def lock(folder):
    with (folder / ".verrou").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(f"Traitement déjà en cours dans {folder}") from None
        yield f.fileno()


def ff(*args, raw=False, stdin=None):
    return sp.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-y", *map(str, args)],
        check=True,
        input=stdin,
        stdout=sp.PIPE if raw else None,
    ).stdout


def probe(path, *args):
    return json.loads(
        sp.check_output(
            ["ffprobe", "-v", "error", "-of", "json", *args, "-show_streams", "-show_format", path]
        )
    )


def streams(info, kind):
    return [s for s in info["streams"] if s["codec_type"] == kind]


def extract(video, dest, track, limit, rate=16000, channels=1):
    tmp = dest.with_suffix(".tmp.wav")
    ff(
        "-i",
        video,
        "-map",
        f"0:a:{track}",
        *(["-t", limit] if limit else []),
        "-af",
        "aresample=async=1:first_pts=0",
        "-ac",
        channels,
        "-ar",
        rate,
        "-c:a",
        "pcm_s16le",
        tmp,
    )
    with wave.open(str(tmp)) as w:
        if w.getnframes() == 0:
            raise ValueError("Piste audio vide sur la période demandée")
    tmp.replace(dest)


def duration(wav):
    with wave.open(str(wav)) as w:
        return w.getnframes() / w.getframerate()


def timing(folder, name, start, **extra):
    elapsed = round(time.perf_counter() - start, 3)
    print(f"{name} {elapsed:.3f} s", flush=True)
    save(folder / (name + ".json"), dict(secondes=elapsed, **extra))
    return elapsed
