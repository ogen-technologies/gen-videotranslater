"""Synthèse locale par lots. Un seul moteur chargé à la fois, un cache par réplique."""

import json
import os
import re
import signal
import subprocess as sp
import sys
import tempfile
import time
import wave
from pathlib import Path

from videofr import raccord
from videofr.ai_center import (
    ENGINE,
    RATE,
    IncompleteSpeech,
    Qwen,
    RunawaySpeech,
    require_clone,
    runtime_env,
    verify_files,
)
from videofr.atelier import BASE, LOCKS, digest, key, read, save, timing, worker_python
from videofr.cache_voix import CACHE, init
from videofr.horsligne import offline
from videofr.qualite import PROFILES, VARIANTS, Inspector, check_model

PARTIAL = 75
NATIVE_FAILURES = {-signal.SIGABRT, -signal.SIGSEGV, -signal.SIGBUS, -signal.SIGFPE}


def speech_text(row, *, group_millions=True):
    from videofr.nombres import pronounce

    return pronounce(
        (row.get("oral", "").strip() or row["fr"]).strip(), group_millions=group_millions
    )


class Estelle:
    def __init__(self):
        os.environ.update(HF_HUB_CACHE=str(CACHE), OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
        import torch
        from pocket_tts import TTSModel

        self.torch = torch
        self.model = TTSModel.load_model(language="french")
        if self.model.sample_rate != RATE:
            raise ValueError("Fréquence de sortie incompatible avec le montage.")
        self.state = self.model.get_state_for_audio_prompt("estelle")

    def render(self, name, text):
        self.torch.manual_seed(int(name[:12], 16))
        return self.model.generate_audio(self.state, text).detach().cpu().numpy().reshape(-1)

    def close(self):
        self.state = self.model = None


def write_clip(path, audio):
    import numpy as np

    if not len(audio) or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 0.001:
        raise ValueError("Synthèse vide ou invalide")
    pcm = np.rint(audio * (30000 / max(1.0, float(np.max(np.abs(audio)))))).astype("<i2")
    tmp = path.with_suffix(".tmp.wav")
    try:
        with wave.open(str(tmp), "wb") as stream:
            stream.setparams((1, 2, RATE, 0, "NONE", "NONE"))
            stream.writeframes(pcm.tobytes())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def generate_take(engine, job, data):
    """Un seul essai acoustique en cas de dépassement, puis le même vecteur vocal."""
    n, filename, text, ref, mode = job
    transcript = data["transcripts"][ref] if mode == "fidele" else None
    alternative = data["alternatives"].get(filename)
    if alternative and filename in data["timbre"]:
        print(
            f"Segment {n} · nouvel essai avec le timbre du même extrait après contrôle des mots.",
            flush=True,
        )
        return engine.render(Path(ref), text, None, segment=n, rescue=data["rescue"]), alternative
    try:
        audio = engine.render(Path(ref), text, transcript, segment=n, rescue=data["rescue"])
        return audio, filename
    except RunawaySpeech as error:
        if mode != "fidele" or not alternative:
            raise
        print(f"Segment {n} · {error}. Reprise avec le timbre seul du même extrait.", flush=True)
        # Le moteur garde le même ref_spk_emb en mémoire. Seuls ref_codes et ref_text
        # sont écartés. Le résultat ne peut pas remplacer une prise Fidèle stricte.
        audio = engine.render(Path(ref), text, None, segment=n, rescue=data["rescue"])
        return audio, alternative


def worker(custom):
    """Le texte et les chemins passent par un tube anonyme, sans serveur ni profil vocal."""
    data = json.load(sys.stdin)
    directory = Path(data["folder"])
    start = time.perf_counter()
    engine = Qwen() if custom else Estelle()
    name = ENGINE if custom else "Estelle"
    failed = False
    try:
        timing(directory, "chargement_qwen" if custom else "chargement_voix", start)
        for sequence, job in enumerate(data["jobs"], 1):
            n, filename, text, ref, mode = job
            if bool(ref) != custom:
                raise ValueError("Affectation de voix incohérente. Rendu annulé.")
            actual = filename
            started = time.perf_counter()
            try:
                if custom:
                    audio, actual = generate_take(engine, job, data)
                else:
                    audio = engine.render(Path(filename).stem, text)
                dest = Path(data["cache"]) / actual
                write_clip(dest, audio)
                save(
                    dest.with_suffix(".controle.json"),
                    {
                        "sha256": digest(dest),
                        "repris": custom and (actual != filename or engine.recovered),
                        "timbre_seul": actual != filename,
                    },
                )
            except IncompleteSpeech as error:
                # Un refus local ne doit pas faire perdre les répliques suivantes.
                failed = True
                if n not in data["progress"]["segments"]:
                    data["progress"]["segments"].append(n)
                save(
                    directory / "reprise-voix.json",
                    {
                        **data["progress"],
                        "conservees": data["done"],
                        "controlees": data["progress"].get("controlees", 0),
                    },
                )
                status = "à vérifier" if data["rescue"] else "en attente de reprise"
                print(f"Segment {n} {status} · {PROFILES[mode]} · {error}", flush=True)
                continue
            except (ValueError, RuntimeError) as error:
                raise ValueError(f"{name}, segment {n} — {error}") from error
            data["done"] += 1
            method = "timbre seul à contrôler" if actual != filename else PROFILES.get(mode, name)
            save(directory / "reprise-voix.json", {**data["progress"], "conservees": data["done"]})
            print(
                f"Prise calculée {sequence}/{len(data['jobs'])} (segment {n}, {method}, "
                f"audio {len(audio) / RATE:.2f} s, calcul {time.perf_counter() - started:.2f} s)",
                flush=True,
            )
    finally:
        engine.close()
    return PARTIAL if failed else 0


def clip_check(path):
    """Les anciennes prises sans empreinte restent utilisables après contrôle du PCM."""
    if not path.is_file():
        return None
    try:
        marker = path.with_suffix(".controle.json")
        if marker.is_file():
            record = read(marker)
            if record["sha256"] == digest(path) and isinstance(record["repris"], bool):
                return record
            return None
        with wave.open(str(path), "rb") as src:
            if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, RATE):
                return None
            data = src.readframes(src.getnframes())
            if len(data) == src.getnframes() * 2 and any(data):
                return {"repris": False, "sha256": digest(path)}
    except (OSError, EOFError, wave.Error, TypeError, KeyError, ValueError):
        return None
    return None


