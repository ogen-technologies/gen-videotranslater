"""Point d'entrée VideoFR. Les bibliothèques d'IA sont chargées dans des processus séparés."""

import argparse
import itertools
import json
import math
import os
import shutil
import signal
import subprocess as sp
import sys
import time
from contextlib import nullcontext
from pathlib import Path

from videofr import VERSION_LABEL, rythme
from videofr.atelier import (
    BASE,
    LANG,
    LOCKS,
    MODELS,
    digest,
    duration,
    extract,
    key,
    lock,
    probe,
    read,
    save,
    streams,
    timing,
)
from videofr.export import export
from videofr.horsligne import offline
from videofr.poids import DATA, resolve_model
from videofr.qualite import PROFILES
from videofr.texte import phrases, validate


def options(argv=None):
    p = argparse.ArgumentParser(
        prog="traduire", description="Sous-titrer et doubler en français sur cet ordinateur."
    )
    p.add_argument("--version", action="version", version=VERSION_LABEL)
    p.add_argument("video", type=Path, help="fichier vidéo local")
    p.add_argument(
        "--lang", choices=["auto", *LANG], default="de", help="langue source (allemand par défaut)"
    )
    p.add_argument("--modele", choices=["small", "medium", "large-v3", "turbo"], default="small")
    p.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    p.add_argument("--piste", type=int, default=0, help="index audio à partir de zéro")
    p.add_argument("--essai", type=int, default=0, help="secondes, 0 pour tout")
    p.add_argument(
        "--bloc", type=int, default=180, help="secondes par bloc (recouvrement de 6 s par bord)"
    )
    p.add_argument("--sans-vad", action="store_true")
    p.add_argument(
        "--plage",
        action="append",
        default=[],
        metavar="LANGUE:DÉBUT:FIN",
        help="langue imposée dans cette plage en secondes, répétable",
    )
    p.add_argument("--traduction", choices=["ct2", "torch"], default="ct2")
    p.add_argument("--sortie", type=Path, help="dossier de travail et de sortie dédié")
    p.add_argument(
        "--doubler", action="store_true", help="générer aussi la piste française dans double.mkv"
    )
    p.add_argument(
        "--assembler",
        action="store_true",
        help="Terminer le doublage avec les prises du projet, sans nouvelle synthèse",
    )
    p.add_argument(
        "--isoler", action="store_true", help="Préparer séparément les voix et le fond avec Demucs"
    )
    p.add_argument(
        "--ambiance", action="store_true", help="séparation locale Demucs, implique --doubler"
    )
    group = p.add_mutually_exclusive_group()
    group.add_argument("--extrait", type=float, help="début en secondes de 10 s de voix autorisée")
    group.add_argument("--reference", type=Path, help="WAV autorisé")
    group.add_argument(
        "--voix",
        action="append",
        metavar="P1=FICHIER.wav",
        help="référence autorisée par intervenant, répétable",
    )
    p.add_argument(
        "--duree-extrait", type=float, default=10, help="durée de la référence, 3 à 20 secondes"
    )
    p.add_argument(
        "--source-reference",
        choices=["auto", "originale", "isolee"],
        default="auto",
        help="source des extraits de voix (auto utilise les voix isolées avec --ambiance)",
    )
    p.add_argument(
        "--accord", action="store_true", help="consentement explicite et licite de chaque locuteur"
    )
    p.add_argument(
        "--fidele-strict",
        action="store_true",
        help="conserver le guidage acoustique Fidèle, sans secours par timbre seul",
    )
    p.add_argument(
        "--qualite-voix",
        "--qualite-clonage",
        choices=PROFILES,
        default="rapide",
        help="traitement des références autorisées (rapide par défaut)",
    )
    p.add_argument(
        "--profil-voix",
        action="append",
        default=[],
        metavar="P1=studio",
        help="qualité par intervenant avec --voix, répétable",
    )
    p.add_argument(
        "--intervenants", type=int, default=0, help="nombre de voix à regrouper (2 à 12)"
    )
    p.add_argument(
        "--nettoyer",
        action="store_true",
        help="supprimer les fichiers audio de travail après traitement",
    )
    p.add_argument(
        "--purger", action="store_true", help="supprimer uniquement les fichiers audio de travail"
    )
    a = p.parse_args(argv)
    if a.assembler:
        if a.reference or a.extrait is not None or a.voix or a.purger or a.isoler or a.nettoyer:
            p.error("--assembler réutilise uniquement les prises enregistrées dans le projet.")
        a.doubler = True
    if min(a.essai, a.piste) < 0 or a.bloc < 15 or a.bloc > 1800:
        p.error("Piste et essai positifs ou nuls, blocs de 15 à 1800 s")
    if a.intervenants and not 2 <= a.intervenants <= 12:
        p.error("Préciser entre 2 et 12 intervenants")
    if not 3 <= a.duree_extrait <= 20:
        p.error("La durée doit être comprise entre 3 et 20 secondes")
    if a.extrait is not None and (not math.isfinite(a.extrait) or a.extrait < 0):
        p.error("Début d’extrait incorrect")
    if a.reference or a.extrait is not None or a.voix:
        if not a.accord:
            p.error("Consentement explicite requis avec --accord")
        a.doubler = True
    elif a.qualite_voix != "rapide" or a.profil_voix or a.fidele_strict:
        p.error("Choisir une référence autorisée pour régler la qualité de clonage")
    profiles = {}
    for pair in a.profil_voix:
        name, _, mode = pair.partition("=")
        if (
            mode not in PROFILES
            or name in profiles
            or not any(v.partition("=")[0] == name for v in a.voix or [])
        ):
            p.error(
                "Profil incorrect. Indiquer une fois P1=rapide, P1=fidele ou P1=studio avec --voix P1=…"
            )
        profiles[name] = mode
    a.profil_voix = profiles
    ranges = []
    try:
        for spec in a.plage:
            lang, left, right = spec.split(":")
            left, right = int(left), int(right)
            if lang not in LANG or left < 0 or right <= left:
                raise ValueError
            ranges.append([left, right, lang])
        ranges.sort()
        if any(b > c for (_, b, _), (c, _, _) in itertools.pairwise(ranges)):
            raise ValueError
    except ValueError:
        p.error("Plages invalides ou superposées, par exemple --plage en:31:165")
    a.plage = ranges
    return a


