"""Lecture seule des poids et du moteur natif Qwen3-TTS installés dans AI-Center."""

import os
import re
import subprocess as sp
import sys
import wave
from functools import lru_cache
from pathlib import Path

from videofr.atelier import BASE, LOCKS, digest, key, read
from videofr.horsligne import offline

ENGINE = "Qwen3-TTS"
RELEASE = read(LOCKS / "ai-center.lock.json")
RATE = 24000
FRAME = 1920  # Jeton audio de 80 ms.


def speech_dir():
    root = Path(os.environ.get("VIDEOFR_AI_CENTER") or BASE.parent / "AI-Center")
    return root.expanduser().resolve() / ".local/speech"


def files():
    base = speech_dir()
    return tuple(base / "qwen" / item["name"] for item in RELEASE["files"])


def utterances_path():
    return speech_dir().parents[1] / "orchestration/speech/utterances.py"


def runtime_env():
    env = dict(
        os.environ,
        GGML_BACKEND="CPU",
        CUDA_VISIBLE_DEVICES="",
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        OMP_NUM_THREADS="6",
        OPENBLAS_NUM_THREADS="1",
    )
    for name in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "PYTHONPATH", "PYTHONHOME"):
        env.pop(name, None)
    return env


def native():
    import qwentts_cpp

    if qwentts_cpp.__version__ != RELEASE["qwentts_cpp"]:
        raise ValueError(
            f"Version de qwentts_cpp non validée. Version attendue {RELEASE['qwentts_cpp']}."
        )
    return qwentts_cpp


@lru_cache(maxsize=3)
def check_runtime(python, modified):
    try:
        job = sp.run(
            [python, "-BEsu", BASE / "run.py", "ai_center", "--sonde"],
            check=False,
            capture_output=True,
            text=True,
            env=runtime_env(),
            timeout=12,
        )
    except (OSError, sp.TimeoutExpired) as exc:
        raise ValueError(f"Impossible de démarrer le moteur vocal d’AI-Center. {exc}") from exc
    if job.returncode:
        reason = job.stderr.strip().splitlines()
        raise ValueError(
            "Moteur Qwen3-TTS indisponible dans AI-Center. "
            + (reason[-1] if reason else f"Arrêt du processus ({job.returncode}).")
        )


def require_clone(*, refresh=False):
    """Sonde légère pour le bureau. Vérification SHA-256 dans le traitement."""
    python = speech_dir() / "venv/bin/python"
    if not python.is_file() or not os.access(python, os.X_OK):
        raise ValueError(
            f"AI-Center indisponible. Python vocal introuvable dans {python.parent}. "
            "Vérifier le chemin VIDEOFR_AI_CENTER."
        )
    for path, spec in zip(files(), RELEASE["files"], strict=True):
        if not path.is_file() or path.stat().st_size != spec["size"]:
            raise ValueError(f"Modèle Qwen3-TTS absent ou incomplet dans AI-Center — {path}")
    script = utterances_path()
    if not script.is_file() or digest(script) != RELEASE["utterances_sha256"]:
        raise ValueError(f"Le découpage de phrases d’AI-Center est absent ou modifié — {script}")
    if refresh:
        check_runtime.cache_clear()
    check_runtime(python, python.stat().st_mtime_ns)
    return python


def verify_files():
    for path, spec in zip(files(), RELEASE["files"], strict=True):
        if digest(path) != spec["sha256"]:
            raise ValueError(f"Poids Qwen3-TTS modifiés dans AI-Center — {path.name}")
    return key([RELEASE, "qwen3-tts-xvector-v1"])


