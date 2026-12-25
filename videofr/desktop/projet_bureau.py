"""Logique du projet, indépendante des widgets. Les autorisations restent en mémoire."""

import contextlib
import io
from pathlib import Path

from videofr.ai_center import ENGINE, require_clone
from videofr.atelier import BASE, digest, key, lock, probe, read, save, streams
from videofr.qualite import PROFILES
from videofr.texte import validate
from videofr.video import options

RESULTS = BASE / "resultats"
SESSION = RESULTS / "session.json"
LANGS = {"de": "Allemand", "en": "Anglais", "ru": "Russe", "ar": "Arabe", "he": "Hébreu"}


def person(row):
    return row.get("intervenant", "P1")


def suggest_excerpt(rows, index, limit):
    """Chercher une suite proche de répliques d'une seule voix, sans choisir d'identité."""
    name = person(rows[index])
    anchor = rows[index]["start"]
    best = None
    blocked_until = -1
    for i, first in enumerate(rows):
        start = first["start"]
        if person(first) != name or first.get("muet") or first.get("incertain"):
            blocked_until = max(blocked_until, first["end"])
            continue
        if start < blocked_until:
            continue
        end = start
        silence = 0
        for j in range(i, len(rows)):
            row = rows[j]
            gap = row["start"] - end
            if (
                person(row) != name
                or row.get("muet")
                or row.get("incertain")
                or gap > 1.5
                or gap < -0.05
                or row["end"] - start > 20
            ):
                break
            silence += max(0, gap)
            end = min(limit, row["end"])
            length = end - start
            if length < 3 or (j + 1 < len(rows) and rows[j + 1]["start"] < end):
                continue
            # Favoriser les phrases entières, 8 s, peu de silence et la réplique en cours.
            score = (
                abs(length - 8)
                + 2 * silence
                + min(5, abs(start - anchor) / 30)
                - (1 if i <= index <= j else 0)
            )
            candidate = (score, start, length)
            if best is None or candidate < best:
                best = candidate
    if best is None:
        raise ValueError(
            "Aucune suite nette de 3 à 20 s pour cette voix. Ajuster les repères à la main."
        )
    return best[1:]


def parse(args):
    with contextlib.redirect_stderr(io.StringIO()) as errors:
        try:
            return options(args)
        except SystemExit as exc:
            raise ValueError(errors.getvalue().strip().splitlines()[-1]) from exc


