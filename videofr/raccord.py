"""Montage d'un mot isolé à partir d'une prise française déjà contrôlée."""

import wave

from videofr.ai_center import RATE
from videofr.qualite import samples


def word(text):
    """Un seul mot simple. Conserver les accents, exclure nombres et mots composés."""
    token = text.strip().rstrip(".,!?…").strip().casefold()
    if token.isalpha() and 2 <= len(token) <= 16:
        # Seulement pour une syllabe isolée. Aucun changement de texte ou de sous-titre.
        return "on" if token == "ont" else token
    return None


def starts_with(sentence, target):
    parts = sentence.split()
    return len(parts) >= 2 and target is not None and word(parts[0]) == target


def boundary(audio, end, *, linked=False):
    """Rechercher une baisse d'énergie proche de la frontière donnée par Whisper."""
    import numpy as np

    frame = RATE // 100
    level = np.sqrt(np.mean(audio[: len(audio) // frame * frame].reshape(-1, frame) ** 2, axis=1))
    expected = round(end * 100)
    if not 14 <= expected <= 150 or len(level) < expected + 10:
        return None
    peak = float(level[:expected].max())
    if peak < 0.003:
        return None
    active = np.flatnonzero(level[:expected] >= 0.1 * peak)
    first = int(active[0])
    # Une frontière de mot dans une voyelle continue ne permet pas de coupe fiable.
    for stop in range(max(first + 12, expected - 6), expected + 6):
        valley = level[stop : stop + 5]
        if np.max(valley) < 0.28 * peak:
            # Éviter la remontée qui annonce la consonne suivante.
            guard = 4 if valley[-1] > 1.4 * valley[-2] else 5
            return max(0, first - 6) * frame, (stop + guard) * frame
    if linked:
        # Débit rapide, mots liés. Une consonne peut ne laisser qu'un creux
        # bref entre deux noyaux sonores. Couper en son centre, avant la remontée.
        # Interdire la coupe sur un simple affaiblissement en fin de signal.
        dips = []
        for left in range(max(first + 12, expected - 8), expected + 3):
            valley = level[left : left + 5]
            depth = float(max(valley)) / peak
            if (
                depth < 0.40
                and max(level[left - 10 : left]) >= 0.6 * peak
                and max(level[left + 5 : left + 15]) >= 0.6 * peak
            ):
                dips.append((depth, left))
        if dips:
            _, left = min(dips)
            return max(0, first - 6) * frame, (2 * left + 5) * frame // 2
    return None


def extract_word(inspector, source, target, *, allow_lead=False):
    """Vérifier le début de la phrase, puis le mot seul, sans souffler le texte à l'ASR."""
    import numpy as np

    segments, _ = inspector.asr.transcribe(
        samples(source),
        language="fr",
        task="transcribe",
        beam_size=5,
        temperature=0.0,
        condition_on_previous_text=False,
        word_timestamps=True,
        vad_filter=False,
    )
    words = (w for segment in segments for w in segment.words)
    first, following = next(words, None), next(words, None)
    if not first or word(first.word) != target or first.start > (6 if allow_lead else 0.3):
        return None
    # La probabilité du tout premier jeton dépend de la casse et du début
    # d'énoncé. Une transition bien reconnue peut corroborer son alignement.
    # La coupe elle-même devra toujours être reconnue seule, sans amorce.
    if first.probability < 0.65 and not (
        first.probability >= 0.50
        and following
        and following.probability >= 0.90
        and abs(following.start - first.end) < 0.08
    ):
        return None
    offset = max(0, round(first.start * 100) - 20) * (RATE // 100)
    with wave.open(str(source), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            return None
        if offset >= wav.getnframes():
            return None
        wav.setpos(offset)
        audio = np.frombuffer(wav.readframes(RATE * 2), dtype="<i2").astype("float32") / 32768
    linked = (
        len(target) <= 5
        and following is not None
        and following.probability >= 0.90
        and abs(following.start - first.end) < 0.08
    )
    limits = boundary(audio, first.end - offset / RATE, linked=linked)
    if not limits:
        return None
    start, stop = limits
    part = audio[start:stop].copy()
    part[:360] *= np.linspace(0, 1, 360)
    part[-600:] *= np.linspace(1, 0, 600)
    return np.pad(part, (1920, 3840)), {
        "debut": (start + offset) / RATE,
        "fin": (stop + offset) / RATE,
        "mot": first.word.strip(),
    }


def confirm(inspector, path, target):
    heard = inspector.transcribe(samples(path), "fr")
    return bool(target and word(heard) == target)


def carrier_text(text):
    """Le texte d'appui ne doit jamais être publié comme une prise."""
    target = word(text)
    if target is None:
        raise ValueError("Le secours en contexte exige un mot isolé.")
    return target.capitalize() + "… puis nous continuons."


def extract_prefix(inspector, path, target):
    """Isoler le premier mot avant le silence qui précède le texte d'appui."""
    import numpy as np

    segments, _ = inspector.asr.transcribe(
        samples(path),
        language="fr",
        task="transcribe",
        beam_size=5,
        temperature=0.0,
        condition_on_previous_text=False,
        word_timestamps=True,
        vad_filter=False,
    )
    tokens = [w for s in segments for w in s.words]
    if len(tokens) < 3 or word(tokens[0].word) != target:
        return None
    first, following = tokens[:2]
    if (
        word(following.word) != "puis"
        or word(tokens[2].word) != "nous"
        or first.probability < 0.35
        or following.probability < 0.65
        or not 0.1 <= first.end <= 1.65
        or following.start - first.end < 0.18
    ):
        return None
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            return None
        audio = np.frombuffer(wav.readframes(RATE * 3), dtype="<i2").astype("float32") / 32768
    frame = RATE // 100
    rms = np.sqrt(np.mean(audio[: len(audio) // frame * frame].reshape(-1, frame) ** 2, axis=1))
    end = round(first.end * 100)
    limit = min(len(rms), round(following.start * 100) - 3)
    if limit <= end or rms[:end].max() < 0.003:
        return None
    # Couper au milieu d'au moins 120 ms de silence confirmé. Jamais sur un temps ASR seul.
    threshold = min(0.025, float(rms[:end].max()) * 0.1)
    for gap in range(max(12, end - 4), limit - 11):
        if float(rms[gap : gap + 12].max()) <= threshold:
            cut = audio[: (gap + 6) * frame].copy()
            cut[-frame:] *= np.linspace(1, 0, frame)
            return np.pad(cut, (0, 3840))
    return None