class TakeCache:
    """Un résultat de secours ne doit jamais passer pour une prise acoustique stricte."""

    def __init__(self, directory, inspector, stamp):
        self.directory = directory
        self.inspector = inspector
        self.stamp = stamp
        self.targets = {}
        self.rapid = set()
        self.recoverable = set()
        self.check_unavailable = False
        self.alternatives = {}
        self.timbre = set()
        self.accepted = {}
        self.people = {}
        self.tried = set()

    def monitor(self, name, segment, text, strict, person="P1", *, rapid=False):
        self.targets[name] = (segment, text)
        self.people[name] = person
        if rapid:
            self.rapid.add(name)
        elif not strict:
            self.alternatives[name] = key(["timbre-secours-v1", name]) + ".wav"
        if (rapid or not strict) and raccord.word(text):
            self.recoverable.add(name)

    def can_check_word(self, name):
        """Rapide ne charge pas Whisper pour les prises ordinaires."""
        if name not in self.recoverable or self.check_unavailable:
            return False
        if self.stamp is None:
            try:
                self.stamp = check_model("small")
            except (OSError, ValueError) as error:
                self.check_unavailable = True
                print(f"Contrôle des mots isolés indisponible. {error}", flush=True)
                return False
        return True

    def needs_review(self, name):
        return name in self.targets and name not in self.rapid

    def verified(self, name):
        # Une prise contrôlée au début d'un long lot a pu être modifiée entre-temps.
        if name in self.accepted:
            path, record = self.accepted[name]
            if path.is_file() and digest(path) == record["sha256"]:
                return path, record
        return None

    def splice(self, name, *, create):
        """Chercher le mot dans les prises du même intervenant et du même profil."""
        if not self.can_check_word(name):
            return False
        n, text = self.targets[name]
        target = raccord.word(text)
        if not target:
            return False
        prefix_path = self.prefix_path(name)
        previous = clip_check(prefix_path)
        if (
            previous
            and previous.get("contexte") is True
            and previous.get("timbre_seul") is True
            and previous.get("repris") is True
        ):
            self.accepted[name] = prefix_path, previous
            return True
        pending = []
        # Les phrases brèves donnent des repères plus précis et coûtent moins à vérifier.
        candidates = sorted(self.targets.items(), key=lambda entry: len(entry[1][1]))
        for origin, (number, sentence) in candidates:
            if (origin in self.rapid) != (name in self.rapid):
                continue
            if self.people[origin] != self.people[name] or not raccord.starts_with(
                sentence, target
            ):
                continue
            donor = self.verified(origin)
            if not donor:
                continue
            source, info = donor
            if info.get("ecart_texte") or info.get("raccord") or info.get("timbre_seul"):
                continue
            path = self.directory / (key(["raccord-v2", name, origin, info["sha256"]]) + ".wav")
            record = clip_check(path)
            part = record.get("raccord") if record else None
            if not (
                isinstance(part, dict)
                and isinstance(part.get("mot"), str)
                and raccord.word(part["mot"]) == target
                and isinstance(part.get("debut"), (float, int))
                and isinstance(part.get("fin"), (float, int))
                and 0 <= part["debut"] < part["fin"] <= 8
                and part["fin"] - part["debut"] <= 2
                and record.get("repris")
                and not record.get("timbre_seul")
            ):
                if create and len(pending) < 3 and path not in self.tried:
                    pending.append((number, sentence, source, path))
                continue
            return self.use_splice(name, number, path, record)

        # Un raccord déjà validé prime sur toute nouvelle recherche, même si
        # sa phrase d'origine est examinée en dernier.
        for number, sentence, source, path in pending:
            self.tried.add(path)
            print(f"Segment {n} · examen du début de la prise {number}.", flush=True)
            if name in self.rapid:
                # Les donneurs Fidèle ont déjà passé ce contrôle dans resolve().
                verdict = self.inspector.review(sentence, source, self.stamp)
                if not verdict["valide"] or verdict["ecart"]:
                    continue
            match = raccord.extract_word(self.inspector, source, target, allow_lead=True)
            if not match:
                continue
            audio, region = match
            tmp = path.with_suffix(".extrait.wav")
            try:
                write_clip(tmp, audio)
                if not raccord.confirm(self.inspector, tmp, target):
                    continue
                record = {"sha256": digest(tmp), "repris": True, "raccord": region}
                tmp.replace(path)
                save(path.with_suffix(".controle.json"), record)
            finally:
                tmp.unlink(missing_ok=True)
            return self.use_splice(name, number, path, record)
        return False

    def use_splice(self, name, number, path, record):
        record["raccord"]["origine"] = number
        self.accepted[name] = path, record
        print(
            f"Segment {self.targets[name][0]} · mot isolé repris de la prise {number} et contrôlé en français.",
            flush=True,
        )
        return True

    def prefix_path(self, name):
        return self.directory / (key(["mot-en-contexte-v1", name, self.stamp]) + ".wav")

    def take_prefix(self, name, source):
        if not self.can_check_word(name) or not clip_check(source):
            return False
        n, text = self.targets[name]
        target = raccord.word(text)
        if not target:
            return False
        audio = raccord.extract_prefix(self.inspector, source, target)
        if audio is None:
            return False
        path = self.prefix_path(name)
        tmp = path.with_suffix(".extrait.wav")
        try:
            write_clip(tmp, audio)
            if not raccord.confirm(self.inspector, tmp, target):
                return False
            record = {"sha256": digest(tmp), "repris": True, "timbre_seul": True, "contexte": True}
            tmp.replace(path)
            save(path.with_suffix(".controle.json"), record)
            self.accepted[name] = path, record
            print(f"Segment {n} · mot isolé vérifié après synthèse en contexte.", flush=True)
            return True
        finally:
            tmp.unlink(missing_ok=True)

    def resolve(self, name):
        if name in self.accepted:
            return self.accepted[name]
        for candidate in (name, self.alternatives.get(name)):
            if not candidate or (candidate == name and name in self.timbre):
                continue
            path = self.directory / candidate
            record = clip_check(path)
            if not record or bool(record.get("timbre_seul")) != (candidate != name):
                continue
            if self.needs_review(name):
                _, text = self.targets[name]
                result = self.inspector.review(text, path, self.stamp)
                if not result["valide"]:
                    if name in self.alternatives:
                        self.timbre.add(name)
                    continue
                if result["ecart"]:
                    record["ecart_texte"] = True
            self.accepted[name] = path, record
            return path, record
        return None


