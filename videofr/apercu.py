"""Synthétise une réplique dans un espace isolé sans toucher au dernier montage."""

import os
import shutil
import signal
import subprocess as sp
import sys
from pathlib import Path

from videofr.ai_center import ENGINE, require_clone
from videofr.atelier import digest, lock, probe, read, save
from videofr.horsligne import offline
from videofr.qualite import profiles
from videofr.synthese import synth
from videofr.texte import validate
from videofr.video import options
from videofr.voix import isolate, isolated_reference, references


def preview(d, index, version, a):
    source = a.video.resolve(strict=True)
    with lock(d) as fd:
        record = read(d / "projet.json")
        p = record["parametres"]
        if digest(source) != record["media_sha256"]:
            raise ValueError("La vidéo a changé depuis la transcription.")
        if version != digest(d / "traduction.json"):
            raise ValueError("Le texte a changé. Rouvrir le projet.")
        length = float(probe(source)["format"]["duration"])
        if p["essai"]:
            length = min(length, p["essai"])
        rows = read(d / "traduction.json")
        validate(rows, length)
        if not 0 <= index < len(rows) or rows[index].get("muet"):
            raise ValueError("Choisir une réplique à doubler.")
        row = rows[index]
        if a.voix or a.reference or a.extrait is not None:
            require_clone()
        tmp = d / "travail-apercu"
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(mode=0o700)
        try:
            a.piste, a.essai = p["piste"], p["essai"]
            if isolated_reference(a) and (
                a.extrait is not None or any("=@" in s for s in a.voix or [])
            ):
                isolate(source, d, a, fd)
                (tmp / "htdemucs").symlink_to(d / "htdemucs", target_is_directory=True)
            refs = references(tmp, a, [row], source, length)
            save(tmp / "traduction.json", [row])
            report = synth(
                tmp,
                refs,
                fd,
                cache=d / "clips",
                profiles=profiles(a, refs),
                first_segment=index + 1,
                strict=a.fidele_strict,
            )[0]
            clip = d / "clips" / read(tmp / "voix.json")[0]
            if version != digest(d / "traduction.json"):
                raise ValueError("Le texte a changé pendant la synthèse.")
            shutil.copyfile(clip, tmp / "apercu.wav")
            (tmp / "apercu.wav").replace(d / "apercu.wav")
            save(d / "apercu.json", {**report, "sha256": digest(clip)})
            print("Aperçu prêt avec", ENGINE if refs else "Estelle")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    offline()
    try:
        preview(Path(sys.argv[1]).resolve(), int(sys.argv[2]), sys.argv[3], options(sys.argv[4:]))
    except KeyboardInterrupt:
        sys.exit("Aperçu annulé.")
    except (OSError, ValueError, RuntimeError, sp.SubprocessError) as error:
        sys.exit(f"Aperçu impossible — {error}")
