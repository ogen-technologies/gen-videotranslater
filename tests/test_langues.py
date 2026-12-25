"""Tests facultatifs avec de vraies inférences sur de la parole synthétique locale."""

import os
import subprocess as sp
import tempfile
from pathlib import Path

from videofr.atelier import BASE, ff, probe, read, streams

binary = BASE / ".outils/espeak-ng/usr/bin/espeak-ng"
ESPEAK = os.environ.get("ESPEAK", str(binary) if binary.exists() else "espeak-ng")

TEXT = {
    "de": "Guten Morgen. Der Zug nach Berlin fährt heute nicht um acht Uhr. Er fährt um neun Uhr.",
    "en": "Good morning. The train to Berlin does not leave at eight today. It leaves at nine.",
    "ru": "Доброе утро! Поезд в Берлин отправляется сегодня не в восемь часов, а в девять.",
    "ar": "صباح الخير. القطار إلى برلين لا يغادر في الساعة الثامنة اليوم. يغادر في الساعة التاسعة.",
    "he": "שלום. מה שלומך היום? תודה רבה. אני רוצה ללכת הביתה עכשיו.",
}


def sample(d, lang):
    v = d / f"Essai été — שפה {lang}.mkv"
    wav = d / (lang + ".wav")
    sp.run([ESPEAK, "-v", lang, "-s", "135", "-w", wav, TEXT[lang]], check=True)
    ff(
        "-f",
        "lavfi",
        "-i",
        "color=c=0x203040:s=320x180:r=15:d=16",
        "-i",
        wav,
        "-af",
        "adelay=600:all=1,apad=whole_dur=16",
        "-c:a",
        "pcm_s16le",
        "-c:v",
        "libx264",
        v,
    )
    return v


def test(d):
    for lang in TEXT:
        v = sample(d, lang)
        out = d / lang
        sp.run(
            [
                BASE / "traduire",
                v,
                "--sortie",
                out,
                "--device",
                "cpu",
                "--lang",
                lang,
                "--modele",
                "turbo" if lang in ("he", "ar", "ru") else "small",
            ],
            check=True,
        )
        rows = read(out / "traduction.json")
        assert rows and all(r["fr"].strip() and r["lang"] == lang for r in rows)
        assert len(streams(probe(out / "sous-titre.mkv"), "subtitle")) == 1
        print(
            lang,
            " ".join(r["src"] for r in rows),
            "=>",
            " ".join(r["fr"] for r in rows),
            flush=True,
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(tmp))