def run_worker(exe, custom, params, fd):
    if not exe.is_file():
        raise ValueError(f"Environnement vocal absent — {exe}")
    worker_mode = "--accord" if custom else "--estelle"
    engine = ENGINE if custom else "Estelle"
    print(f"{engine} — chargement sur CPU", flush=True)
    result = sp.run(
        [exe, "-BEsu", BASE / "run.py", "synthese", worker_mode],
        check=False,
        input=json.dumps(params),
        text=True,
        env=runtime_env(),
        pass_fds=(fd,),
        stderr=sp.PIPE,
        errors="replace",
    )
    # GGML sonde aussi CUDA à l'initialisation du moteur CPU.
    errors = [
        line
        for line in result.stderr.splitlines()
        if not line.startswith("ggml_cuda_init: failed to initialize CUDA")
    ]
    for line in errors:
        print(line, file=sys.stderr, flush=True)
    if result.returncode and not (
        custom and (result.returncode == PARTIAL or result.returncode in NATIVE_FAILURES)
    ):
        hint = errors[-1][:350] if errors else "Voir le journal."
        raise ValueError(
            f"Arrêt de {engine} ({result.returncode}). Clips terminés conservés. {hint}"
        )
    return result.returncode


def recover_prefixes(folder, store, failed, python, fd):
    """Dernier essai, réservé à la synthèse autorisée. La phrase d'appui ne va jamais dans le cache."""
    jobs = [j for j in failed if store.can_check_word(j[1])]
    if not jobs:
        return 0
    print(f"Contrôle en contexte de {len(jobs)} mot(s) isolé(s).", flush=True)
    # Une interruption brutale laisse au pire des données dans le dossier de
    # travail de la voix, nettoyé par le prochain traitement et par la purge.
    scratch = folder / "travail-voix"
    scratch.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix=".contexte-") as tmp:
        params = {
            "folder": tmp,
            "cache": tmp,
            "total": len(jobs),
            "done": 0,
            "progress": {"segments": []},
            "jobs": [
                (n, name, raccord.carrier_text(text), ref, "rapide")
                for n, name, text, ref, _ in jobs
            ],
            "rescue": True,
            "alternatives": {},
            "timbre": [],
            "transcripts": {},
        }
        run_worker(python, True, params, fd)
        return sum(store.take_prefix(name, Path(tmp) / name) for _, name, *_ in jobs)


