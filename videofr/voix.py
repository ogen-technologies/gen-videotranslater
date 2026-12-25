"""Planification et rendu audio. Un fichier de travail séparé par voix et superposition."""

import math
import shutil
import subprocess as sp
import time
import wave
from collections import defaultdict
from pathlib import Path

from videofr import dialogue, rythme
from videofr.ai_center import ENGINE, require_clone
from videofr.atelier import (
    BASE,
    digest,
    duration,
    ff,
    key,
    probe,
    read,
    save,
    worker_python,
    write,
)
from videofr.export import mux, record_outputs, verified_outputs
from videofr.qualite import PROFILES, profiles
from videofr.synthese import load_index, synth

RATE = dialogue.RATE


def isolated_reference(a):
    return a.source_reference == "isolee" or (a.source_reference == "auto" and a.ambiance)


def references(d, a, rows, video=None, limit=None, *, regions=None):
    refs = {}
    people = {r.get("intervenant", "P1") for r in rows}
    if a.voix:
        for item in a.voix:
            person, sep, path = item.partition("=")
            if not sep or not path or person not in people or person in refs:
                raise ValueError(
                    f"Indiquer une seule référence par personne parmi {sorted(people)}"
                )
            refs[person] = path
    elif a.reference or a.extrait is not None:
        if len(people) != 1:
            raise ValueError("Plusieurs voix. Préciser --voix P1=@24,10 ou --voix P1=autorise.wav")
        refs[next(iter(people))] = (
            str(a.reference) if a.reference else f"@{a.extrait},{a.duree_extrait}"
        )
    if refs and not a.accord:
        raise ValueError("Consentement explicite nécessaire pour toutes les références")
    tmp = d / "travail-voix"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(mode=0o700)
    for person, value in refs.items():
        dest = tmp / (person + ".wav")
        if value.startswith("@"):
            fields = value[1:].split(",")
            start = float(fields[0])
            length = float(fields[1]) if len(fields) == 2 else a.duree_extrait
            if isolated_reference(a) or video is None:
                source = d / "htdemucs/mix/vocals.wav" if isolated_reference(a) else d / "audio.wav"
                available = duration(source)
                track = 0
            else:
                source, available, track = video, limit, a.piste
            if not (
                len(fields) <= 2 and 3 <= length <= 20 and 0 <= start <= available - length + 0.001
            ):
                raise ValueError("Référence hors période traitée ou durée hors de 3 à 20 secondes")
            # Qwen attend 24 kHz. Éviter la réduction à 16 kHz de la piste ASR.
            ff(
                "-ss",
                start,
                "-i",
                source,
                "-map",
                f"0:a:{track}",
                "-t",
                length,
                "-af",
                f"aresample={RATE}:async=1:first_pts=0",
                "-ac",
                1,
                "-ar",
                RATE,
                dest,
            )
            if abs(duration(dest) - length) > 0.05:
                raise ValueError(
                    f"Extrait tronqué pour {person}. Rapprocher la fin de la dernière parole."
                )
            if regions is not None:
                regions[person] = [start, length]
        else:
            source = Path(value).expanduser().resolve(strict=True)
            if source.suffix.lower() != ".wav" or probe(source)["format"]["format_name"] != "wav":
                raise ValueError("Référence WAV attendue")
            ff("-i", source, "-t", 20, "-ac", 1, "-ar", RATE, dest)
        if duration(dest) < 2.95:
            raise ValueError(f"Référence trop courte pour {person}")
    return {who: tmp / (who + ".wav") for who in refs}


class TimingError(ValueError):
    def __init__(self, segment, cause):
        self.segment = segment
        super().__init__(f"Segment {segment} — {cause}")


