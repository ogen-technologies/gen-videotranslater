"""Contrôle du fichier livré, sans lire les clips intermédiaires ni accéder au réseau."""

import argparse
import re
from pathlib import Path

from videofr.atelier import digest, ff, lock, probe, read, save, streams, write
from videofr.export import playback_origin
from videofr.horsligne import offline
from videofr.poids import model_dir


def sensitive_words(text):
    """Un nombre ou une négation peut inverser le sens malgré une forte similarité."""
    from videofr.qualite import words

    keywords = (
        "pas jamais rien personne aucune aucun ni sans dessus dessous avant après "
        "zéro deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze "
        "quinze seize vingt trente quarante cinquante soixante cent cents mille "
        "million millions milliard milliards"
    )
    keep = set(words(keywords))
    return [word for word in words(text) if word in keep]


def check_lines(folder, model, rows, audit, delay, sha):
    """Redécoder la piste VF après mixage. Un écart reste une indication à écouter."""
    import numpy as np

    from videofr.synthese import speech_text

    path = folder / "double.mkv"
    records = []
    for i, item in enumerate(audit, 1):
        n = item["segment"]
        row = rows[n - 1]
        raw = ff(
            "-ss",
            max(0, item["debut"] + delay),
            "-i",
            path,
            "-map",
            "0:a:0",
            "-t",
            item["fin"] - item["debut"],
            "-ar",
            16000,
            "-ac",
            1,
            "-f",
            "f32le",
            "-",
            raw=True,
        )
        audio = np.frombuffer(raw, dtype="<f4")
        if not len(audio):
            raise ValueError(f"Piste VF vide au segment {n}.")
        segments, _ = model.transcribe(
            audio,
            language="fr",
            task="transcribe",
            beam_size=3,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=False,
        )
        heard = " ".join(s.text.strip() for s in segments).strip()
        text = speech_text(row)
        records.append(
            {
                "segment": n,
                "debut": item["debut"],
                "attendu": text,
                "reconnu": heard,
            }
        )
        if i % 10 == 0 or i == len(audit):
            print(f"Contrôle du MKV {i} / {len(audit)}", flush=True)
    if digest(path) != sha:
        raise ValueError("Le montage a changé pendant le contrôle.")
    write_review(folder, records, sha)


def write_review(folder, records, sha):
    from videofr.qualite import check_content, discrepancies
    from videofr.texte import stamp

    for row in records:
        text, heard = row["attendu"], row["reconnu"]
        quality = check_content(text, heard)
        row.update(
            ecart=quality["ecart"],
            prioritaire=not quality["valide"] or sensitive_words(text) != sensitive_words(heard),
            distance=round(discrepancies(text, heard), 3),
        )
    lines = [
        "Vérification de la piste française du MKV après mixage",
        f"SHA-256 {sha}",
        f"{len(records)} répliques contrôlées. Une erreur de reconnaissance reste possible.",
        "Priorité aux divergences importantes, aux nombres, aux négations et aux oppositions repérées.",
        "Comparer à l’écoute avant de modifier un texte. Les autres voix peuvent se superposer.",
        "",
    ]
    for item in sorted(records, key=lambda r: (not r["prioritaire"], -r["distance"], r["segment"])):
        if item["ecart"]:
            level = "Contrôle prioritaire" if item["prioritaire"] else "À réécouter"
            lines.extend(
                [
                    f"{level} · {item['segment']} · {stamp(item['debut'])}",
                    "Texte prévu     " + item["attendu"],
                    "Reconnaissance  " + (item["reconnu"] or "[aucun mot]"),
                    "",
                ]
            )
    write(folder / "relecture-vf.txt", "\n".join(lines))
    save(folder / "relecture-vf.json", {"sha256": sha, "repliques": records})
    print("Répliques à écouter en priorité", [r["segment"] for r in records if r["prioritaire"]])