def fingerprints(*models):
    result = {}
    for model in models:
        _, files = resolve_model(model, tokenizer_only=model == "nllb" and "nllb-int8" in models)
        result.update({f"{model}/{name}": sha for name, sha in files.items()})
    return result


def resume_manifest(manifest):
    """Compatibilité des projets v2 sans réécriture du manifeste sur disque."""
    source = "nllb/pytorch_model.bin"
    compact = "nllb/model.safetensors"
    files = manifest.get("modeles")
    if (
        not isinstance(files, dict)
        or files.get(source) != DATA["nllb"]["files"]["pytorch_model.bin"]
    ):
        return manifest
    # CT2 n'utilise que le tokenizer et les poids int8. Pour Torch, seul
    # le fichier compact vérifié restitue exactement les mêmes tenseurs.
    files = files.copy()
    if manifest["parametres"]["traduction"] == "ct2":
        del files[source]
    elif compact not in files:
        del files[source]
        files[compact] = DATA["nllb"]["safetensors_sha256"]
    return {**manifest, "modeles": files}


def job(a):
    v = a.video.expanduser().resolve(strict=True)
    if not v.is_file():
        raise ValueError("Fichier vidéo attendu")
    info = probe(v)
    if not streams(info, "video"):
        raise ValueError("Vidéo absente")
    if a.piste >= len(streams(info, "audio")):
        raise ValueError("Aucune piste audio à cet index")
    length = float(info["format"]["duration"])
    if a.essai:
        length = min(length, a.essai)
    settings = {
        k: getattr(a, k)
        for k in (
            "lang",
            "piste",
            "essai",
            "modele",
            "sans_vad",
            "bloc",
            "plage",
            "traduction",
            "intervenants",
            "device",
        )
    }
    manifest = {"version": 2, "media_sha256": digest(v), "parametres": settings}
    default = v.parent if os.access(v.parent, os.W_OK) else BASE / "resultats"
    folder = a.sortie or default / (v.name[:90] + ".fr-" + key(manifest)[:12])
    folder = folder.expanduser().resolve()
    if v.parent == folder or folder in v.parents:
        raise ValueError("Choisir un dossier de sortie distinct contenant uniquement les résultats")
    if not a.purger:
        models = [a.modele, "nllb"]
        if a.traduction == "ct2":
            models.append("nllb-int8")
        if a.intervenants:
            models.append("locuteurs")
        manifest.update(modeles=fingerprints(*models), bibliotheques=digest(LOCKS / "socle.lock"))
    if len(info["streams"]) > 1 + len(streams(info, "audio")):
        print(
            "Attention, copie de la première vidéo et de tous les audios uniquement. "
            "Les autres flux restent dans le fichier original."
        )
    return v, folder, length, manifest


