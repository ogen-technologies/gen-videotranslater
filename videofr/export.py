"""Remuxage sans réencodage de la VO et vérification avant remplacement."""

import math
import re
import subprocess as sp
import time
from pathlib import Path

from videofr.atelier import digest, ff, key, probe, read, save, streams, timing, write
from videofr.texte import subtitles, validate


def hashes(path, count, first=0):
    args = ["-i", path, "-map", "0:v:0"]
    for i in range(first, first + count):
        args += ["-map", f"0:a:{i}"]
    return (
        ff(*args, "-c", "copy", "-f", "streamhash", "-hash", "sha256", "-", raw=True)
        .decode()
        .splitlines()
    )


def copied_starts(source, original, target, copied):
    """Comparer le même paquet, même si le MP4 masque le préroulage AAC dans start_time."""

    def first_pts(path, stream):
        data = probe(
            path,
            "-select_streams",
            str(stream["index"]),
            "-read_intervals",
            "%+#1",
            "-show_entries",
            "packet=pts_time",
        )
        packets = data.get("packets")
        return packets[0].get("pts_time") if packets else None

    before, after = first_pts(source, original), first_pts(target, copied)
    if before is None or after is None:
        # Ne jamais soustraire l'heure d'un paquet à celle déclarée par l'autre conteneur.
        before, after = original.get("start_time"), copied.get("start_time")
    if any(t is None or not math.isfinite(float(t)) for t in (before, after)):
        raise ValueError("Horodatage manquant pour contrôler la synchronisation audio/vidéo.")
    return float(before), float(after)


def verify_sync(video, info, tmp, out, track, dub):
    """Contrôler la VO copiée et retrouver l'origine des temps du projet dans le MKV."""
    v_in, v_out = copied_starts(video, streams(info, "video")[0], tmp, streams(out, "video")[0])
    a_in, a_out = copied_starts(
        video, streams(info, "audio")[track], tmp, streams(out, "audio")[track + int(dub)]
    )
    before, after = a_in - v_in, a_out - v_out
    change = round(after - before, 6)
    if abs(change) > 0.100:
        raise ValueError(
            f"Décalage audio/vidéo modifié de plus de 100 ms sur la VO {track + 1} "
            f"({before * 1000:+.1f} ms → {after * 1000:+.1f} ms)."
        )
    out["decalage_av_source_s"] = round(before, 6)
    out["decalage_av_s"] = round(after, 6)
    out["variation_av_s"] = change
    # FFmpeg soustrait le début de l'entrée puis peut translater toutes les pistes
    # pour que le premier paquet du MKV soit à un temps positif ou nul.
    origin = v_out - v_in + float(info["format"].get("start_time", 0))
    out["origine_montage_s"] = round(origin - float(out["format"].get("start_time", 0)), 6)
    return origin


def playback_origin(folder, *, dub, default=0.0):
    """Position du temps zéro du projet à la lecture, y compris pour les anciens exports."""
    report = folder / ("ffprobe-double.json" if dub else "ffprobe.json")
    try:
        return float(read(report).get("origine_montage_s", default))
    except FileNotFoundError:
        return default


def mux(video, folder, dub, limit, track, ambiance=False):
    info = probe(video)
    original = streams(info, "audio")
    args = ["-i", video, "-i", folder / "fr.srt"]
    if dub:
        args += ["-i", folder / ("mix-fr.wav" if ambiance else "fr.wav")]
    args += ["-map", "0:v:0"]
    if dub:
        args += ["-map", "2:a:0"]
    args += [
        "-map",
        "0:a",
        "-map",
        "1:s:0",
        "-c",
        "copy",
        "-c:s:0",
        "srt",
        "-metadata:s:s:0",
        "language=fra",
        "-metadata:s:s:0",
        "title=Français",
        "-disposition:s:0",
        "0" if dub else "default",
    ]
    n = len(original)
    languages = set()
    if (folder / "traduction.json").is_file():
        languages = {r["lang"] for r in read(folder / "traduction.json")}
    names = {"de": "allemand", "en": "anglais", "ru": "russe", "he": "hébreu", "ar": "arabe"}
    for i, orig in enumerate(original):
        title = orig.get("tags", {}).get("title", "")
        if i == track and languages:
            title = " · ".join(names[code] for code in sorted(languages))
            code = (
                "mul"
                if len(languages) > 1
                else {"de": "deu", "en": "eng", "ru": "rus", "he": "heb", "ar": "ara"}[
                    next(iter(languages))
                ]
            )
            args += [f"-metadata:s:a:{i + int(dub)}", f"language={code}"]
        args += [
            f"-disposition:a:{i + int(dub)}",
            "default" if i == track and not dub else "0",
            f"-metadata:s:a:{i + int(dub)}",
            f"title=VO {i + 1} {title}".strip(),
        ]
    if dub:
        args += [
            "-c:a:0",
            "aac",
            "-b:a:0",
            "192k",
            "-metadata:s:a:0",
            "language=fra",
            "-metadata:s:a:0",
            "title=VF IA • Français",
            "-disposition:a:0",
            "default",
        ]
    if limit:
        args += ["-t", limit]
    output = folder / ("double.mkv" if dub else "sous-titre.mkv")
    tmp = output.with_suffix(".tmp.mkv")
    ff(*args, tmp)
    out = probe(tmp, "-count_packets")
    audio, video_out, sub = [streams(out, k) for k in ("audio", "video", "subtitle")]
    expected = float(info["format"]["duration"])
    expected = min(limit, expected) if limit else expected
    frames = len((folder / "fr.srt").read_text(encoding="utf8").strip().split("\n\n"))
    if (
        len(video_out) != 1
        or len(audio) != n + int(dub)
        or len(sub) != 1
        or sub[0]["tags"].get("language") != "fra"
        or sub[0]["codec_name"] != "subrip"
        or int(sub[0].get("nb_read_packets", 0)) != frames
        or not audio[0 if dub else track]["disposition"]["default"]
        or any(int(s.get("nb_read_packets", 0)) <= 0 for s in audio + video_out)
    ):
        raise ValueError(f"Pistes ou nombre de sous-titres incorrects dans {tmp}")
    origin = verify_sync(video, info, tmp, out, track, dub)
    if abs(float(out["format"]["duration"]) - origin - expected) > 0.35:
        raise ValueError(f"Durée incorrecte dans {tmp}")
    if not limit:
        src, dst = hashes(video, n), hashes(tmp, n, int(dub))
        if src != dst:
            raise ValueError(f"Les empreintes des flux originaux ont changé. Vérifier {tmp}")
        out["sha256_flux_copies"] = dst
    if dub:
        if audio[0].get("tags", {}).get("language") != "fra" or sub[0]["disposition"]["default"]:
            raise ValueError("Sélection de la VF non conforme")
        report = sp.run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-nostats",
                "-xerror",
                "-i",
                tmp,
                "-map",
                "0:a:0",
                "-af",
                "ebur128=peak=true:framelog=verbose",
                "-f",
                "null",
                "-",
            ],
            stderr=sp.PIPE,
            text=True,
            check=True,
        ).stderr
        peaks = re.findall(r"Peak:\s+([-+.0-9]+) dBFS", report)
        loudness = re.findall(r"I:\s+([-+.0-9]+) LUFS", report)
        if not (peaks and loudness) or float(peaks[-1]) >= 0 or float(loudness[-1]) < -65:
            raise ValueError("VF vide, trop faible ou saturée. Vérifier le mix temporaire.")
        out["mix"] = {"crete_dbfs": float(peaks[-1]), "lufs": float(loudness[-1])}
    out["format"]["filename"] = str(output)
    save(folder / ("ffprobe-double.json" if dub else "ffprobe.json"), out)
    tmp.replace(output)
    print(f"Vérifié {output} ({frames} sous-titres, {len(audio)} piste(s) audio)", flush=True)