def control(folder, *, all_lines=False):
    offline()
    import numpy as np
    import onnxruntime as ort

    ort.disable_telemetry_events()
    from faster_whisper import WhisperModel

    video = folder / "double.mkv"
    streams_out = probe(video, "-count_packets")
    audios = streams(streams_out, "audio")
    subs = streams(streams_out, "subtitle")
    if not (
        len(audios) >= 2
        and audios[0].get("tags", {}).get("language") == "fra"
        and audios[0]["disposition"]["default"]
        and len(subs) == 1
        and subs[0].get("tags", {}).get("language") == "fra"
        and not subs[0]["disposition"]["forced"]
    ):
        raise ValueError("Pistes inattendues")
    rows = read(folder / "traduction.json")
    cues = (folder / "fr.srt").read_text(encoding="utf8").strip().split("\n\n")
    audit = read(folder / "debits.json")
    expected = [n for n, r in enumerate(rows, 1) if not r.get("muet")]
    if (
        not expected
        or len(cues) != int(subs[0]["nb_read_packets"])
        or [a["segment"] for a in audit] != expected
    ):
        raise ValueError("Données de voix ou de sous-titres incohérentes.")
    sha = digest(video)
    if all_lines and (
        read(folder / "rendu.json")["traduction"] != digest(folder / "traduction.json")
        or read(folder / "mixage_export.json")["fichiers"]["double.mkv"] != sha
        or read(folder / "mixage.json")["fichiers"]["debits.json"] != digest(folder / "debits.json")
    ):
        raise ValueError("Le texte, les horaires ou le MKV ont changé depuis le dernier export.")

    def seconds(stamp):
        h, m, s, ms = map(int, re.split("[:,]", stamp))
        return 3600 * h + 60 * m + s + 0.001 * ms

    exceptions = []
    for cue in cues:
        number, times, *lines = cue.splitlines()
        a, b = map(seconds, times.split(" --> "))
        if len(lines) > 2 or max(map(len, lines)) > 42 or len(" ".join(lines)) / (b - a) > 17.05:
            exceptions.append(int(number))
    model = WhisperModel(
        str(model_dir("small")),
        device="cpu",
        compute_type="int8",
        cpu_threads=5,
        local_files_only=True,
    )
    delay = playback_origin(
        folder, dub=True, default=-float(streams_out["format"].get("start_time", 0))
    )
    windows = []
    for i in sorted({round(k * (len(audit) - 1) / 5) for k in range(6)}):
        pos = audit[i]["debut"]
        # Reculer si le dernier échantillon ne contient qu'un bref mot.
        if i == len(audit) - 1:
            pos = max(0, audit[i]["fin"] - 25)
        raw = ff(
            "-ss",
            max(0, pos + delay),
            "-i",
            video,
            "-map",
            "0:a:0",
            "-t",
            26,
            "-ar",
            16000,
            "-ac",
            1,
            "-f",
            "f32le",
            "-",
            raw=True,
        )
        wave = np.frombuffer(raw, dtype="<f4")
        code, p, _ = model.detect_language(audio=wave)
        windows.append({"debut": round(pos, 2), "langue": code, "confiance": round(p, 3)})
        print("VF", windows[-1], flush=True)
    save(
        folder / "controle-vf.json",
        {
            "sha256": sha,
            "piste": audios[0]["tags"]["title"],
            "duree": float(streams_out["format"]["duration"]),
            "sous_titres": len(cues),
            "exceptions": exceptions,
            "passages": windows,
            "segments_audio": len(audit),
            "debit_max": max(r["debit"] for r in audit),
            "passages_sans_voix": [r["start"] for r in rows if r.get("muet")],
        },
    )
    if all_lines:
        check_lines(folder, model, rows, audit, delay, sha)
    if any(w["langue"] != "fr" for w in windows):
        raise ValueError("Langue de sortie à contrôler, voir controle-vf.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dossier", type=Path)
    parser.add_argument(
        "--repliques", action="store_true", help="Comparer chaque réplique au son du MKV"
    )
    args = parser.parse_args()
    folder = args.dossier.resolve(strict=True)
    with lock(folder):
        control(folder, all_lines=args.repliques)