def gpu_memory():
    try:
        out = sp.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            stderr=sp.DEVNULL,
            timeout=5,
            text=True,
        )
        return int(out.splitlines()[0])
    except (OSError, ValueError, IndexError, sp.SubprocessError):
        return None


def asr(folder, a, fd):
    gpu = gpu_memory() if a.device != "cpu" else None
    threshold = dict(small=1500, turbo=2600, medium=2600, **{"large-v3": 3500})[a.modele]
    devices = ["cpu"]
    if a.device != "cpu":
        print(f"VRAM disponible {gpu} Mio" if gpu is not None else "VRAM non mesurable")
        if gpu is not None and gpu >= threshold:
            devices.insert(0, "cuda")
        else:
            print("GPU indisponible ou mémoire insuffisante, CPU int8")
    for device in devices:
        try:
            if device == "cuda":
                MODELS.mkdir(exist_ok=True)
            with lock(MODELS) if device == "cuda" else nullcontext() as gpu_fd:
                rc = sp.run(
                    [
                        sys.executable,
                        "-u",
                        BASE / "run.py",
                        "moteurs",
                        "asr",
                        folder,
                        a.modele,
                        a.lang,
                        str(int(not a.sans_vad)),
                        str(a.bloc),
                        json.dumps(a.plage),
                        device,
                    ],
                    pass_fds=(fd, gpu_fd) if gpu_fd is not None else (fd,),
                    check=False,
                ).returncode
        except ValueError:
            if device != "cuda":
                raise
            print("GPU déjà utilisé, poursuite sur CPU int8")
            continue
        if rc == 0:
            return
        if device == "cuda":
            print(f"Arrêt CUDA ({rc}), reprise des blocs sur CPU int8")
    raise ValueError("Transcription interrompue, blocs terminés conservés")


def purge(d):
    # Liste fermée. Ne jamais suivre un chemin fourni par un JSON éditable.
    for name in [
        "audio.wav",
        "audio.tmp.wav",
        "parole.tmp.wav",
        "mix.tmp.wav",
        "fr.tmp.wav",
        "mix-fr.tmp.wav",
        "fr.wav",
        "mix.wav",
        "mix-fr.wav",
        "reference.wav",
        "voix.json",
        "double.tmp.mkv",
        "sous-titre.tmp.mkv",
        "audio.sha256.json",
        "rythme.json",
        "rythme-voix.json",
        "apercu.wav",
        "apercu.json",
        "reprise-voix.json",
        "index-voix.json",
        "mixage.json",
        "comparaison-vo-vf.wav",
    ]:
        (d / name).unlink(missing_ok=True)
    for name in ["clips", "travail-voix", "htdemucs", "pistes", "travail-apercu"]:
        path = d / name
        if path.is_symlink():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    for path in d.glob(".videofr-*"):
        if path.is_file():
            path.unlink()
    print("Caches audio, références temporaires et pistes de travail supprimés")


