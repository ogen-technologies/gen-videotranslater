"""Vérification réelle sur 18 minutes, 110 répliques et un dernier mot près de la fin."""

import subprocess as sp
import tempfile
from pathlib import Path

from videofr.atelier import BASE, digest, ff, probe, read, save, streams
from videofr.horsligne import offline
from videofr.video import job, options


def test(root):
    source = root / "Durée 18 minutes.mkv"
    dest = root / "Reprise été"
    ff(
        "-f",
        "lavfi",
        "-i",
        "color=s=128x80:r=1:d=1080",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=210:sample_rate=16000:duration=1080",
        "-c:a",
        "flac",
        source,
    )
    args = [str(source), "--sortie", str(dest), "--device", "cpu"]
    _, _, seconds, manifest = job(options(args))
    assert seconds == 1080
    dest.mkdir()
    texts = [
        ("Guten Morgen.", "Bonjour."),
        ("Der Zug fährt ab.", "Le train part."),
        ("Auf Wiedersehen.", "Au revoir."),
    ]
    rows = []
    for i in range(110):
        start = round(1076 * i / 109, 3)
        src, fr = texts[i % 2 if i < 109 else 2]
        rows.append(
            {
                "start": start,
                "end": start + 3,
                "lang": "de",
                "src": src,
                "fr": fr,
                "intervenant": "P1",
            }
        )
    save(dest / "projet.json", manifest)
    save(dest / "source.json", {"rows": rows, "alertes": []})
    save(dest / "traduction.json", rows)
    # La traduction est déjà prête. Le test couvre la synthèse, le montage et la reprise.
    sp.run([BASE / "traduire", *args, "--doubler"], check=True)
    output = dest / "double.mkv"
    meta = probe(output, "-count_packets")
    assert abs(float(meta["format"]["duration"]) - 1080) < 0.1
    assert (
        len(streams(meta, "audio")) == 2 and streams(meta, "audio")[0]["tags"]["language"] == "fra"
    )
    clips = read(dest / "voix.json")
    audit = read(dest / "debits.json")
    assert len(clips) == len(audit) == 110 and len(set(clips)) == 3
    assert audit[-1]["segment"] == 110 and 1076 < audit[-1]["fin"] <= 1080
    tail = ff(
        "-ss",
        1076,
        "-i",
        output,
        "-map",
        "0:a:0",
        "-t",
        4,
        "-ar",
        16000,
        "-ac",
        1,
        "-f",
        "s16le",
        "-",
        raw=True,
    )
    assert max(map(abs, memoryview(tail).cast("h"))) > 500
    before = (digest(output), output.stat().st_mtime_ns)
    sp.run([BASE / "traduire", *args, "--assembler"], check=True)
    assert before == (digest(output), output.stat().st_mtime_ns)
    assert not (dest / "reprise-voix.json").exists()
    print("18 minutes, 110 répliques, dernière phrase audible et reprise identique.")


if __name__ == "__main__":
    offline()
    with tempfile.TemporaryDirectory() as work:
        test(Path(work))