def pause_ranges(data, *, detect=False):
    """Repérer les longues pauses. Toute zone de parole détectée est protégée."""
    import numpy as np

    wave_data = np.frombuffer(data, dtype="<i2")
    frame = RATE // 100
    blocks = wave_data[: len(wave_data) // frame * frame].reshape(-1, frame).astype("float32")
    if len(blocks) < 65:
        return []
    rms = np.sqrt(np.mean(blocks**2, axis=1))
    peak = np.max(np.abs(blocks), axis=1)
    quiet = (rms < 100) & (peak < 250)
    if detect:
        threshold = min(1100.0, float(np.percentile(rms, 95)) * 0.24)
        candidate = (rms < threshold) & (peak < 4100)
        gaps = np.flatnonzero(np.diff(candidate, prepend=False, append=False)).reshape(-1, 2)
        if any(end - start >= 65 for start, end in gaps):
            try:
                from faster_whisper.vad import VadOptions, get_speech_timestamps
            except ImportError:
                pass  # Environnement de montage minimal, garder les seuils conservateurs.
            else:
                # L'analyse est effectuée sur une copie de la seule réplique, ramenée à 16 kHz.
                raw = ff(
                    "-f",
                    "s16le",
                    "-ar",
                    RATE,
                    "-ac",
                    1,
                    "-i",
                    "-",
                    "-ar",
                    16000,
                    "-f",
                    "f32le",
                    "-",
                    raw=True,
                    stdin=data,
                )
                intervals = get_speech_timestamps(
                    np.frombuffer(raw, dtype="<f4"),
                    VadOptions(
                        threshold=0.25,
                        neg_threshold=0.13,
                        min_silence_duration_ms=260,
                        min_speech_duration_ms=75,
                        speech_pad_ms=90,
                    ),
                )
                if intervals:
                    quiet = candidate
                    for part in intervals:
                        quiet[part["start"] // 160 : (part["end"] + 159) // 160] = False
    edges = np.flatnonzero(np.diff(quiet, prepend=False, append=False)).reshape(-1, 2)
    return [(int(a) * frame, int(b) * frame) for a, b in edges if b - a >= 65]


def shorten_pauses(data, room, *, detect=False):
    """Raccourcir les pauses de synthèse avant de planifier les débits de la piste."""
    import numpy as np

    wave_data = np.frombuffer(data, dtype="<i2")
    frame = RATE // 100
    needed = len(wave_data) - room
    result = []
    pos = 0
    for left, right in pause_ranges(data, detect=detect):
        # Conserver les pauses naturelles des prises qui tiennent déjà dans la fenêtre.
        extra = max(0, right - left - 120 * frame) if detect else 0
        if max(needed, extra) < frame:
            continue
        remove = min(right - left - 36 * frame, max(needed, extra))
        middle = (left + right) // 2
        start = middle - remove // 2
        end = start + remove
        fade = frame // 2
        blend = np.linspace(0, 1, fade)
        result.extend(
            [
                wave_data[pos:start],
                (
                    wave_data[start : start + fade] * (1 - blend)
                    + wave_data[end : end + fade] * blend
                ).astype("<i2"),
            ]
        )
        pos = end + fade
        needed -= remove
    if not result:
        return data
    result.append(wave_data[pos:])
    return np.concatenate(result).tobytes()


def read_pcm(path):
    with wave.open(str(path)) as clip:
        if (clip.getframerate(), clip.getsampwidth(), clip.getnchannels()) != (RATE, 2, 1):
            raise ValueError(f"Format de clip incorrect {path.name}")
        count = clip.getnframes()
        data = clip.readframes(count)
    if not data or len(data) != 2 * count:
        raise ValueError("Prise audio vide ou tronquée")
    return data


def fit(path, room, *, audit=None, prepared=None):
    """Accélérer dans le domaine temporel, sans couper les échantillons de fin."""
    if room <= 0:
        raise ValueError("Temps disponible nul")
    data = prepared if prepared is not None else read_pcm(path)
    if prepared is None and len(data) // 2 > 1.25 * room:
        data = shorten_pauses(data, room, detect=True)
    count = len(data) // 2
    if audit is not None:
        saved = round(duration(path) - count / RATE, 3)
        if saved > 0:
            audit["pauses_reduites_s"] = saved
    if count <= room:
        return data, 1.0
    source = data
    speed = count / room
    if speed > 3.5:
        raise ValueError(
            f"Débit x{speed:.2f} inexploitable, renseigner une formulation brève dans oral"
        )
    for _ in range(5):
        steps = max(1, math.ceil(math.log2(speed)))
        # Le silence final protège les dernières consonnes lors du recouvrement atempo.
        af = "apad=pad_dur=0.045," + ",".join([f"atempo={speed ** (1 / steps):.8f}"] * steps)
        data = ff(
            "-f",
            "s16le",
            "-ar",
            RATE,
            "-ac",
            1,
            "-i",
            "-",
            "-af",
            af,
            "-ar",
            RATE,
            "-ac",
            1,
            "-f",
            "s16le",
            "-",
            raw=True,
            stdin=source,
        )
        if 0 < len(data) // 2 <= room:
            return data, speed
        speed *= max(1.015, len(data) / (room * 2) * 1.01)
    raise ValueError("Raccourcir la formulation orale, aucune coupe automatique")


def layout(rows):
    lanes = defaultdict(list)
    for i, r in enumerate(rows):
        if r.get("muet"):
            continue
        person = r.get("intervenant", "P1")
        k = 1
        while lanes[person, k] and lanes[person, k][-1][1]["end"] > r["start"] + 0.01:
            k += 1
        lanes[person, k].append((i, r))
    return lanes


def window(lane, index, total):
    row = lane[index][1]
    end = round((row["end"] + 2.5) * RATE)
    if index + 1 < len(lane):
        end = min(end, round(lane[index + 1][1]["start"] * RATE))
    return round(row["start"] * RATE), min(total, end)


def delay_budget(lane, sizes, total):
    """Temps que chaque réplique peut céder sans accélérer les suivantes."""
    spare = [0] * len(lane)
    for j in reversed(range(len(lane))):
        start, stop = window(lane, j, total)
        if j + 1 < len(lane) and stop == round(lane[j + 1][1]["start"] * RATE):
            stop = min(total, stop + spare[j + 1])
        spare[j] = max(0, min(round(0.9 * RATE), stop - start - sizes[j]))
    return spare


def time_slot(lane, sizes, j, pos, total, *, reserve=None):
    """Répartir le temps entre voisins avant une accélération perceptible."""
    origin, stop = window(lane, j, total)
    size = sizes[j]
    if j + 1 < len(lane):
        next_start, next_end = window(lane, j + 1, total)
        # Une phrase dense peut aussi profiter d'un peu d'avance sur celle-ci.
        # Garder une marge pour le recouvrement atempo et ne pas déplacer une surcharge.
        missing = math.ceil(sizes[j + 1] / 1.22) - (next_end - next_start)
        earliest = max(pos, origin - round(0.7 * RATE))
        slack = stop - earliest - math.ceil(size / 1.12)
        if stop == next_start and missing > 0 and slack > 0:
            stop -= min(missing, slack, round(0.7 * RATE))
    start = max(pos, origin - min(max(0, size - (stop - origin)), round(0.7 * RATE)))
    target = math.ceil(size / 1.22)
    if (
        j + 1 < len(lane)
        and stop == next_start
        and (start > origin or size > 1.25 * (stop - start))
    ):
        # Rembourser en priorité le temps cédé à la réplique précédente.
        if reserve is None:
            reserve = delay_budget(lane, sizes, total)
        wanted = size if start > origin else target
        stop += min(reserve[j + 1], max(0, wanted - (stop - start)), total - stop)
    if size > 1.25 * (stop - start):
        start = max(pos, origin - round(1.1 * RATE), stop - target)
    return start, stop


def render(folder, rows, length, reports=None, *, alignment=None):
    total = round(RATE * length)
    if alignment is None:
        alignment = dialogue.Alignment()
    clips = read(folder / "voix.json")
    if len(clips) != len(rows):
        raise ValueError("Liste de clips incomplète")
    directory = folder / "pistes"
    directory.mkdir(exist_ok=True)
    paths, warnings, audit = [], [], []
    for i, report in enumerate(reports or [], 1):
        if report and report.get("ancien_nombre"):
            warnings.append(
                f"Segment {i} à {rows[i - 1]['start']:.2f} s. Ancienne lecture du nombre à vérifier. "
                "La prochaine synthèse regroupera les millions."
            )
        if report and report.get("raccord"):
            part = report["raccord"]
            message = (
                f"Segment {i} à {rows[i - 1]['start']:.2f} s. Mot isolé « {rows[i - 1]['fr']} » "
                f"repris de la prise {part['origine']} (« {part['mot']} », "
                f"{part['debut']:.2f} à {part['fin']:.2f} s). Vérifier la source et le raccord."
            )
            warnings.append(message)
            print(message)
        elif report and report.get("contexte"):
            warnings.append(
                f"Segment {i} isolé après synthèse en contexte avec le timbre de la même référence. Vérifier le mot à l’écoute."
            )
        elif report and report.get("timbre_seul"):
            message = f"Segment {i} repris avec le timbre seul du même extrait. Vérifier les mots et l’intonation."
            warnings.append(message)
        elif report and report.get("repris"):
            message = f"Segment {i} repris après rejet. Vérifier les mots à l’écoute."
            warnings.append(message)
        if report and report.get("ecart_texte"):
            message = f"Segment {i} à vérifier. La retranscription française diffère du texte oral."
            warnings.append(message)
        if report and report.get("ecart"):
            message = f"Segment {i} à écouter. La retranscription de la prise Studio diffère du texte français."
            warnings.append(message)
    lanes = layout(rows)
    count = sum(map(len, lanes.values()))
    for (name, k), lane in lanes.items():
        path = directory / f"{name}-{k}.wav"
        tmp = path.with_suffix(".tmp.wav")
        with wave.open(str(tmp), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", "NONE"))
            pos = 0

            def silence(count):
                while count > 0:
                    n = min(RATE * 4, count)
                    out.writeframesraw(bytes(2 * n))
                    count -= n

            sources = [folder / "clips" / clips[i] for i, _ in lane]
            sizes = [round(duration(clip) * RATE) for clip in sources]
            raw_sizes = sizes.copy()
            reserve = delay_budget(lane, sizes, total)
            buffer = {}

            crowded = []
            for idx, (_, row) in enumerate(lane):
                next_start = lane[idx + 1][1]["start"] if idx + 1 < len(lane) else length
                nominal_room = min(row["end"] + 2.5, next_start) - row["start"]
                crowded.append(raw_sizes[idx] > 1.20 * RATE * nominal_room)
            crowded.append(False)

            for j, (i, r) in enumerate(lane):
                adjustments = {}
                raw_size = raw_sizes[j]
                try:
                    # Deux WAV au maximum, quelle que soit la durée totale de la vidéo.
                    for idx in range(j, min(j + 2, len(lane))):
                        if idx not in buffer:
                            next_row = lane[idx][1]
                            nominal = round((next_row["end"] - next_row["start"]) * RATE)
                            raw = read_pcm(sources[idx])
                            buffer[idx] = (
                                shorten_pauses(raw, nominal, detect=True)
                                if crowded[idx] or crowded[idx + 1]
                                else raw
                            )
                            sizes[idx] = len(buffer[idx]) // 2
                    compact = buffer.pop(j)
                    start, stop = time_slot(lane, sizes, j, pos, total, reserve=reserve)
                    data, speed = fit(sources[j], stop - start, audit=adjustments, prepared=compact)
                    if speed == 1 and len(data) // 2 == raw_size:
                        start, data, speed = alignment.place(
                            sources[j], data, r, start, stop, adjustments
                        )
                    data = dialogue.soften_room(data)
                    if start < pos or start + len(data) // 2 > stop:
                        raise ValueError("Le calage dépasse la fenêtre disponible.")
                    silence(start - pos)
                except ValueError as exc:
                    raise TimingError(i + 1, exc) from exc
                if speed > 1.25:
                    msg = f"Segment {i + 1} à {r['start']:.2f} s accéléré x{speed:.2f}. Réviser le champ oral."
                    print(msg)
                    warnings.append(msg)
                if "fin_en_avance_s" in adjustments:
                    warnings.append(
                        f"Segment {i + 1} à {r['start']:.2f} s. La VF se termine "
                        f"{adjustments['fin_en_avance_s']:.2f} s avant la fin prévue. Vérifier la durée du texte."
                    )
                out.writeframesraw(data)
                pos = start + len(data) // 2
                audit.append(
                    {
                        "segment": i + 1,
                        "piste": path.name,
                        "debut": start / RATE,
                        "fin": pos / RATE,
                        "debit": round(speed, 5),
                        "duree_brute": raw_size / RATE,
                        **adjustments,
                    }
                )
                print(f"Assemblage {len(audit)} / {count}", flush=True)
            silence(total - pos)
        tmp.replace(path)
        paths.append(path)
    if not paths:
        raise ValueError("Aucune réplique à synthétiser")
    save(folder / "debits.json", sorted(audit, key=lambda x: x["segment"]))
    write(folder / "controle-voix.txt", "".join(w + "\n" for w in warnings))
    inputs = [s for path in paths for s in ("-i", path)]
    ff(
        *inputs,
        "-filter_complex",
        f"amix=inputs={len(paths)}:normalize=0:duration=longest,"
        "highpass=f=75,equalizer=f=320:t=q:w=0.85:g=-1.5,"
        "equalizer=f=2800:t=q:w=0.8:g=2.2,alimiter=limit=0.90:latency=1",
        "-ar",
        RATE,
        "-ac",
        1,
        folder / "parole.tmp.wav",
    )
    return paths


def mix(folder, ambiance):
    args = ["-i", folder / "parole.tmp.wav"]
    if ambiance:
        args += ["-i", folder / "htdemucs/mix/no_vocals.wav"]
        graph = (
            "[0:a]asplit=2[parole][cle];[1:a]highpass=f=50,"
            "agate=threshold=0.005:ratio=1.6:range=0.25:attack=10:release=240,"
            "volume=0.36[fond];"
            "[fond][cle]sidechaincompress=threshold=0.016:ratio=8:attack=8:release=350[bas];"
            "[parole][bas]amix=inputs=2:duration=first:normalize=0,"
        )
    else:
        graph = "[0:a]"
    graph += "loudnorm=I=-18:LRA=10:TP=-2.5,aresample=48000,alimiter=limit=0.88:latency=1"
    dest = folder / ("mix-fr.wav" if ambiance else "fr.wav")
    tmp = dest.with_suffix(".tmp.wav")
    ff(*args, "-filter_complex", graph, "-ar", 48000, "-ac", 2 if ambiance else 1, tmp)
    if abs(duration(tmp) - duration(folder / "parole.tmp.wav")) > 0.04:
        raise ValueError("Durée du mix incorrecte")
    tmp.replace(dest)
    (folder / "parole.tmp.wav").unlink()


def isolate(v, d, a, fd):
    from videofr.separation import ready

    if ready(d):
        print("Pistes Demucs vérifiées et réutilisées.", flush=True)
        return
    bg = worker_python("demucs", ".fond")
    if not bg.exists():
        raise ValueError("Installer le fond avec bash installer.sh ambiance")
    print("Séparation des voix et du fond…", flush=True)
    sp.run(
        [bg, "-u", BASE / "run.py", "separation", v, d, str(a.piste), str(a.essai)],
        pass_fds=(fd,),
        check=True,
    )


def prepare_mix(d, rows, length, reports, ambiance, *, video=None):
    start = time.perf_counter()
    audio = "mix-fr.wav" if ambiance else "fr.wav"
    outputs = (audio, "debits.json", "controle-voix.txt")
    clips = read(d / "voix.json")
    stem = d / "htdemucs/mix/vocals.wav" if ambiance else None
    stem_sha = digest(stem) if stem else None
    alignment = dialogue.Alignment()
    timeline = [
        (
            r["start"],
            r["end"],
            r.get("intervenant", "P1"),
            r.get("muet", False),
            r.get("oral") or r["fr"],
        )
        for r in rows
    ]
    stamp = key(
        [
            digest(Path(__file__)),
            digest(Path(dialogue.__file__)),
            digest(Path(rythme.__file__)),
            alignment.signature,
            stem_sha,
            length,
            timeline,
            reports,
            clips,
            {name: digest(d / "clips" / name) for name in set(clips) if name},
            read(d / "htdemucs/mix/ok.json")["no_vocals.wav"] if ambiance else None,
        ]
    )
    files = verified_outputs(d, "mixage", stamp, outputs)
    if files:
        print("Mixage français vérifié et réutilisé.", flush=True)
    else:
        if video and (d / "projet.json").is_file():
            alignment.source = rythme.analyse(
                d, read(d / "projet.json"), video=video, vocals=stem, vocals_sha=stem_sha
            )
        print("Assemblage des pistes françaises", flush=True)
        tracks = render(d, rows, length, reports, alignment=alignment)
        print("Mixage et normalisation de la VF…", flush=True)
        mix(d, ambiance)
        files = record_outputs(d, "mixage", start, stamp, outputs)
        for path in tracks:
            path.unlink(missing_ok=True)
    return files[audio]


def prepare_voices(v, d, a, length, fd, rows, version):
    voices = {r.get("intervenant", "P1") for r in rows if not r.get("muet")}
    if getattr(a, "assembler", False):
        index = load_index(d, version)
        quality = index["qualites"]
        a.fidele_strict = index["fidele_strict"]
        a.ambiance = a.ambiance or index["ambiance"]
        print("Montage à partir des prises enregistrées, sans synthèse.", flush=True)
        reports = synth(
            d,
            {},
            fd,
            profiles=quality,
            strict=a.fidele_strict,
            saved_names=index["noms"],
            pronunciation=index.get("prononciation", 1),
            montage={
                "ambiance": a.ambiance,
                "reperes_video": index.get("reperes_video", {}),
                "isolee": index.get("isolee"),
            },
        )
        return (
            {p: ENGINE if p in quality else "Estelle" for p in sorted(voices)},
            quality,
            reports,
            False,
        )
    if a.voix or a.extrait is not None or a.reference:
        require_clone()
    needs_stems = a.extrait is not None or any("=@" in arg for arg in a.voix or [])
    prepare = a.isoler or (needs_stems and isolated_reference(a))
    if prepare:
        isolate(v, d, a, fd)
    try:
        regions = {}
        refs = references(d, a, rows, v, length, regions=regions)
        assignment = {p: (ENGINE if p in refs else "Estelle") for p in sorted(voices)}
        quality = profiles(a, refs)
        for person, voice in assignment.items():
            mode = " · " + PROFILES[quality[person]] if person in quality else ""
            print(f"{person} — {voice}{mode}", flush=True)
        reports = synth(
            d,
            refs,
            fd,
            profiles=quality,
            strict=a.fidele_strict,
            montage={
                "ambiance": a.ambiance,
                "reperes_video": regions,
                "isolee": isolated_reference(a) if needs_stems else None,
            },
        )
    finally:
        if (d / "travail-voix").is_dir():
            shutil.rmtree(d / "travail-voix")
    return assignment, quality, reports, prepare


def dub(v, d, a, length, fd, *, media_sha=None):
    version = digest(d / "traduction.json")
    rows = read(d / "traduction.json")
    assignment, quality, reports, prepare = prepare_voices(v, d, a, length, fd, rows, version)
    if version != digest(d / "traduction.json"):
        raise ValueError("Le texte a changé pendant la synthèse. Relancer le rendu.")
    if a.ambiance and not prepare:
        isolate(v, d, a, fd)
    start = time.perf_counter()
    try:
        mix_sha = prepare_mix(d, rows, length, reports, a.ambiance, video=v)
    except TimingError as error:
        checkpoint = d / "reprise-voix.json"
        if checkpoint.is_file():
            save(checkpoint, {**read(checkpoint), "segments": [error.segment], "montage": True})
        raise
    if version != digest(d / "traduction.json"):
        raise ValueError("Le texte a changé pendant le doublage. Relancer le rendu.")
    outputs = ("double.mkv", "ffprobe-double.json", "rendu.json")
    stamp = key(
        [
            media_sha or digest(v),
            a.essai,
            a.piste,
            a.ambiance,
            a.fidele_strict,
            version,
            assignment,
            quality,
            reports,
            mix_sha,
            digest(d / "fr.srt"),
            digest(Path(__file__).with_name("export.py")),
            digest(Path(__file__)),
        ]
    )
    if verified_outputs(d, "mixage_export", stamp, outputs):
        print("Doublage complet vérifié et réutilisé.", flush=True)
        (d / "reprise-voix.json").unlink(missing_ok=True)
        return
    print("Export du MKV et vérification des pistes…", flush=True)
    mux(v, d, True, a.essai, a.piste, a.ambiance)
    save(
        d / "rendu.json",
        {
            "voix": assignment,
            "qualites": quality,
            "fidele_strict": a.fidele_strict,
            "secours_timbre": [i for i, r in enumerate(reports, 1) if r and r.get("timbre_seul")],
            "ecarts_texte": [i for i, r in enumerate(reports, 1) if r and r.get("ecart_texte")],
            "nombres_a_revoir": [
                i for i, r in enumerate(reports, 1) if r and r.get("ancien_nombre")
            ],
            "reprises_voix": [i for i, r in enumerate(reports, 1) if r and r.get("repris")],
            "raccords": {
                str(i): r["raccord"] for i, r in enumerate(reports, 1) if r and r.get("raccord")
            },
            "mots_en_contexte": [i for i, r in enumerate(reports, 1) if r and r.get("contexte")],
            "repliques_audio": sum(not r.get("muet") for r in rows),
            "debit_max": max(item["debit"] for item in read(d / "debits.json")),
            "prises_studio": {
                str(i): {"prise": r["prise"], "ecart": r["ecart"]}
                for i, r in enumerate(reports, 1)
                if r and "ecart" in r
            },
            "ambiance": a.ambiance,
            "traduction": version,
            "taille": (d / "double.mkv").stat().st_size,
        },
    )
    record_outputs(d, "mixage_export", start, stamp, outputs)
    (d / "reprise-voix.json").unlink(missing_ok=True)
