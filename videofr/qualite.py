"""Profils Qwen3-TTS et comparaison locale des prises. Aucun vecteur écrit sur disque."""

import difflib
import re
import unicodedata
from functools import cached_property

from videofr.atelier import LOCKS, THREADS, digest, ff, key, read, save
from videofr.nombres import pronounce
from videofr.poids import model_dir, resolve_model

PROFILES = {"rapide": "Rapide", "fidele": "Fidèle", "studio": "Studio"}
DESCRIPTIONS = {
    "rapide": "Une prise à partir du timbre. Pour essayer plusieurs extraits rapidement.",
    "fidele": "Le son et sa transcription guident le rythme. Privilégier une phrase complète avec une seule voix.",
    "studio": "Deux prises. Le choix privilégie les mots français, puis la proximité du timbre. Calcul plus long.",
}
VARIANTS = ("rapide", "fidele")


def profiles(args, refs):
    return {name: args.profil_voix.get(name, args.qualite_voix) for name in refs}


def check_model(name):
    """Les profils évolués n'utilisent que les poids locaux validés."""
    _, files = resolve_model(name)
    return key([files, digest(LOCKS / "socle.lock")])


def words(text):
    text = re.sub(
        r"\b(\d{1,2})\s*h\s*(\d{2})?\b", lambda m: m[1] + " heures " + (m[2] or ""), text.casefold()
    )
    text = unicodedata.normalize("NFKD", pronounce(text).replace("œ", "oe"))
    return re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c)))


def discrepancies(text, heard):
    """La similarité acoustique ne peut pas compenser un mot perdu."""
    expected, actual = words(text), words(heard)
    if not expected or not actual:
        return 2.0
    return 1 - difflib.SequenceMatcher(None, expected, actual, autojunk=False).ratio()


def check_content(expected, heard):
    """Rejeter les divergences massives. Un écart léger reste à écouter."""
    target, result = words(expected), words(heard)
    if not target or not result:
        return {"valide": False, "ecart": True}
    # La reconnaissance peut découper différemment des noms propres ou des nombres.
    chars = difflib.SequenceMatcher(None, "".join(target), "".join(result), autojunk=False).ratio()
    word_score = difflib.SequenceMatcher(None, target, result, autojunk=False).ratio()
    repeated = len(result) > max(len(target) * 1.6, len(target) + 2)
    valid = not repeated and (chars >= 0.64 or word_score >= 0.62)
    return {"valide": valid, "ecart": target != result}


def samples(path):
    import numpy as np

    pcm = ff("-i", path, "-ar", 16000, "-ac", 1, "-f", "f32le", "-", raw=True)
    return np.frombuffer(pcm, dtype="<f4").copy()


class Inspector:
    """Réutilise les deux modèles CPU à la demande sur tout le lot."""

    def __init__(self):
        self.vectors = {}

    @cached_property
    def asr(self):
        import onnxruntime as ort

        ort.disable_telemetry_events()
        from faster_whisper import WhisperModel

        return WhisperModel(
            str(model_dir("small")),
            device="cpu",
            cpu_threads=THREADS,
            compute_type="int8",
            local_files_only=True,
        )

    @cached_property
    def encode(self):
        from videofr.locuteurs import voice_encoder

        try:
            return voice_encoder()
        except ImportError as error:
            raise ValueError("Le profil Studio nécessite le module local locuteurs.") from error

    def transcribe(self, audio, lang=None):
        pieces, _ = self.asr.transcribe(
            audio,
            language=lang,
            task="transcribe",
            beam_size=3,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=False,
        )
        return " ".join(p.text.strip() for p in pieces).strip()

    def reference(self, path):
        print("Transcription locale de la référence…", flush=True)
        text = self.transcribe(samples(path))
        if not text:
            raise ValueError("Référence sans mots reconnus. Choisir un extrait parlé plus net.")
        return text

    def review(self, text, path, stamp):
        """Le verdict reste local et lié au WAV exact. Aucune transcription enregistrée."""
        token = key(["controle-oral-v1", stamp, digest(path), text])
        dest = path.with_suffix(".parole.json")
        if dest.is_file():
            try:
                cached = read(dest)
                if cached["cle"] == token and all(
                    isinstance(cached[k], bool) for k in ("valide", "ecart")
                ):
                    return cached
            except (KeyError, TypeError, ValueError):
                pass
        heard = self.transcribe(samples(path), "fr")
        result = {"cle": token, **check_content(text, heard)}
        save(dest, result)
        return result

    def compare(self, ref, text, takes, stamp):
        # Un verdict n’est réutilisable que pour les deux WAV identiques.
        cache = takes["rapide"].parent
        fingerprints = {p: digest(path) for p, path in takes.items()}
        token = key(["studio-v1", stamp, fingerprints, text, digest(ref)])
        path = cache / (token + ".json")
        if path.is_file():
            try:
                record = read(path)
                if (
                    record["cle"] == token
                    and record["prise"] in takes
                    and isinstance(record["ecart"], bool)
                ):
                    return record
            except (KeyError, TypeError, ValueError):
                pass
        if ref not in self.vectors:
            self.vectors[ref] = self.encode(samples(ref) * 32768)
        ranking = {}
        for profile, clip in takes.items():
            audio = samples(clip)
            score = discrepancies(text, self.transcribe(audio, "fr"))
            similarity = float(self.encode(audio * 32768) @ self.vectors[ref])
            ranking[profile] = (score, -similarity)
        best = min(ranking, key=ranking.get)
        result = {"cle": token, "prise": best, "ecart": ranking[best][0] > 0}
        save(path, result)
        return result