def run(a):
    v, d, length, manifest = job(a)
    if a.purger and not (d / "projet.json").is_file():
        raise ValueError("Dossier VideoFR introuvable")
    if a.assembler and not all(
        (d / f).is_file()
        for f in ("projet.json", "traduction.json", "source.json", "index-voix.json")
    ):
        raise ValueError("Aucun lot de prises à assembler dans ce projet.")
    d.mkdir(exist_ok=True, parents=True, mode=0o700)
    print("Résultats", d, flush=True)
    with lock(d) as fd:
        record = d / "projet.json"
        if record.exists():
            old = read(record)
            if old["media_sha256"] != manifest["media_sha256"] or (
                not a.purger and resume_manifest(old) != resume_manifest(manifest)
            ):
                raise ValueError(
                    "Média, paramètres ou modèles modifiés. Choisir un autre --sortie pour préserver les corrections."
                )
        elif any(f.name != ".verrou" for f in d.iterdir()):
            raise ValueError("Dossier non vide sans manifeste. Choisir un autre --sortie.")
        else:
            save(record, manifest)
        if a.purger:
            purge(d)
            return
        if a.isoler and not (a.doubler or a.ambiance):
            from videofr.voix import isolate

            isolate(v, d, a, fd)
            return
        src, target, wav = d / "source.json", d / "traduction.json", d / "audio.wav"
        if not src.exists():
            checksum = d / "audio.sha256.json"
            if not (wav.exists() and checksum.exists() and read(checksum) == digest(wav)):
                start = time.perf_counter()
                extract(v, wav, a.piste, a.essai)
                save(checksum, digest(wav))
                timing(d, "extraction", start)
            if abs(duration(wav) - length) > 0.25:
                print(f"Attention, durée audio {duration(wav):.3f} s, vidéo {length:.3f} s")
            asr(d, a, fd)
            speech = rythme.analyse(d, manifest, wav=wav)
            data = phrases(d, speech=speech)
            if a.intervenants:
                from videofr.locuteurs import assign

                assign(data["rows"], wav, a.intervenants)
            save(src, data)
            # Tous les consommateurs de l'extraction ont terminé. Les références
            # vocales sont lues directement dans la vidéo ou les pistes isolées.
            wav.unlink(missing_ok=True)
            checksum.unlink(missing_ok=True)
        if not target.exists():
            save(target, read(src)["rows"])
        rows = read(target)
        validate(rows, length, translated=False)
        if any(not r["fr"].strip() for r in rows):
            if a.assembler:
                raise ValueError("La traduction a changé. Terminer son édition avant de reprendre.")
            sp.run(
                [sys.executable, "-u", BASE / "run.py", "moteurs", "mt", d, a.traduction],
                pass_fds=(fd,),
                check=True,
            )
        before = digest(target)
        export(v, d, a.piste, a.essai, length, media_sha=manifest["media_sha256"])
        if a.doubler or a.ambiance:
            from videofr.voix import dub

            if before != digest(target):
                raise ValueError("Corrections reçues pendant l’export. Relancer pour les intégrer.")
            dub(v, d, a, length, fd, media_sha=manifest["media_sha256"])
        if before != digest(target):
            raise ValueError("Corrections reçues pendant l’export. Relancer pour les intégrer.")
        if a.nettoyer:
            purge(d)
        print("Terminé", d, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        args = options()
        offline()
        run(args)
    except KeyboardInterrupt:
        sys.exit("Interrompu. Relancer la même commande pour reprendre.")
    except (ValueError, KeyError, OSError, RuntimeError, sp.SubprocessError) as error:
        sys.exit(f"Erreur VideoFR — {error}")