def voice_reference(model, path):
    import numpy as np

    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            raise ValueError("La référence préparée doit être en PCM mono 24 kHz.")
        x = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype("float32") / 32768
    if not 2.95 * RATE <= len(x) <= RATE * 20 + 1:
        raise ValueError("Référence hors limites. Choisir entre 3 et 20 secondes.")
    x -= np.mean(x)
    peak = float(np.max(np.abs(x)))
    if peak < 0.003 or np.mean(x * x) < 1e-6:
        raise ValueError("Référence silencieuse ou trop faible. Choisir un passage parlé.")
    # Même demi-seconde de silence que le préparateur d’AI-Center.
    prompt = model.extract_voice_ref(np.pad(x, (0, RATE // 2)))
    vector = prompt.ref_spk_emb
    if not np.isfinite(vector).all() or not np.any(vector):
        raise ValueError("Le moteur n’a pas pu extraire le timbre de cette référence.")
    return prompt


def trim_edges(audio):
    """Conserver toute la parole et les pauses intérieures, protéger les sons faibles."""
    import numpy as np

    active = np.flatnonzero(np.abs(audio) > 0.0025)
    if not len(active):
        raise ValueError("Aucune parole détectée dans la synthèse.")
    start = max(0, active[0] - round(0.08 * RATE))
    stop = min(len(audio), active[-1] + round(0.16 * RATE) + 1)
    return audio[start:stop]


class IncompleteSpeech(ValueError):
    """Échec d'une prise récupérable, distinct d'une référence ou d'une installation invalide."""


class RunawaySpeech(IncompleteSpeech):
    """Fin non obtenue ou durée incompatible. Ne pas allonger la même génération."""


def token_budget(text):
    # Un mot comme « Regardez ! » ne justifie pas deux essais de 7,2 puis 10,4 s.
    # Conserver une marge pour les noms, les nombres et les pauses intérieures.
    return max(48, min(360, 32 + 2 * len(text)))


def divide_phrase(phrase, *, force=False):
    """Privilégier une pause centrale, conserver chaque mot, y compris les mots composés."""
    words = phrase.split()
    if len(words) < 4 or (not force and len(phrase) <= 116):
        return [phrase]
    candidates = []
    for i in range(2, len(words) - 1):
        left = " ".join(words[:i])
        right = " ".join(words[i:])
        if min(len(left), len(right)) < min(26, len(phrase) // 4):
            continue
        if not (any(c.isalnum() for c in words[i - 1]) and any(c.isalnum() for c in words[i])):
            continue
        punctuation = bool(re.search(r'[,;:!?…][»”"]?$', left))
        if not (force or punctuation or len(phrase) > 160):
            continue
        penalty = (
            0
            if punctuation
            else 15
            if words[i].casefold() in {"et", "ou", "mais", "car", "donc", "puis", "pour"}
            else 35
        )
        candidates.append((abs(len(left) - len(right)) + penalty, left, right))
    if not candidates:
        return [phrase]
    _, left, right = min(candidates)
    return [left, right]


def checked_take(audio, rate, limit, text):
    import numpy as np

    if rate != RATE:
        raise IncompleteSpeech(f"fréquence inattendue ({rate} Hz)")
    if not len(audio) or not np.isfinite(audio).all():
        raise IncompleteSpeech("signal vide ou non fini")
    if len(audio) >= (limit - 1) * FRAME:
        raise RunawaySpeech(
            f"limite de {limit} jetons atteinte ({len(audio) / rate:.2f} s pour {len(text)} caractères)"
        )
    if np.mean(audio * audio) <= 1e-8 or np.max(np.abs(audio)) <= 0.0025:
        raise IncompleteSpeech("signal silencieux")
    take = trim_edges(audio)
    if len(take) > RATE * max(3.0, 1 + len(text) / 5.5):
        raise RunawaySpeech(
            f"parole anormalement longue ({len(take) / RATE:.2f} s pour {len(text)} caractères)"
        )
    if len(take) < RATE * max(0.16, len(text) / 42):
        raise IncompleteSpeech(
            f"parole trop brève ({len(take) / RATE:.2f} s pour {len(text)} caractères)"
        )
    return take


class Qwen:
    def __init__(self):
        self.model = native().QwenTTS(*files(), log_level="error")
        self.prompts = {}
        # Le module de découpage d’AI-Center est indépendant de son serveur.
        script = utterances_path()
        import importlib.util

        spec = importlib.util.spec_from_file_location("aic_utterances", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.split = module.speech_utterances

    def render(self, path, text, transcript=None, *, rescue=False, segment=1):
        import numpy as np

        self.recovered = rescue
        if path not in self.prompts:
            self.prompts[path] = voice_reference(self.model, path)
        prompt = self.prompts[path]
        conditioning = {"ref_spk_emb": prompt.ref_spk_emb}
        if transcript is not None:
            if not transcript.strip():
                raise ValueError("La référence acoustique nécessite une transcription.")
            conditioning.update(ref_codes=prompt.ref_codes, ref_text=transcript)
        chunks = []
        for sentence in self.split(text, limit=250):
            parts = divide_phrase(sentence, force=rescue and len(sentence) > 65)
            for phrase in parts:
                chunks.extend(self._speak(phrase, conditioning, segment, rescue, split=True))
        if not chunks:
            raise IncompleteSpeech("Aucun mot à prononcer.")
        return np.concatenate(chunks)

    def _speak(self, phrase, conditioning, segment, rescue, *, split):
        text = re.sub(r"\s+([!?:;])", r"\1", phrase).rstrip(",;:")
        if text and text[-1] not in '.!?…»”"':
            text += "."
        if not text or not any(c.isalnum() for c in text):
            raise IncompleteSpeech("Fragment sans mot prononçable.")
        settings = ((1760, 0.66), (1822, 0.84)) if rescue else ((1729, 0.75), (1746, 0.55))
        parts = divide_phrase(phrase, force=True) if split and len(phrase) >= 38 else [phrase]
        limit = token_budget(text)
        for attempt, (seed, temp) in enumerate(settings):
            try:
                audio, rate = self.model.synthesize(
                    text=text,
                    lang="french",
                    **conditioning,
                    seed=seed,
                    max_new_tokens=limit,
                    temperature=temp,
                )
                return [checked_take(audio, rate, limit, text)]
            except RunawaySpeech:
                # La stratégie de reprise dépend du contrat de la prise (Fidèle, Studio…).
                raise
            except (IncompleteSpeech, RuntimeError) as error:
                self.recovered = True
                reason = str(error)[:200]
                print(f"Segment {segment} · essai {attempt + 1} refusé · {reason}", flush=True)
                # Une deuxième longue synthèse rejetée peut coûter une minute de calcul.
                if len(parts) == 2 and len(phrase) >= 90 and isinstance(error, IncompleteSpeech):
                    break
        if len(parts) == 2:
            print(f"Segment {segment} · reprise en deux fragments avec la même voix", flush=True)
            return [
                chunk
                for part in parts
                for chunk in self._speak(part, conditioning, segment, rescue, split=False)
            ]
        raise IncompleteSpeech(reason)

    def close(self):
        self.prompts.clear()
        self.model.close()


if __name__ == "__main__":
    offline()
    try:
        if sys.argv[1:] == ["--sonde"]:
            native().QwenLibrary(log_level="error")
        else:
            require_clone(refresh=True)
            verify_files()
            print("AI-Center — Qwen3-TTS 0,6B disponible sur CPU, poids locaux vérifiés.")
    except (ValueError, OSError, RuntimeError, ImportError) as error:
        sys.exit(str(error))
