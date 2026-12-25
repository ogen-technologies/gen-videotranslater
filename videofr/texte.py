"""Alignement des blocs et mise en page de sous-titres UTF-8."""

import difflib
import math
import re
import textwrap

from videofr.atelier import LANG, read, write


def stamp(t):
    s, ms = divmod(round(t * 1000), 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def middle(w):
    return (w["start"] + w["end"]) / 2


def plain(text):
    return re.sub(r"[^\w]", "", text.casefold())


def join_words(words, incoming, seam, alerts):
    if not words or not incoming or words[-1]["lang"] != incoming[0]["lang"]:
        return words + incoming
    before = [w for w in words if middle(w) > seam - 6]
    after = [w for w in incoming if middle(w) < seam + 6]

    def normal(seq):
        return [plain(w["text"]) for w in seq]

    matches = difflib.SequenceMatcher(None, normal(before), normal(after), autojunk=False)
    options = []
    for a, b, n in matches.get_matching_blocks():
        for k in range(n):
            t, u = middle(before[a + k]), middle(after[b + k])
            if abs(t - u) < 1 and (n >= 2 or abs(t - u) < 0.35):
                options.append((abs((t + u) / 2 - seam) + abs(t - u), a + k, b + k))
    if options:
        _, i, j = min(options)
        return words[: len(words) - len(before) + i + 1] + incoming[j + 1 :]
    if before and after:
        alerts.append(f"Raccord à contrôler à {seam} s")
    return [w for w in words if middle(w) < seam] + [w for w in incoming if middle(w) >= seam]


def pause_break(speech, words, i, group, text):
    """Séparer deux groupes de mots sur une respiration confirmée par la piste."""
    if not speech or len(group) < 4 or len(text) < 22 or i + 3 >= len(words):
        return None
    last, nxt = words[i : i + 2]
    clause = text.endswith((",", "،", ":", ";", "—"))
    long = last["end"] - group[0]["start"] >= 6 or len(text) >= 90
    if not (clause or long) or min(last["proba"], nxt["proba"]) < 0.3:
        return None
    following = words[i + 1 : i + 4]
    if any(w["lang"] != last["lang"] for w in following) or any(
        re.search(r"[.!?؟…]$", w["text"]) for w in following[:-1]
    ):
        return None
    pause = speech.break_after(last, nxt)
    if pause and pause[1] - pause[0] >= (0.50 if clause else 0.58):
        return pause
    return None


def phrases(folder, *, speech=None):
    words, alerts, rows = [], [], []
    for path in sorted((folder / "blocs").glob("*.json")):
        part = read(path)
        new = [dict(w, lang=part["lang"]) for w in part["mots"]]
        words = join_words(words, new, part["debut"], alerts)
    if not words:
        raise ValueError("Aucune parole détectée. Vérifier la piste ou essayer --sans-vad.")
    group = []
    resume = 0
    for i, word in enumerate(words):
        group.append(word)
        text = "".join(w["text"] for w in group).strip()
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = nxt["start"] - word["end"] if nxt else 0
        terminal = re.search(r'[.!?؟…]["»”)]?$', text) and not re.search(
            r"(?:\b\d{1,2}|\b[A-Z]|\bDr|\bMr|\bMrs|\bz\.B)\.$", text
        )
        pause = pause_break(speech, words, i, group, text) if not terminal else None
        if (
            not nxt
            or word["lang"] != nxt["lang"]
            or terminal
            or gap >= 1.45
            or pause
            or len(text) > 320
            or (len(text) >= 145 and (gap > 0.35 or text[-1] in ",،:;"))
        ):
            start = max(group[0]["start"], resume)
            end = max(w["end"] for w in group)
            resume = 0
            if pause:
                # Ne déplacer les bords que vers l'intérieur du silence, avec une marge.
                end = min(end, round(pause[0] + 0.06, 3))
                resume = round(pause[1] - 0.06, 3)
            if end <= start:
                alerts.append(f"Horodatage nul vers {start} s")
                start, end = max(0, start - 0.04), start + 0.04
            if min(w["proba"] for w in group) < 0.25:
                alerts.append(
                    f"Reconnaissance incertaine au segment {len(rows) + 1} ({start:.2f} s)"
                )
            rows.append(
                {
                    "start": start,
                    "end": end,
                    "lang": word["lang"],
                    "src": text,
                    "fr": "",
                    "intervenant": "P1",
                }
            )
            group = []
    return {"rows": rows, "alertes": alerts, "mots": words}


def validate(rows, length, translated=True):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Aucun segment")
    prev = -1
    for i, r in enumerate(rows, 1):
        a, b = r["start"], r["end"]
        if not (
            math.isfinite(a)
            and math.isfinite(b)
            and prev <= a
            and 0 <= a < b <= length + 0.05
            and r["lang"] in LANG
            and r["src"].strip()
            and (r["fr"].strip() or not translated)
        ):
            raise ValueError(f"Verifier texte, langue et horodatage du segment {i}")
        if not re.fullmatch(r"[\w-]{1,48}", r.get("intervenant", "P1")):
            raise ValueError(f"Identifiant de locuteur incorrect au segment {i}")
        prev = a


def split_text(text):
    # Coupures près des signes de ponctuation, puis recherche d'une paire de lignes équilibrée.
    words = " ".join(text.split()).split(" ")
    while words:
        count = 0
        for n in range(1, min(len(words), 85) + 1):
            candidate = " ".join(words[:n])
            if (
                len(textwrap.wrap(candidate, 42, break_long_words=False, break_on_hyphens=False))
                > 2
            ):
                break
            count = n
        if count < len(words):

            def cost(i, words=words):
                penalty = 0 if words[i - 1][-1] in ".,?!:;،؟" else 5
                return abs(len(" ".join(words[:i])) - 66) / 4 + penalty

            count = min(range(max(1, count // 2), count + 1), key=cost)
        part, words = words[:count], words[count:]
        line = " ".join(part)
        if len(line) > 42 and len(part) > 1:
            pairs = [(" ".join(part[:i]), " ".join(part[i:])) for i in range(1, len(part))]
            left, right = min(pairs, key=lambda p: max(map(len, p)))
            line = left + "\n" + right
        yield line


def subtitles(rows, field, path, length=None):
    cues, alerts = [], []
    for i, r in enumerate(rows):
        if not r[field].strip() or r["start"] < 0 or r["end"] <= r["start"]:
            raise ValueError(f"Segment incorrect {i + 1}")
        parts = list(split_text(r[field]))
        sizes = [len(t) for t in parts]
        total = sum(sizes)
        begin = r["start"]
        limit = rows[i + 1]["start"] if i + 1 < len(rows) else (length or r["end"])
        end = min(
            max(r["end"], min(limit, r["end"] + 1.2, begin + max(1, total / 17))),
            length if length is not None else float("inf"),
        )
        if limit < r["end"] - 0.01:
            alerts.append(f"{field} {i + 1} chevauchement à {begin:.2f} s")
        cursor = begin
        for j, (piece, size) in enumerate(zip(parts, sizes)):
            stop = begin + (end - begin) * sum(sizes[: j + 1]) / total
            if round(stop * 1000) <= round(cursor * 1000):
                raise ValueError(f"Durée illisible au segment {i + 1}")
            speed = size / (stop - cursor)
            if speed > 17.01:
                alerts.append(f"{field} {i + 1} à {cursor:.2f} s, {speed:.1f} car/s")
            if max(map(len, piece.splitlines())) > 42:
                alerts.append(f"{field} {i + 1} mot de plus de 42 caractères")
            cues.append((cursor, stop, piece))
            cursor = stop
    cues.sort(key=lambda c: c[0])
    write(
        path,
        "".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(cues, 1)),
    )
    return alerts