def warnings(rows, length):
    result = []
    pos = 0
    for i, r in enumerate(rows, 1):
        if r.get("incertain"):
            result.append(f"Paroles incertaines à {r['start']:.2f} s, segment {i}")
        if r["start"] - pos >= 5:
            result.append(
                f"Intervalle sans texte de {pos:.2f} à {r['start']:.2f} s, vérifier le son"
            )
        pos = max(pos, r["end"])
        if re.findall(r"\d+", r["src"]) != re.findall(r"\d+", r["fr"]):
            result.append(f"Chiffres à vérifier au segment {i}")
        if re.search(
            r"\b(nicht|kein\w*|nie|not|never|no|не|нет|لا|لم|לא)\b|n.t\b", r["src"], re.IGNORECASE
        ) and not re.search(
            r"\b(pas|ni|ne|non|aucun\w*|jamais|sans|rien|plus|nul\w*|personne)\b|n['’]",
            r["fr"],
            re.IGNORECASE,
        ):
            result.append(f"Négation à vérifier au segment {i}")
        names = re.findall(r"\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b|\b[A-Z]{2,}\b", r["src"])
        if any(name not in r["fr"] for name in names):
            result.append(f"Nom propre ou sigle à vérifier au segment {i}")
    if length - pos > 2:
        result.append(
            f"Dernier texte à {pos:.2f} s, contrôler les {length - pos:.2f} dernières secondes"
        )
    return result


SUB_FILES = ("source.srt", "fr.srt", "fr.txt", "controle.txt", "sous-titre.mkv", "ffprobe.json")


def verified_outputs(folder, stage, fingerprint, names):
    """Un résultat n'est réutilisé que si toutes les sorties attendues sont intactes."""
    try:
        previous = read(folder / (stage + ".json"))
        if previous["cle"] == fingerprint and all(
            (folder / name).is_file() and previous["fichiers"][name] == digest(folder / name)
            for name in names
        ):
            return previous["fichiers"]
    except (FileNotFoundError, ValueError, TypeError, KeyError):
        pass
    return None


def record_outputs(folder, stage, start, fingerprint, names, **extra):
    files = {name: digest(folder / name) for name in names}
    timing(folder, stage, start, cle=fingerprint, fichiers=files, **extra)
    return files


def export(video, folder, track, limit, length, *, media_sha=None):
    start = time.perf_counter()
    fingerprint = key(
        [
            media_sha or digest(video),
            track,
            limit,
            length,
            digest(folder / "traduction.json"),
            digest(folder / "source.json"),
            digest(Path(__file__)),
            digest(Path(__file__).with_name("texte.py")),
        ]
    )
    if verified_outputs(folder, "export", fingerprint, SUB_FILES):
        print("Sous-titres et MKV déjà vérifiés, réutilisation.", flush=True)
        return
    rows = read(folder / "traduction.json")
    validate(rows, length)
    alerts = list(read(folder / "source.json")["alertes"]) + warnings(rows, length)
    for field, name in [("src", "source.srt"), ("fr", "fr.srt")]:
        alerts += subtitles(rows, field, folder / name, length)
    write(folder / "fr.txt", "".join(r["fr"].strip() + "\n" for r in rows))
    write(folder / "controle.txt", "".join(x + "\n" for x in alerts))
    count = len(alerts)
    print(f"{count} point{'s' if count > 1 else ''} à relire dans controle.txt", flush=True)
    mux(video, folder, False, limit, track)
    record_outputs(folder, "export", start, fingerprint, SUB_FILES, alertes=len(alerts))