class Project:
    def __init__(self, path):
        self.source = Path(path).resolve(strict=True)
        meta = probe(self.source)
        self.tracks = streams(meta, "audio")
        if not streams(meta, "video") or not self.tracks:
            raise ValueError("Choisir une vidéo contenant au moins une piste audio.")
        self.length = float(meta["format"]["duration"])
        self.limit = self.length
        self.dest = self.settings = self.version = None
        self.rows, self.refs, self.reviewed = [], {}, {}
        self.profiles, self.previews = {}, {}
        self.isolated = None
        self.fidele_strict = False
        self.clips = {}
        self.last = {}
        self.previous_settings = {}
        self.priorities = {}
        self.incidents = {}
        self.previous_profiles = {}
        self.legacy_clips = 0

    def restore(self, dest):
        d = Path(dest).resolve()
        manifest = read(d / "projet.json")
        if digest(self.source) != manifest["media_sha256"]:
            raise ValueError("Ce projet appartient à une autre vidéo. Choisir la source d’origine.")
        self.dest = d
        self.settings = p = manifest["parametres"]
        self.limit = min(self.length, p["essai"] or self.length)
        self.reload()
        previous = self.incidents or self.previous_settings or self.last
        self.isolated = previous.get("isolee")
        self.fidele_strict = previous.get("fidele_strict", False) is True

    def reload(self):
        target = self.dest / "traduction.json"
        if target.is_file():
            with lock(self.dest):
                rows = read(target)
                validate(rows, self.limit, translated=False)
                self.version = digest(target)
                self.rows = rows
                self.load_progress()
        self.last = read(self.dest / "rendu.json") if (self.dest / "rendu.json").is_file() else {}
        self.priorities = self.read_priorities()
        # Les anciennes versions ne laissaient aucun état de reprise après un arrêt.
        self.legacy_clips = 0
        if not self.last and not self.incidents and self.has("chargement_qwen.json"):
            self.legacy_clips = sum(
                1
                for path in (self.dest / "clips").glob("*.wav")
                if not path.name.endswith(".tmp.wav")
            )
        self.clips = (
            {a["segment"] - 1: a for a in read(self.dest / "debits.json")}
            if (self.dest / "debits.json").is_file()
            else {}
        )

    def read_priorities(self):
        if not self.rendered() or not self.has("relecture-vf.json"):
            return {}
        try:
            data = read(self.dest / "relecture-vf.json")
            sha = read(self.dest / "mixage_export.json")["fichiers"]["double.mkv"]
            if sha != data["sha256"] or sha != digest(self.dest / "double.mkv"):
                return {}
            return {
                item["segment"] - 1: item["reconnu"]
                for item in data["repliques"]
                if item["prioritaire"]
                and 1 <= item["segment"] <= len(self.rows)
                and isinstance(item["reconnu"], str)
            }
        except (TypeError, KeyError, ValueError, OSError):
            return {}

    def review_command(self):
        self.check_version()
        if not self.rendered():
            raise ValueError("Exporter la VF à jour avant de contrôler la parole.")
        return [
            str(BASE / ".venv/bin/python"),
            "-u",
            str(BASE / "run.py"),
            "verifier_vf",
            str(self.dest),
            "--repliques",
        ]

    def load_progress(self):
        from videofr.synthese import voice_settings

        self.incidents = {}
        self.previous_settings = voice_settings(self.dest)
        self.previous_profiles = self.previous_settings.get("qualites", {})
        if not self.has("reprise-voix.json"):
            return
        try:
            data = read(self.dest / "reprise-voix.json")
            modes = data["qualites"]
            if not isinstance(modes, dict) or set(modes.values()) - PROFILES.keys():
                return
            # Même après une correction, confirmer tout passage d'une référence à Estelle.
            self.previous_profiles = modes
            if data["traduction"] != self.version:
                return
            if (
                not isinstance(data["segments"], list)
                or any(type(n) is not int or not 1 <= n <= len(self.rows) for n in data["segments"])
                or not 0 <= data["conservees"] <= data["prises"]
                or data.get("isolee") not in (True, False, None)
            ):
                return
            self.incidents = data
        except (ValueError, TypeError, KeyError):
            # Un index de progression endommagé ne doit pas bloquer l'accès au texte.
            return

    def check_version(self):
        if self.version and digest(self.dest / "traduction.json") != self.version:
            raise ValueError(
                "Modification externe détectée. Rouvrir le projet pour charger le nouveau texte."
            )

    def previous_region(self, name):
        """Rétablir uniquement les repères vidéo, jamais la référence ni l'accord."""
        try:
            start, length = (self.incidents or self.cached_batch() or self.previous_settings)[
                "reperes_video"
            ][name]
            if 3 <= length <= 20 and 0 <= start <= self.limit - length + 0.001:
                return start, length
        except (KeyError, TypeError, ValueError):
            pass
        return None

    def store(self, i, row):
        updated = self.rows.copy()
        updated[i] = row
        validate(updated, self.limit, translated=False)
        with lock(self.dest):
            self.check_version()
            save(self.dest / "traduction.json", updated)
            self.version = digest(self.dest / "traduction.json")
        if person(self.rows[i]) != person(row):
            self.forget()
        self.rows = updated
        self.priorities.clear()
        self.incidents = {}
        self.reviewed.clear()
        self.previews.clear()

    def ready(self):
        return bool(self.rows) and all(r["fr"].strip() for r in self.rows)

    def has(self, name):
        return bool(self.dest and (self.dest / name).is_file())

    def cached_batch(self):
        if self.has("index-voix.json"):
            from videofr.synthese import load_index

            try:
                return load_index(self.dest, self.version)
            except ValueError:
                pass
        return None

    def changed_batch(self, batch):
        """Expliquer les changements de clé de cache avant un nouveau lot."""
        changed = []
        for name, (spec, _) in self.refs.items():
            if self.profile(name) != batch["qualites"].get(name):
                changed.append(name)
                continue
            if spec.startswith("@"):
                region = list(map(float, spec[1:].split(",")))
                if region != batch.get("reperes_video", {}).get(
                    name
                ) or self.use_stems() != batch.get("isolee"):
                    changed.append(name)
            elif name in batch.get("reperes_video", {}):
                changed.append(name)
        return sorted(changed)

    def rendered(self):
        return (
            self.has("double.mkv")
            and self.last.get("traduction") == self.version
            and self.last.get("taille") == (self.dest / "double.mkv").stat().st_size
        )

    def remember(self, i=0):
        if not self.has("projet.json"):
            return
        SESSION.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        save(SESSION, {"fichier": str(self.source), "resultats": str(self.dest), "segment": i})

    def voice(self, name):
        return ENGINE if name in self.refs else "Estelle"

    def profile(self, name):
        return self.profiles[name] if name in self.refs else "estelle"

    def voice_label(self, name):
        return f"{ENGINE} · {PROFILES[self.profile(name)]}" if name in self.refs else "Estelle"

    def change_quality(self, name, profile):
        if profile not in PROFILES or name not in self.refs:
            raise ValueError("Choisir une référence autorisée avant de régler le clonage.")
        if self.profiles.get(name) != profile:
            self.profiles[name] = profile
            self.reviewed.pop(name, None)

    def set_strict(self, strict):
        if self.fidele_strict == strict:
            return
        self.fidele_strict = strict
        for name, mode in self.profiles.items():
            if mode == "fidele":
                self.reviewed.pop(name, None)
        self.previews = {k: v for k, v in self.previews.items() if k[-1] != "fidele"}

    def forget(self):
        self.refs.clear()
        self.profiles.clear()
        self.previews.clear()
        self.reviewed.clear()
        self.isolated = None

    def use_stems(self):
        # Le mix peut créer les pistes après l'aperçu. Conserver la source validée.
        if self.isolated is not None:
            return self.isolated
        return self.separated()

    def separated(self):
        return self.has("htdemucs/mix/vocals.wav") and self.has("htdemucs/mix/no_vocals.wav")

    def choose_track(self, isolated):
        # Le même passage est sélectionné, mais le timbre doit être réécouté.
        self.isolated = isolated
        for name, (spec, _) in self.refs.items():
            if spec.startswith("@"):
                self.reviewed.pop(name, None)

    def reset_voice(self, name):
        self.refs.pop(name, None)
        self.profiles.pop(name, None)
        self.previews = {k: v for k, v in self.previews.items() if k[0] != name}
        self.reviewed.pop(name, None)
        if not any(spec.startswith("@") for spec, _ in self.refs.values()):
            self.isolated = None

    def assign(self, name, spec, consent, profile="rapide"):
        if not consent:
            raise ValueError("Consentement explicite et licite requis pour cette voix.")
        if not any(person(r) == name and not r.get("muet") for r in self.rows):
            raise ValueError("Aucune réplique à doubler pour cette personne.")
        if profile not in PROFILES:
            raise ValueError("Qualité de clonage inconnue.")
        require_clone()
        if spec.startswith("@"):
            start, size = map(float, spec[1:].split(","))
            if not (3 <= size <= 20 and 0 <= start <= self.limit - size + 0.001):
                raise ValueError("Sélectionner de 3 à 20 secondes dans la période analysée.")
            self.isolated = self.use_stems()
            fingerprint = None
        else:
            f = Path(spec).resolve(strict=True)
            data = probe(f)["format"]
            if (
                f.suffix.lower() != ".wav"
                or data["format_name"] != "wav"
                or float(data["duration"]) < 3
            ):
                raise ValueError("Enregistrement WAV de 3 secondes au moins requis.")
            spec = str(f)
            fingerprint = digest(f)
        self.refs[name] = (spec, fingerprint)
        self.change_quality(name, profile)
        self.reviewed.pop(name, None)

    def voice_args(self, only=None):
        args = []
        for name, (spec, sha) in self.refs.items():
            if only is not None and name != only:
                continue
            if sha is not None and digest(Path(spec)) != sha:
                raise ValueError(f"Le WAV de {name} a changé. Vérifier à nouveau son autorisation.")
            args += ["--voix", f"{name}={spec}"]
            args += ["--profil-voix", f"{name}={self.profile(name)}"]
        if args:
            require_clone()
            args += ["--accord"]
            if self.fidele_strict and any(s.endswith("=fidele") for s in args):
                args += ["--fidele-strict"]
            if any("=@" in item for item in args):
                source = "isolee" if self.use_stems() else "originale"
                args += ["--source-reference", source]
        return args

    def preview(self, i, bg):
        self.check_version()
        if not self.ready() or self.rows[i].get("muet"):
            raise ValueError("Choisir une réplique traduite et audible.")
        return [
            str(BASE / ".venv/bin/python"),
            "-u",
            str(BASE / "run.py"),
            "apercu",
            str(self.dest),
            str(i),
            self.version,
            str(self.source),
            *self.voice_args(person(self.rows[i])),
            *(["--ambiance"] if bg else []),
        ]

    def command(self, p, action, bg=False, clean=False):
        args = [str(self.source)]
        for field in (
            "lang",
            "piste",
            "modele",
            "essai",
            "intervenants",
            "device",
            "bloc",
            "traduction",
        ):
            args += ["--" + field, str(p[field])]
        for part in p["plage"]:
            args += ["--plage", part]
        if p["sans_vad"]:
            args += ["--sans-vad"]
        a = parse(args)
        settings = {k: getattr(a, k) for k in p}
        if self.dest and self.settings == settings:
            self.check_version()
            folder = self.dest
        elif action != "analyse":
            raise ValueError("Les réglages ont changé. Relancer l’analyse à la première étape.")
        else:
            folder = RESULTS / ("projet-" + key([digest(self.source), settings])[:14])
        args += ["--sortie", str(folder)]
        if action == "assemblage":
            if not self.cached_batch():
                raise ValueError("Le lot de prises ne correspond plus au texte du projet.")
            args += ["--assembler"]
            if bg:
                args += ["--ambiance"]
        if action == "doublage":
            pending = sorted(set(self.refs) - self.reviewed.keys())
            if pending:
                raise ValueError(
                    "Valider un aperçu pour chaque référence à l’étape Écoute. Il reste "
                    + ", ".join(pending)
                    + "."
                )
            args += ["--doubler", *self.voice_args()]
            if bg:
                args += ["--ambiance"]
        if action == "purge":
            args += ["--purger"]
        if action == "isoler":
            args += ["--isoler"]
        if clean and action in ("doublage", "sous-titres"):
            args += ["--nettoyer"]
        return [str(BASE / "traduire"), *args]
