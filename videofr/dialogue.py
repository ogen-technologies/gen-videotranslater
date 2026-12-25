"""Recaler les prises courtes sur la parole source, sans synthèse ni changement de hauteur."""

from functools import cached_property
from importlib.metadata import PackageNotFoundError, version
from itertools import pairwise
from pathlib import Path

from videofr.atelier import digest, ff, key, read, save

RATE = 24000


def soften_room(data):
    """Atténuer le bruit des pauses sans fermer la voie sur les consonnes."""
    import numpy as np

    pcm = np.frombuffer(data, dtype="<i2")
    frame = RATE // 100
    blocks = pcm[: len(pcm) // frame * frame].reshape(-1, frame).astype("float32")
    if len(blocks) < 70:
        return data
    rms = np.sqrt(np.mean(blocks**2, axis=1))
    level = np.percentile(rms, 90)
    if level < 150:
        return data
    # Fenêtre anticipée de 60 ms et maintien pendant 90 ms pour les fins de mots.
    envelope = np.max(
        np.lib.stride_tricks.sliding_window_view(np.pad(rms, (9, 6), mode="edge"), 16), axis=1
    )
    transition = np.clip((envelope / level - 0.09) / 0.15, 0, 1)
    gain = 0.22 + 0.78 * transition**2 * (3 - 2 * transition)
    if gain.min() >= 0.999:
        return data
    gain = np.convolve(np.pad(gain, (3, 3), mode="edge"), np.hanning(7) / 3, mode="valid")
    curve = np.interp(np.arange(len(pcm)), (np.arange(len(gain)) + 0.5) * frame, gain)
    return np.rint(pcm * curve).astype("<i2").tobytes()


def boundaries(data, words):
    """Trouver un creux réel de 30 ms à une jonction de mots bien reconnue."""
    import numpy as np

    pcm = np.frombuffer(data, dtype="<i2")
    frame = RATE // 200
    square = pcm[: len(pcm) // frame * frame].astype("float32").reshape(-1, frame) ** 2
    if len(square) < 200:
        return []
    levels = np.sqrt(square.mean(axis=1))
    loud = float(np.percentile(levels, 90))
    if loud < 150:
        return []
    power = np.sqrt(np.convolve(levels**2, np.ones(6) / 6, mode="same"))
    points = []
    for left, right in pairwise(words):
        token = right.word.strip().casefold()
        if (
            min(left.probability, right.probability) < 0.55
            or not token
            or not token[0].isalpha()
            or left.word.endswith(("’", "'", "-"))
        ):
            continue
        punctuation = left.word.strip().endswith((",", ".", ";", "!", "?", ":", "…"))
        phrase = token in {
            "mais",
            "ou",
            "et",
            "donc",
            "car",
            "puis",
            "pour",
            "avec",
            "sans",
            "dans",
            "sinon",
            "selon",
            "quand",
            "comme",
            "que",
            "à",
            "qui",
            "par",
            "avant",
            "après",
        }
        start = round(right.start * 200)
        lo = max(110, start - 22)
        hi = min(len(levels) - 110, start + 18)
        if hi <= lo:
            continue
        loc = lo + int(np.argmin(power[lo:hi]))
        if power[loc] > 0.165 * loud or levels[loc - 3 : loc + 3].max() > 0.245 * loud:
            continue
        # Ailleurs qu’à la ponctuation, exiger un silence plus franc et des mots sûrs.
        if not (punctuation or phrase) and (
            min(left.probability, right.probability) < 0.80
            or levels[loc - 5 : loc + 5].max() > 0.11 * loud
        ):
            continue
        points.append((loc * frame, punctuation))
    return points


def quiet_points(data):
    """Milieu des silences internes francs de la prise VF, avec leur durée déjà audible."""
    import numpy as np

    frame = RATE // 100
    samples = np.frombuffer(data, dtype="<i2")
    blocks = samples[: len(samples) // frame * frame].reshape(-1, frame).astype("float32")
    if len(blocks) < 80:
        return []
    rms = np.sqrt(np.mean(blocks**2, axis=1))
    level = float(np.percentile(rms, 90))
    if level < 150:
        return []
    quiet = (rms < min(180.0, 0.04 * level)) & (np.max(np.abs(blocks), axis=1) < 0.18 * level)
    edges = np.flatnonzero(np.diff(quiet, prepend=False, append=False)).reshape(-1, 2)
    return [
        (int(a + b) * frame // 2, int(b - a) * frame)
        for a, b in edges
        if b - a >= 12 and a >= 30 and len(blocks) - b >= 30
    ]


def match_pauses(points, gaps, count, budget):
    """Associer les pauses dans l'ordre des mots en comparant la progression hors silence."""
    spoken = budget - sum(right - left for left, right in gaps)
    remaining = budget - count - round(0.05 * RATE)
    if not points or spoken <= 0 or remaining < RATE // 8:
        return []
    # Une pause ne doit pas être ajoutée deux fois si elle est déjà dans la prise.
    result = []
    tolerance = (
        min(0.95 * RATE, 0.23 * count) if budget > 1.65 * count else min(0.65 * RATE, 0.18 * count)
    )
    skipped = 0
    last = -RATE
    for left, right in gaps:
        expected = (left - skipped) / spoken * count
        skipped += right - left
        candidates = [
            (abs(pos - expected), pos, width)
            for pos, width in points
            if pos - last >= 0.52 * RATE and abs(pos - expected) <= tolerance
        ]
        if not candidates:
            continue
        _, last, width = min(candidates)
        if width and right - left - width < RATE // 8:
            continue
        # Silero a protégé 65 ms de chaque côté. Restaurer au plus ces deux marges.
        amount = min(right - left + round(0.13 * RATE) - width, remaining, round(1.7 * RATE))
        if amount >= RATE // 8:
            result.append((last, amount))
            remaining -= amount
    return result


def add_spaces(data, pauses):
    """Conserver les deux côtés de chaque coupe, adoucir les raccords sur 5 ms."""
    import numpy as np

    if not pauses:
        return data
    samples = np.frombuffer(data, dtype="<i2").copy()
    fade = np.linspace(0, 1, RATE // 200)
    result = []
    last = 0
    for pos, length in sorted(pauses):
        samples[pos - len(fade) : pos] = np.rint(samples[pos - len(fade) : pos] * fade[::-1])
        samples[pos : pos + len(fade)] = np.rint(samples[pos : pos + len(fade)] * fade)
        result.extend((samples[last:pos].tobytes(), bytes(length * 2)))
        last = pos
    return b"".join(result) + samples[last:].tobytes()


def spread(points, gaps, count, budget):
    """Priorité aux pauses de la VO, puis à la ponctuation. Ne pas couper un mot pour remplir le temps."""
    remaining = max(0, round(budget / 1.17) - count)
    result = []
    candidates = []
    # Sur les discours très lents, le placement proportionnel est moins précis.
    sparse = budget > 1.65 * count
    tolerance = (1.15 if sparse else 0.55) * RATE
    for pos, full_stop in points:
        center = pos / count * budget
        matching = [
            (end - start, i)
            for i, (start, end) in enumerate(gaps)
            if start - tolerance <= center <= end + tolerance
        ]
        width, slot = max(matching, default=(0, None))
        if not width and not full_stop:
            continue
        candidates.append((width + int(full_stop) * RATE // 2, pos, slot))
    used = set()
    for _, pos, slot in sorted(candidates, reverse=True):
        if remaining < RATE // 8:
            break
        if slot in used or any(abs(pos - other) < RATE * 0.70 for other, _ in result):
            continue
        if slot is not None:
            left, right = gaps[slot]
            cap = min(round(1.7 * RATE), right - left)
            used.add(slot)
        else:
            cap = round((0.95 if sparse else 0.62) * RATE)
        duration = min(remaining, cap)
        result.append((pos, duration))
        remaining -= duration
    return result


def slow_down(data, limit):
    """WSOLA préserve la hauteur. Refuser toute sortie trop longue, sans l'amputer."""
    count = len(data) // 2
    factor = max(0.81, (count + round(0.05 * RATE)) / limit)
    for _ in range(3):
        if factor >= 0.985:
            break
        rendered = ff(
            "-f",
            "s16le",
            "-ar",
            RATE,
            "-ac",
            1,
            "-i",
            "-",
            "-af",
            f"apad=pad_dur=0.045,atempo={factor:.8f}",
            "-f",
            "s16le",
            "-",
            raw=True,
            stdin=data,
        )
        size = len(rendered) // 2
        if count <= size <= limit and size >= count / factor - 0.06 * RATE:
            return rendered, factor
        factor *= max(1.008, size / limit * 1.003)
    return data, 1.0


class Alignment:
    def __init__(self, source=None):
        self.source = source
        self.inspector = None

    @cached_property
    def signature(self):
        """Invalider aussi le mix si le modèle facultatif devient disponible."""
        from videofr.qualite import check_model

        try:
            engine = version("faster-whisper")
        except PackageNotFoundError:
            return None, None
        try:
            return engine, check_model("small")
        except (KeyError, ValueError, OSError):
            return engine, None

    def speech(self, row):
        """Lire les repères préanalysés sans redécoder chaque réplique."""
        if self.source is None:
            return []
        start, end = row["start"], row["end"]
        return [
            (round((max(start, a) - start) * RATE), round((min(end, b) - start) * RATE))
            for a, b in self.source.within(start, end)
            if min(end, b) - max(start, a) >= 0.08
        ]

    def marks(self, path, data):
        """Le cache ne contient que des indices d'échantillons, jamais de texte reconnu."""
        from videofr.qualite import Inspector, samples

        if not self.signature[1]:
            return []
        marker = path.with_suffix(".pauses.json")
        stamp = key([self.signature, digest(Path(__file__)), digest(path)])
        if marker.is_file():
            try:
                obj = read(marker)
                if obj["cle"] == stamp and all(
                    type(i) is int
                    and RATE // 2 < i < len(data) // 2 - RATE // 2
                    and type(p) is bool
                    for i, p in obj["points"]
                ):
                    return obj["points"]
            except (ValueError, TypeError, KeyError, OSError):
                pass
        if self.inspector is None:
            self.inspector = Inspector()
        segments, _ = self.inspector.asr.transcribe(
            samples(path),
            language="fr",
            task="transcribe",
            beam_size=3,
            temperature=0,
            condition_on_previous_text=False,
            word_timestamps=True,
            vad_filter=False,
        )
        words = [w for s in segments for w in s.words or []]
        points = boundaries(data, words)
        save(marker, {"cle": stamp, "points": points})
        return points

    def place(self, path, data, row, begin, stop, details):
        """Utiliser uniquement la fenêtre originale encore libre sur cette piste."""
        count = len(data) // 2
        origin = round(row["start"] * RATE)
        end = min(stop, round(row["end"] * RATE))
        budget = end - begin
        if (
            count < RATE
            or budget - count < max(RATE * 0.35, count * 0.065)
            or len(row.get("oral") or row["fr"]) < 8
        ):
            return begin, data, 1.0
        pauses = []
        lead = 0
        periods = self.speech(row)
        if periods:
            lead = max(
                0,
                min(
                    round(0.55 * RATE),
                    origin + periods[0][0] - begin - round(0.075 * RATE),
                    budget - count - round(0.20 * RATE),
                ),
            )
            # Éviter de ralentir une voix pour remplir le silence qui suit la phrase.
            tail = origin + periods[-1][1] + round(0.08 * RATE) - begin
            budget = min(budget, max(count + lead, tail))
        gaps = [
            (a[1] + origin - begin - lead, b[0] + origin - begin - lead)
            for a, b in pairwise(periods)
            if b[0] - a[1] >= 0.25 * RATE
        ]
        available = budget - lead
        if gaps and self.source is not None and available - count >= RATE // 4:
            details["pauses_source"] = len(gaps)
            natural = quiet_points(data)
            pauses = match_pauses(natural, gaps, count, available)
            if pauses:
                details["jonction"] = "silence"
            # Le repérage lexical coûteux se limite aux pauses non résolues.
            filled = count + sum(size for _, size in pauses)
            if (
                len(pauses) < len(gaps)
                and count >= 1.4 * RATE
                and available > filled * 1.20 + 0.38 * RATE
            ):
                points = natural + [
                    (pos, 0)
                    for pos, _ in self.marks(path, data)
                    if all(abs(pos - p) > width / 2 + 0.10 * RATE for p, width in natural)
                ]
                combined = match_pauses(points, gaps, count, available)
                if sum(size for _, size in combined) > filled - count:
                    pauses = combined
                    details["jonction"] = "mots"
        elif self.source is None and available > count * 1.23 + 0.40 * RATE:
            pauses = spread(self.marks(path, data), gaps, count, available)
        expanded = add_spaces(data, pauses)
        output, speed = slow_down(expanded, available)
        if lead:
            details["attente_initiale_s"] = round(lead / RATE, 3)
        if pauses:
            details["pauses_ajoutees"] = len(pauses)
            details["pauses_ajoutees_s"] = round(sum(size for _, size in pauses) / RATE / speed, 3)
        remaining = (available - len(output) // 2) / RATE
        if remaining > 1.0:
            details["fin_en_avance_s"] = round(remaining, 3)
        return begin + lead, output, speed