def short_target(job, store):
    """Un mot isolé est un mauvais indicateur de la qualité générale de la référence."""
    target = raccord.word(job[2]) if job[1] in store.recoverable else None
    return target if target and len(target) <= 5 else None


def prioritize_short_jobs(jobs, store):
    """Tester les mots très courts et leurs donneurs éventuels dès le premier lot."""
    if len(jobs) <= 20:
        return jobs
    priority = []
    for job in jobs:
        name = job[1]
        target = short_target(job, store)
        if not target:
            continue
        priority.append(job)
        donors = [
            other
            for other in jobs
            if other[1] in store.targets
            and store.people[other[1]] == store.people[name]
            and raccord.starts_with(other[2], target)
        ]
        priority.extend(sorted(donors, key=lambda x: len(x[2]))[:3])
        if len(priority) >= 16:
            break
    order = list(dict.fromkeys(item[1] for item in priority))
    ranks = {name: i for i, name in enumerate(order)}
    return sorted(jobs, key=lambda item: ranks.get(item[1], len(order)))


def generate_batches(folder, store, batches, progress, transcripts, python, fd):
    """Garder un seul moteur vocal actif et contrôler les prises avant la suite du lot."""
    total = progress["prises"]
    done = total - sum(map(len, batches.values()))
    checkpoint = folder / "reprise-voix.json"
    save(checkpoint, {**progress, "conservees": done})
    print(f"Voix {done} / {total} ({done} en cache, {total - done} à générer)", flush=True)
    delayed = []
    unresolved = []
    restarts = 0

    def execute(jobs, custom, rescue=False):
        nonlocal done, restarts
        exe = python if custom else worker_python("pocket-tts", ".voix")
        pending = jobs
        failures = []
        while pending:
            params = {
                "folder": str(folder),
                "cache": str(store.directory),
                "total": total,
                "progress": {
                    **progress,
                    "controlees": done,
                    "segments": [j[0] for j in unresolved + delayed if j not in pending],
                },
                "done": done,
                "jobs": pending,
                "rescue": rescue,
                "transcripts": transcripts if custom else {},
                "alternatives": store.alternatives if custom else {},
                "timbre": sorted(store.timbre) if custom else [],
            }
            outcome = run_worker(exe, custom, params, fd)
            missing = []
            review = sum(store.needs_review(job[1]) for job in pending)
            reviewed = 0
            for job in pending:
                if not store.resolve(job[1]):
                    missing.append(job)
                if store.needs_review(job[1]):
                    reviewed += 1
                    if reviewed == review or reviewed % 5 == 0:
                        print(f"Contrôle local du lot {reviewed}/{review}", flush=True)
            done += len(pending) - len(missing)
            print(
                f"Voix {done} / {total} (prises vérifiées, {len(missing)} à reprendre dans ce lot)",
                flush=True,
            )
            if outcome in NATIVE_FAILURES:
                print(
                    f"Arrêt natif de {ENGINE} ({outcome}). {done}/{total} prises vérifiées.",
                    flush=True,
                )
                if restarts < 2 and len(missing) > 1 and not rescue:
                    restarts += 1
                    failures.append(missing[0])
                    pending = missing[1:]
                    continue
            failures.extend(missing)
            break
        return failures

    def try_splices(jobs):
        nonlocal done
        rest = [job for job in jobs if not store.splice(job[1], create=True)]
        if len(rest) < len(jobs):
            done += len(jobs) - len(rest)
            print(f"Voix {done} / {total} (raccords vérifiés)", flush=True)
        return rest

    retried = 0
    tried_context = set()
    for custom, jobs in batches.items():
        if not jobs:
            continue
        if custom and (store.alternatives or store.recoverable):
            # Trois vraies répliques, conservées pour le montage. Éviter de traiter le film
            # entier avec un conditionnement inutilisable sur toutes les phrases d'essai.
            pilot = [
                job for job in jobs if job[1] in store.alternatives and not short_target(job, store)
            ][:3]
            if len(pilot) == 3 and len(jobs) > 3:
                print("Essai sur trois nouvelles prises avant le reste du film.", flush=True)
                jobs = [job for job in jobs if job not in pilot]
                failures = execute(pilot, True)
                if len(failures) == len(pilot):
                    retried += len(failures)
                    failures = execute(failures, True, True)
                    if len(failures) == len(pilot):
                        save(
                            checkpoint,
                            {**progress, "segments": [j[0] for j in failures], "conservees": done},
                        )
                        raise ValueError(
                            f"Les trois prises d’essai restent inutilisables. {done}/{total} conservées. "
                            "Vérifier la référence et les mots dans Écoute avant de reprendre."
                        )
                    unresolved.extend(failures)
                else:
                    delayed.extend(failures)
            # Contrôles réguliers et reprise au fil de l'eau, sans rechargement par phrase.
            jobs = prioritize_short_jobs(jobs, store)
            for start in range(0, len(jobs), 20):
                delayed.extend(execute(jobs[start : start + 20], True))
                # Un donneur peut arriver après le mot manquant, dans ce lot ou un suivant.
                delayed = try_splices(delayed)
                unresolved = try_splices(unresolved)
                # Résoudre les très petits fragments pendant que le film est encore au début.
                # Le lot suivant peut apporter une autre prise utilisable pour un raccord.
                early = [j for j in delayed if short_target(j, store)]
                if early and start + 20 < len(jobs):
                    print("Reprise anticipée des mots isolés.", flush=True)
                    retried += len(early)
                    missed = execute(early, True, True)
                    delayed = [job for job in delayed if job not in early]
                    if missed:
                        tried_context.update(j[1] for j in missed)
                        done += recover_prefixes(folder, store, missed, python, fd)
                        unresolved.extend(j for j in missed if not store.verified(j[1]))
                        print(f"Voix {done} / {total} (mots isolés contrôlés)", flush=True)
                    for n, name, text, *_ in missed:
                        if not store.verified(name):
                            print(
                                f"Segment {n} « {text} » à vérifier dans Traduction. "
                                "Recherche d’un raccord dans les prises suivantes.",
                                flush=True,
                            )
                save(
                    checkpoint,
                    {
                        **progress,
                        "segments": [j[0] for j in unresolved + delayed],
                        "conservees": done,
                    },
                )
        else:
            missed = execute(jobs, custom)
            if custom:
                delayed.extend(missed)
    delayed = try_splices(delayed)
    if delayed:
        print(
            f"Seconde passe sur {len(delayed)} prise(s) manquante(s) avec la même référence.",
            flush=True,
        )
        retried += len(delayed)
        unresolved.extend(execute(delayed, True, True))
    if unresolved and store.recoverable:
        rest = try_splices(unresolved)
        candidates = [job for job in rest if job[1] not in tried_context]
        done += recover_prefixes(folder, store, candidates, python, fd)
        print(f"Voix {done} / {total} (contrôle final)", flush=True)
    return retried


