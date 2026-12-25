"""Repères de parole de la piste choisie. Seules les limites en millisecondes sont conservées."""

import subprocess as sp
import wave
from bisect import bisect_left, bisect_right
from importlib.metadata import PackageNotFoundError, version
from itertools import pairwise
from pathlib import Path

from videofr.atelier import digest, key, read, save

RATE = 16000
BLOCK = 64 * RATE
CONTEXT = 1024 * (RATE // 1000)


class Speech:
    """Intervalles disjoints sur l'horloge du projet, indépendants du découpage des répliques."""

    def __init__(self, intervals):
        self.starts = []
        self.ends = []
        for begin, end in intervals:
            if (
                type(begin) is not int
                or type(end) is not int
                or not 0 <= begin < end
                or (self.ends and begin < self.ends[-1])
            ):
                raise ValueError("Repères de parole invalides")
            self.starts.append(begin)
            self.ends.append(end)

    def within(self, start, end):
        """Conserver les bornes réelles, même si la réplique commence au milieu d'un mot."""
        lo = bisect_right(self.ends, round(start * 1000))
        hi = bisect_left(self.starts, round(end * 1000))
        return [(self.starts[i] / 1000, self.ends[i] / 1000) for i in range(lo, hi)]

    def break_after(self, left, right):
        """Un mot horodaté par Whisper peut inclure une partie du silence adjacent."""
        a, b = left["end"], right["start"]
        if b < a - 0.02 or b - a > 2:
            return None
        spans = self.within(left["start"] - 0.15, right["end"] + 0.15)
        choices = [
            (u, v)
            for (_, u), (v, _) in pairwise(spans)
            if left["start"] + 0.04 < u <= a + 0.45 and b - 0.40 <= v < right["end"] - 0.04
        ]
        return max(choices, key=lambda gap: gap[1] - gap[0], default=None)


def detect(read_samples, detector):
    """Lire par blocs avec du contexte des deux côtés, sans doubler une pause à la jonction."""
    import numpy as np

    spans = []
    offset = 0
    previous = b""
    current = read_samples(BLOCK)
    while current:
        following = read_samples(BLOCK)
        size = len(current) // 2
        pad = len(previous) // 2
        raw = previous + current + following[: 2 * CONTEXT]
        pcm = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768
        for part in detector(pcm):
            start = max(0, int(part["start"]) - pad)
            stop = min(size, int(part["end"]) - pad)
            if stop <= start:
                continue
            begin = round((offset + start) * 1000 / RATE)
            end = round((offset + stop) * 1000 / RATE)
            if begin >= end:
                continue
            if spans and begin - spans[-1][1] <= 100:
                spans[-1][1] = max(spans[-1][1], end)
            else:
                spans.append([begin, end])
        offset += size
        previous = current[-2 * CONTEXT :]
        current = following
    return spans


def scan(detector, *, wav, media, track, limit):
    if wav is not None:
        with wave.open(str(wav)) as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (
                RATE,
                1,
                2,
            ):
                raise ValueError("La piste d’analyse doit être en PCM mono 16 kHz.")
            return detect(source.readframes, detector)
    # Projet antérieur ou voix séparées. Même origine temporelle que l'extraction ASR.
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-i",
        media,
        "-map",
        f"0:a:{track}",
        *(["-t", str(limit)] if limit else []),
        "-af",
        "aresample=async=1:first_pts=0",
        "-ac",
        "1",
        "-ar",
        str(RATE),
        "-f",
        "s16le",
        "-",
    ]
    with sp.Popen(args, stdout=sp.PIPE) as proc:
        try:
            spans = detect(lambda count: proc.stdout.read(2 * count), detector)
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise ValueError("Lecture de la piste impossible")
    return spans


def analyse(folder, manifest, *, wav=None, video=None, vocals=None, vocals_sha=None):
    """Une analyse par piste. Une indisponibilité laisse les repères de transcription utilisables."""
    settings = manifest["parametres"]
    if settings.get("sans_vad"):
        return None
    try:
        engine = version("faster-whisper")
    except PackageNotFoundError:
        return None
    isolated = vocals is not None
    cache = folder / ("rythme-voix.json" if isolated else "rythme.json")
    track, limit = settings["piste"], settings["essai"]
    stamp = key(
        [digest(Path(__file__)), engine, manifest["media_sha256"], track, limit, vocals_sha]
    )
    if cache.is_file():
        try:
            record = read(cache)
            if record["cle"] == stamp and record["empreinte"] == key(record["parole_ms"]):
                return Speech(record["parole_ms"])
        except (OSError, KeyError, TypeError, ValueError):
            pass
    try:
        import onnxruntime

        onnxruntime.disable_telemetry_events()
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        options = VadOptions(
            threshold=0.34, min_silence_duration_ms=300, min_speech_duration_ms=95, speech_pad_ms=65
        )
        print("Repérage des pauses et des reprises de parole…", flush=True)
        intervals = scan(
            lambda pcm: get_speech_timestamps(pcm, options),
            wav=wav,
            media=vocals if isolated else video,
            track=0 if isolated else track,
            limit=limit,
        )
        speech = Speech(intervals)
    except (ImportError, OSError, RuntimeError, ValueError, wave.Error) as exc:
        print(f"Repères de transcription conservés. Analyse des pauses indisponible — {exc}")
        return None
    save(cache, {"cle": stamp, "empreinte": key(intervals), "parole_ms": intervals})
    print(f"{len(intervals)} plages de parole repérées.", flush=True)
    return speech