def save_index(folder, progress, names):
    payload = {**progress, "noms": names, "prononciation": 2}
    save(folder / "index-voix.json", {"cle": key(payload), "lot": payload})


def _read_index(folder):
    try:
        record = read(folder / "index-voix.json")
        data = record["lot"]
        if (
            key(data) == record["cle"]
            and isinstance(data["traduction"], str)
            and isinstance(data["qualites"], dict)
            and not set(data["qualites"].values()) - {"rapide", "fidele"}
            and isinstance(data["noms"], list)
            and isinstance(data["ambiance"], bool)
            and isinstance(data["fidele_strict"], bool)
        ):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise ValueError("Index des prises absent, modifié ou périmé. Reprendre le doublage.")


def load_index(folder, version):
    data = _read_index(folder)
    if data["traduction"] != version:
        raise ValueError("Index des prises périmé. Reprendre le doublage.")
    return data


def voice_settings(folder):
    """Conserver les réglages après une correction, sans réutiliser un montage périmé."""
    try:
        data = _read_index(folder)
    except ValueError:
        return {}
    return {
        key: data[key]
        for key in ("qualites", "reperes_video", "isolee", "fidele_strict")
        if key in data
    }


def synth(
    folder,
    refs,
    fd,
    cache=None,
    profiles=None,
    *,
    first_segment=1,
    montage=None,
    strict=False,
    saved_names=None,
    pronunciation=2,
):
    version = digest(folder / "traduction.json")
    rows = read(folder / "traduction.json")
    cache = cache or folder / "clips"
    cache.mkdir(mode=0o700, exist_ok=True)
    start = time.perf_counter()
    voices = {r.get("intervenant", "P1") for r in rows if not r.get("muet")}
    assembling = saved_names is not None
    if not voices or refs.keys() - voices:
        raise ValueError("Référence sans réplique à doubler ou toutes les répliques sont muettes.")
    profiles = profiles or {name: "rapide" for name in refs}
    if set(profiles.values()) - PROFILES.keys() or (
        not assembling and set(refs) != profiles.keys()
    ):
        raise ValueError("Profils de voix incohérents.")
    if assembling and (
        refs
        or set(profiles) - voices
        or "studio" in profiles.values()
        or not isinstance(saved_names, list)
        or len(saved_names) != len(rows)
    ):
        raise ValueError("Index des prises incompatible avec le montage.")
    inspector = Inspector()
    modes = set(profiles.values())
    asr_stamp = None
    if modes - {"rapide"}:
        asr_stamp = check_model("small")
    if "studio" in modes:
        stamp = [asr_stamp, check_model("locuteurs"), digest(LOCKS / "locuteurs.lock")]
    actors = {}
    python = None
    if refs:
        python = require_clone()
        identity = verify_files()
        for person, ref in refs.items():
            actors[person] = (identity, digest(ref))
    if not assembling and voices - refs.keys():
        public = init()
        identity = key(
            [
                public["model.safetensors"],
                public["tokenizer.json"],
                digest(LOCKS / "voix.lock"),
            ]
        )
        estelle = (identity, public["estelle.safetensors"])
        for person in voices - refs.keys():
            actors[person] = estelle
    plans, batches, seen = [], {True: [], False: []}, set()
    store = TakeCache(cache, inspector, asr_stamp)
    studio_actors = {actors[who] for who, mode in profiles.items() if mode == "studio"}
    if "fidele" in modes and not strict and not assembling:
        print(
            "Fidèle · secours par le timbre du même extrait et contrôle des mots en français.",
            flush=True,
        )
    transcripts = {}
    for i, row in enumerate(rows, first_segment):
        if row.get("muet"):
            plans.append(None)
            continue
        person = row.get("intervenant", "P1")
        text = speech_text(row, group_millions=not assembling or pronunciation >= 2)
        profile = profiles.get(person, "estelle")
        ref = refs.get(person)
        takes = {}
        for mode in VARIANTS if profile == "studio" else (profile,):
            if assembling:
                name = saved_names[i - first_segment]
                if not isinstance(name, str) or not re.fullmatch(r"[a-f0-9]{64}\.wav", name):
                    raise ValueError(f"Nom de prise incorrect au segment {i}.")
            else:
                parts = [*actors[person], text]
                if mode == "fidele":
                    parts.extend(["qwen-icl-v1", asr_stamp])
                name = key(parts) + ".wav"
            takes[mode] = cache / name
            if name in seen:
                continue
            seen.add(name)
            if profile in ("fidele", "rapide") and (
                assembling or actors[person] not in studio_actors
            ):
                store.monitor(name, i, text, strict, person, rapid=profile == "rapide")
            if not store.resolve(name):
                batches[person in refs].append((i, name, text, str(ref or ""), mode))
        plans.append((ref, text, takes))
    checkpoint = folder / "reprise-voix.json"
    previous = set()
    if checkpoint.is_file():
        try:
            old = read(checkpoint)
            if old["traduction"] == version:
                previous = set(old["segments"])
        except (ValueError, KeyError, TypeError):
            pass
    for custom, pending in batches.items():
        batches[custom] = []
        for job in pending:
            i, name, _, ref, mode = job
            if store.splice(name, create=assembling or i in previous):
                continue
            if not assembling and mode == "fidele" and ref not in transcripts:
                transcripts[ref] = inspector.reference(Path(ref))
            batches[custom].append(job)
    count = sum(map(len, batches.values()))
    progress = {
        "traduction": version,
        "segments": [],
        "prises": len(seen),
        "qualites": profiles,
        "fidele_strict": strict,
        **(montage or {}),
    }
    if assembling:
        retries = 0
    else:
        if montage is not None:
            index = folder / "index-voix.json"
            if "studio" not in modes:
                save_index(
                    folder, progress, [next(iter(p[2].values())).name if p else None for p in plans]
                )
            else:
                index.unlink(missing_ok=True)
        retries = generate_batches(folder, store, batches, progress, transcripts, python, fd)
    verified = {name: store.verified(name) for name in seen}
    missing = {name for name, check in verified.items() if not check}
    if missing:
        failed = [
            i
            for i, plan in enumerate(plans, first_segment)
            if plan and any(p.name in missing for p in plan[2].values())
        ]
        kept = len(seen) - len(missing)
        save(checkpoint, {**progress, "segments": failed, "conservees": kept})
        detail = ", ".join(f"{n} « {plans[n - first_segment][1][:45]} »" for n in failed[:5])
        reason = ""
        if missing & store.recoverable:
            reason = (
                "Aucun raccord vérifiable pour le mot isolé. "
                if not store.check_unavailable
                else "Contrôle du mot isolé indisponible. Vérifier le modèle Small dans le journal. "
            )
        if assembling:
            reason += "Cette opération assemble les prises disponibles sans en synthétiser. "
        raise ValueError(
            f"{kept}/{len(seen)} prises conservées. Répliques à vérifier dans Traduction — {detail}. "
            f"{reason}Garder le cache. Écouter la source et corriger le texte oral si nécessaire. "
            "Aucun doublage incomplet exporté."
        )
    if montage is None:
        checkpoint.unlink(missing_ok=True)
    else:
        save(checkpoint, {**progress, "conservees": len(seen)})
    clips, reports = [], []
    total = sum(1 for plan in plans if plan and len(plan[2]) > 1)
    done = 0
    for plan in plans:
        if plan is None:
            clips.append(None)
            reports.append(None)
            continue
        ref, text, takes = plan
        records = {mode: verified[path.name][1] for mode, path in takes.items()}
        takes = {mode: verified[path.name][0] for mode, path in takes.items()}
        report = {"prises": {p: path.name for p, path in takes.items()}}
        if assembling and pronunciation < 2 and text != speech_text(rows[len(clips)]):
            report["ancien_nombre"] = True
        best = next(iter(takes))
        if len(takes) > 1:
            result = inspector.compare(ref, text, takes, stamp)
            done += 1
            print(f"Comparaison {done} / {total} (mots et timbre)", flush=True)
            best = result["prise"]
            report["ecart"] = result["ecart"]
        for flag in ("repris", "timbre_seul", "ecart_texte", "raccord", "contexte"):
            if records[best].get(flag):
                report[flag] = records[best][flag]
        clips.append(takes[best].name)
        reports.append({**report, "prise": best})
    save(folder / "voix.json", clips)
    if montage is not None:
        count_review = sum(bool(r and r.get("ecart_texte")) for r in reports)
        if count_review:
            print(
                f"{count_review} écarts de retranscription à réécouter. Le montage continue.",
                flush=True,
            )
    if count:
        timing(
            folder,
            "synthese",
            start,
            segments=len(rows),
            nouveaux=count,
            seconde_passe=retries,
            cache=len(seen) - count,
        )
    else:
        print("Tous les clips sont disponibles localement.", flush=True)
    return reports


if __name__ == "__main__":
    os.umask(0o077)
    offline()
    if sys.argv[1:] not in (["--estelle"], ["--accord"]):
        sys.exit("Utiliser ./traduire ou ./bureau pour attribuer les voix.")
    try:
        sys.exit(worker(sys.argv[1] == "--accord"))
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        sys.exit(f"Erreur de synthèse — {error}")
