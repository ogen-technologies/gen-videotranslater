"""Contrôles reproductibles sans modèle, serveur, GPU ni écran."""

import contextlib
import io
import subprocess as sp
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from videofr.atelier import (
    BASE,
    LANG,
    digest,
    duration,
    extract,
    ff,
    lock,
    probe,
    read,
    save,
    streams,
)
from videofr.export import copied_starts, export, mux, verify_sync
from videofr.installation import fetch
from videofr.nombres import pronounce
from videofr.qualite import Inspector, discrepancies, profiles
from videofr.texte import join_words, phrases, split_text, stamp, subtitles
from videofr.video import asr, job, options, purge
from videofr.voix import mix, references, render


class TestVideoFR(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name) / "Essai n°1 — שלום"
        self.d.mkdir()

    def test_srt(self):
        self.assertEqual(stamp(59.9998), "00:01:00,000")
        self.assertEqual(stamp(3600.045), "01:00:00,045")
        for s in [
            "Le petit train part ce soir. " * 30,
            "أين محطة القطار؟ " * 10,
            "איפה תחנת הרכבת? " * 10,
        ]:
            cues = list(split_text(s))
            self.assertTrue(
                all(len(c.splitlines()) <= 2 and max(map(len, c.splitlines())) <= 42 for c in cues)
            )
            self.assertEqual(" ".join(cues).split(), s.split())
        alerts = subtitles([{"start": 0, "end": 0.2, "fr": "A" * 51}], "fr", self.d / "fr.srt")
        self.assertEqual(len(alerts), 2)
        self.assertEqual(
            pronounce("14, 15 et 3 710 000."),
            "quatorze, quinze et trois millions sept cent dix mille.",
        )
        self.assertEqual(pronounce("3.710.000."), "trois millions sept cent dix mille.")
        self.assertNotIn("million", pronounce("192.168.100.100"))
        self.assertNotIn("million", pronounce("3.710.000", group_millions=False))

    def test_frontiere(self):
        d = self.d / "blocs"
        d.mkdir()

        def mot(i, txt, delta=0):
            return {
                "lang": "de",
                "text": " " + txt,
                "start": i + delta,
                "end": i + 0.5 + delta,
                "proba": 0.95,
            }

        a = [mot(178, "Berlin"), mot(179, "um"), mot(180, "neun")]
        b = [mot(179, "um", 0.08), mot(180, "neun", 0.12), mot(181, "Uhr.")]
        save(d / "0000.json", {"lang": "de", "debut": 0, "mots": a})
        save(d / "0180.json", {"lang": "de", "debut": 180, "mots": b})
        self.assertEqual(phrases(self.d)["rows"][0]["src"], "Berlin um neun Uhr.")
        self.assertEqual(len(join_words([mot(1, "Ja")], [mot(3, "Ja")], 2, [])), 2)

    def test_verrou_et_interruption(self):
        f = self.d / "traduction.json"
        with lock(self.d):
            save(f, [{"fr": "Ma correction"}])
            with self.assertRaises(ValueError), lock(self.d):
                self.fail("double verrou")
        with (
            patch.object(Path, "replace", side_effect=OSError("disque plein")),
            self.assertRaises(OSError),
        ):
            save(f, [])
        self.assertEqual(read(f)[0]["fr"], "Ma correction")

    def test_gpu_simule(self):
        for mem, results, expected in [
            (420, [0], ["cpu"]),
            (3900, [-6, 0], ["cuda", "cpu"]),
            (3850, [1, 0], ["cuda", "cpu"]),
            (None, [0], ["cpu"]),
        ]:
            with (
                patch("videofr.video.gpu_memory", return_value=mem),
                patch("videofr.video.sp.run") as run,
            ):
                run.side_effect = [sp.CompletedProcess([], code) for code in results]
                asr(self.d, options(["a.mp4"]), 1)
                self.assertEqual([x.args[0][-1] for x in run.call_args_list], expected)

    def test_hors_ligne(self):
        code = "from videofr.horsligne import offline; offline(); import socket; socket.socket(socket.AF_INET)"
        run = sp.run(
            [sys.executable, "-c", code], capture_output=True, text=True, cwd=BASE, check=False
        )
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("PermissionError", run.stderr)
        dest = self.d / "modele"
        dest.write_text("modèle précédent")
        with (
            patch("videofr.installation.urlopen", side_effect=TimeoutError()),
            self.assertRaises(TimeoutError),
        ):
            fetch("https://huggingface.co/", dest, "nouvelle version")
        self.assertEqual(dest.read_text(), "modèle précédent")
        self.assertFalse(dest.with_suffix(".part").exists())

    def test_consentement(self):
        for arg in [
            ["--extrait", "0"],
            ["--reference", "x.wav"],
            ["--voix", "P1=@3,5"],
            ["--extrait", "2", "--reference", "x.wav", "--accord"],
            ["--plage", "he:30:12"],
        ]:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                options(["x.mp4", *arg])
        self.assertEqual(set(LANG), {"de", "en", "ar", "he", "ru"})
        a = options(["a", "--accord", "--voix", "P1=@0,3", "--voix", "P2=@3,3"])
        ff("-f", "lavfi", "-i", "sine=duration=7", "-ar", 16000, self.d / "audio.wav")
        references(self.d, a, [{"intervenant": "P1"}, {"intervenant": "P2"}])
        self.assertEqual(duration(self.d / "travail-voix/P2.wav"), 3)
        purge(self.d)
        self.assertFalse((self.d / "travail-voix").exists())

    def test_profils(self):
        for args in [
            ["--qualite-voix", "fidele"],
            ["--accord", "--extrait", "0", "--qualite-clonage", "inconnu"],
            ["--accord", "--voix", "P1=@2,7", "--profil-voix", "P2=studio"],
            [
                "--accord",
                "--voix",
                "P1=@2,7",
                "--profil-voix",
                "P1=studio",
                "--profil-voix",
                "P1=fidele",
            ],
        ]:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                options(["a.mp4", *args])
        a = options(
            [
                "a.mp4",
                "--voix",
                "P1=@2,7",
                "--voix",
                "P2=@10,5",
                "--accord",
                "--qualite-voix",
                "studio",
                "--profil-voix",
                "P2=fidele",
            ]
        )
        self.assertEqual(profiles(a, {"P1", "P2"}), {"P1": "studio", "P2": "fidele"})
        text = "Le train ne part pas à huit heures."
        self.assertEqual(discrepancies(text, "Le train ne part pas à 8h!"), 0)
        self.assertGreater(discrepancies(text, "Le train part à huit heures."), 0)
        self.assertGreater(discrepancies(text, "Le train ne part pas à 9 h."), 0)

    def test_choix_studio(self):
        inspector = Inspector()
        ref = self.d / "reference.wav"
        ref.write_bytes(b"ref")
        takes = {mode: self.d / (mode + ".wav") for mode in ("rapide", "fidele")}
        for mode, path in takes.items():
            path.write_bytes(mode.encode())

        class Vector(float):
            def __matmul__(self, _other):
                return float(self)

        text = "Il ne part pas."
        # La seconde prise a le timbre le plus proche, mais perd la négation.
        with (
            patch("videofr.qualite.samples", return_value=1),
            patch.object(
                inspector, "transcribe", side_effect=[text, "Il part.", text, text]
            ) as transcribe,
        ):
            scores = iter((1, 0.2, 0.8, 0.2, 0.8))
            inspector.encode = lambda _: Vector(next(scores))
            first = inspector.compare(ref, text, takes, "test")
            self.assertEqual(first["prise"], "rapide")
            self.assertEqual(inspector.compare(ref, text, takes, "test"), first)
            self.assertEqual(transcribe.call_count, 2)
            takes["fidele"].write_bytes(b"nouvelle prise")
            second = inspector.compare(ref, text, takes, "test")
            self.assertEqual(second["prise"], "fidele")
            self.assertEqual(transcribe.call_count, 4)

    def test_muet(self):
        path = self.d / "muet.mp4"
        ff("-f", "lavfi", "-i", "color=s=128x128:d=1", path)
        with self.assertRaisesRegex(ValueError, "piste audio"):
            job(options([str(path)]))
        (self.d / "blocs").mkdir()
        save(self.d / "blocs/0.json", {"lang": "de", "debut": 0, "mots": []})
        with self.assertRaisesRegex(ValueError, "parole"):
            phrases(self.d)

    def test_cache_sous_titres(self):
        d = self.d
        v = d / "démo.mkv"
        ff(
            "-f",
            "lavfi",
            "-i",
            "color=size=128x80:rate=1:duration=4",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=4",
            "-c:a",
            "flac",
            v,
        )
        row = {"start": 0, "end": 3, "src": "Guten Morgen.", "fr": "Bonjour.", "lang": "de"}
        save(d / "source.json", {"rows": [row], "alertes": []})
        save(d / "traduction.json", [row])
        with patch("videofr.export.mux", wraps=mux) as remux:
            export(v, d, 0, 0, 4)
            export(v, d, 0, 0, 4)
            self.assertEqual(remux.call_count, 1)
            (d / "sous-titre.mkv").write_bytes(b"interrompu")
            export(v, d, 0, 0, 4)
            self.assertEqual(remux.call_count, 2)
            save(d / "traduction.json", [dict(row, fr="Bien le bonjour.")])
            export(v, d, 0, 0, 4)
            self.assertEqual(remux.call_count, 3)
            self.assertIn("Bien le bonjour.", (d / "fr.srt").read_text())

    def test_cache_pistes(self):
        from videofr.separation import EXPECTED, ready
        from videofr.voix import isolate

        d = self.d
        stems = d / "htdemucs/mix"
        stems.mkdir(parents=True)
        item = {"modele": EXPECTED}
        for f in ["vocals.wav", "no_vocals.wav"]:
            (stems / f).write_bytes(b"controle")
            item[f] = digest(stems / f)
        save(stems / "ok.json", item)
        with patch("videofr.voix.sp.run") as demucs:
            isolate(None, d, None, 1)
            demucs.assert_not_called()
        (stems / "vocals.wav").write_bytes(b"modifie")
        self.assertFalse(ready(d))

    def test_controle_piste_encodee(self):
        from unittest.mock import Mock

        from videofr.verifier_vf import check_lines, sensitive_words

        self.assertNotEqual(
            sensitive_words("au-dessous de tout"), sensitive_words("au-dessus de tout")
        )
        self.assertNotEqual(sensitive_words("ne part pas"), sensitive_words("part"))
        self.assertEqual(
            sensitive_words("3.710.000"), sensitive_words("trois millions sept cent dix mille")
        )

        movie = self.d / "double.mkv"
        ff("-f", "lavfi", "-i", "sine=duration=2", "-c:a", "aac", movie)
        rows = [{"fr": "Une première phrase."}, {"fr": "Fin de la phrase."}]
        audit = [{"segment": 1, "debut": 0, "fin": 1}, {"segment": 2, "debut": 1, "fin": 2}]
        model = Mock()
        model.transcribe.side_effect = [([SimpleNamespace(text=rows[0]["fr"])], None), ([], None)]
        check_lines(self.d, model, rows, audit, 0, digest(movie))
        review = read(self.d / "relecture-vf.json")
        self.assertEqual(len(review["repliques"]), 2)
        self.assertEqual(review["sha256"], digest(movie))
        self.assertTrue(review["repliques"][1]["prioritaire"])
        self.assertFalse(review["repliques"][0]["ecart"])
        self.assertIn("prioritaire · 2", (self.d / "relecture-vf.txt").read_text())

    def test_montage_pauses_et_limites(self):
        from videofr.voix import RATE, shorten_pauses, time_slot

        # Conserver les deux syllabes à l'échantillon près, y compris les consonnes finales.
        syllable = b"\x00\x10" * (RATE // 2)
        sound = syllable + bytes(RATE * 4) + syllable
        compact = shorten_pauses(sound, 2 * RATE)
        self.assertEqual(compact, syllable + bytes(RATE * 2) + syllable)
        self.assertEqual(shorten_pauses(syllable * 4, RATE), syllable * 4)
        lane = [(0, {"start": 0, "end": 2}), (1, {"start": 2, "end": 4})]
        lengths = [3 * RATE, RATE]
        start, stop = time_slot(lane, lengths, 0, 0, 4 * RATE)
        self.assertEqual(start, 0)
        self.assertGreater(stop, 2 * RATE)
        next_start, next_end = time_slot(lane, lengths, 1, stop, 4 * RATE)
        self.assertEqual(next_start, stop)
        self.assertGreaterEqual(next_end - next_start, RATE)
        self.assertEqual(time_slot(lane, [RATE * 3, RATE * 2], 0, 0, 4 * RATE), (0, 2 * RATE))

    def test_pause_faible_protegee_par_la_parole(self):
        from videofr.voix import RATE, shorten_pauses

        loud = b"\x00\x10" * (RATE // 2)
        low = b"\x00\x02" * (2 * RATE)
        sound = loud + low + loud
        intervals = [{"start": 0, "end": 48000}]
        vad = SimpleNamespace(
            VadOptions=lambda **kwargs: kwargs,
            get_speech_timestamps=lambda *args: intervals,
        )
        with patch.dict(sys.modules, {"faster_whisper.vad": vad}):
            self.assertEqual(shorten_pauses(sound, 2 * RATE, detect=True), sound)
            intervals.clear()
            self.assertEqual(shorten_pauses(sound, 2 * RATE, detect=True), sound)
            intervals.extend([{"start": 0, "end": 8000}, {"start": 40000, "end": 48000}])
            shorter = shorten_pauses(sound, 2 * RATE, detect=True)
            self.assertLess(len(shorter), len(sound))
            self.assertTrue(shorter.startswith(loud) and shorter.endswith(loud))

    def test_reprise_de_parole_a_5_min_35(self):
        """Même fenêtre et même durée de prise que la réplique 36, sur un son synthétique."""
        import numpy as np

        from videofr.dialogue import RATE, Alignment, boundaries

        sound = (12000 * np.sin(2 * np.pi * 220 * np.arange(round(6.88 * RATE)) / RATE)).astype(
            "<i2"
        )
        words = [
            SimpleNamespace(word="rester", probability=0.97),
            SimpleNamespace(word="dans", start=4.30, probability=0.96),
        ]
        self.assertEqual(boundaries(sound.tobytes(), words), [])
        sound[round(4.31 * RATE) : round(4.35 * RATE)] = 0
        data = sound.tobytes()
        points = boundaries(data, words)
        self.assertEqual(len(points), 1)
        words[0].probability = 0.3
        self.assertEqual(boundaries(data, words), [])
        windows = [(0.57, 1.63), (2.08, 5.34), (7.52, 9.15), (9.6, 10.48)]
        periods = [(round(a * RATE), round(b * RATE)) for a, b in windows]
        row = {"start": 327.1, "end": 337.58, "fr": "Nous allons rester dans cette salle."}
        align = Alignment()
        details = {}
        with (
            patch.object(align, "speech", return_value=periods),
            patch.object(align, "marks", return_value=points),
        ):
            start, result, speed = align.place(
                self.d / "son.wav", data, row, round(327.1 * RATE), round(338.15 * RATE), details
            )
        self.assertAlmostEqual(start / RATE, 327.6, delta=0.03)
        self.assertTrue(0.81 <= speed < 1)
        self.assertGreater(details["pauses_ajoutees_s"], 1.7)
        out = np.frombuffer(result, dtype="<i2")
        self.assertTrue(337.45 < (start + len(out)) / RATE <= row["end"])
        for sec, active in ((332, True), (333.8, False), (335, True), (337.2, True)):
            k = round(sec * RATE) - start
            self.assertEqual(np.abs(out[k : k + RATE // 10]).max() > 5000, active)

    def test_calage_limite_a_la_place_libre(self):
        from videofr.dialogue import RATE, Alignment, slow_down, spread

        align = Alignment()
        sound = b"\x00\x10" * (2 * RATE)
        row = {"start": 0, "end": 6, "fr": "Nous sommes là."}
        with patch.object(align, "marks") as marks:
            start, result, _ = align.place(self.d / "a.wav", sound, row, 0, round(2.4 * RATE), {})
            self.assertLessEqual(start + len(result) // 2, 2.4 * RATE)
            self.assertGreaterEqual(len(result), len(sound))
            row["fr"] = "Oui."
            self.assertEqual(
                align.place(self.d / "a.wav", sound, row, 0, 6 * RATE, {}), (0, sound, 1.0)
            )
            marks.assert_not_called()
        with patch("videofr.dialogue.ff", return_value=sound * 2):
            self.assertEqual(slow_down(sound, 3 * RATE), (sound, 1.0))
        # Ne pas multiplier les pauses au même endroit ou au milieu d'un mot.
        points = [(RATE, True), (RATE + 120, True), (2 * RATE, False)]
        self.assertEqual(len(spread(points, [], 3 * RATE, 6 * RATE)), 1)

    def test_attenuer_le_souffle_sans_couper_les_syllabes(self):
        import numpy as np

        from videofr.dialogue import RATE, soften_room

        sound = np.full(2 * RATE + 13, 220, dtype="<i2")
        sound[: RATE // 2] = 9000
        sound[-RATE // 2 :] = -9000
        out = np.frombuffer(soften_room(sound.tobytes()), dtype="<i2")
        self.assertEqual(len(out), len(sound))
        self.assertLess(out[RATE], 60)
        self.assertTrue(np.array_equal(out[: round(0.56 * RATE)], sound[: round(0.56 * RATE)]))
        self.assertTrue(np.array_equal(out[-round(0.53 * RATE) :], sound[-round(0.53 * RATE) :]))
        # Une prise faible et régulière n'est pas assimilée à du souffle.
        quiet = b"\x32\x00" * RATE
        self.assertEqual(soften_room(quiet), quiet)

    def test_reprise_apres_mixage(self):
        from videofr.voix import dub

        d = self.d
        video = d / "Test audiovisuel.mkv"
        ff(
            "-f",
            "lavfi",
            "-i",
            "color=size=128x80:rate=1:duration=5",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=5",
            "-c:a",
            "flac",
            video,
        )
        rows = [{"start": 0.2, "end": 2, "lang": "de", "fr": "Bonjour.", "src": "Guten Morgen."}]
        save(d / "traduction.json", rows)
        subtitles(rows, "fr", d / "fr.srt")
        (d / "clips").mkdir()
        ff("-f", "lavfi", "-i", "sine=duration=1.5", "-ar", 24000, d / "clips/ton.wav")
        save(d / "voix.json", ["ton.wav"])
        args = options([str(video), "--doubler"])
        with (
            patch("videofr.voix.synth", return_value=[{"repris": True}]),
            patch("videofr.voix.mix", wraps=mix) as process,
        ):
            with (
                patch("videofr.voix.mux", side_effect=KeyboardInterrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                dub(video, d, args, 5, 1)
            self.assertFalse((d / "double.mkv").exists())
            self.assertTrue((d / "mixage.json").is_file())
            with patch("videofr.voix.mux", wraps=mux) as remux:
                dub(video, d, args, 5, 1)
                self.assertEqual(read(d / "rendu.json")["reprises_voix"], [1])
                self.assertIn("Segment 1 repris", (d / "controle-voix.txt").read_text())
                dub(video, d, args, 5, 1)
                self.assertEqual(remux.call_count, 1)
                (d / "double.mkv").write_bytes(b"corrompu")
                dub(video, d, args, 5, 1)
                self.assertEqual(remux.call_count, 2)
                self.assertEqual(process.call_count, 1)
                rows[0]["start"] = 0.4
                save(d / "traduction.json", rows)
                subtitles(rows, "fr", d / "fr.srt")
                dub(video, d, args, 5, 1)
                self.assertEqual(process.call_count, 2)
                self.assertEqual(remux.call_count, 3)
            # Un ajustement impossible indique le bon segment et protège le dernier MKV.
            previous = digest(d / "double.mkv")
            rows[0].update(start=4.8, end=5)
            save(d / "traduction.json", rows)
            save(d / "reprise-voix.json", {"segments": []})
            ff("-f", "lavfi", "-i", "sine=duration=5", "-ar", 24000, d / "clips/ton.wav")
            with self.assertRaisesRegex(ValueError, "Segment 1"):
                dub(video, d, args, 5, 1)
            self.assertEqual(read(d / "reprise-voix.json")["segments"], [1])
            self.assertEqual(digest(d / "double.mkv"), previous)

    def test_mux_preroulage_aac(self):
        # Le MP4 commence à 0, mais son premier paquet AAC précède la première image.
        video = self.d / "préroulage.mp4"
        ff(
            "-f",
            "lavfi",
            "-i",
            "color=s=128x80:r=30:d=4",
            "-itsoffset",
            "-0.12",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono:d=4.12",
            "-c:v",
            "mpeg4",
            "-bf",
            2,
            "-c:a",
            "aac",
            video,
        )
        subtitles([{"start": 0.5, "end": 1.5, "fr": "Bonjour."}], "fr", self.d / "fr.srt")
        mux(video, self.d, False, 0, 0)
        out = read(self.d / "ffprobe.json")
        self.assertLess(out["decalage_av_source_s"], -0.1)
        self.assertLess(abs(out["variation_av_s"]), 0.001)
        self.assertGreater(out["origine_montage_s"], 0.1)
        sub = probe(
            self.d / "sous-titre.mkv", "-select_streams", "s:0", "-show_entries", "packet=pts_time"
        )
        self.assertAlmostEqual(
            float(sub["packets"][0]["pts_time"]), 0.5 + out["origine_montage_s"], places=3
        )
        # Cette fois seule la VO est décalée, bien que ses octets soient inchangés.
        shifted = self.d / "désynchronisé.mkv"
        ff(
            "-i",
            video,
            "-itsoffset",
            "0.20",
            "-i",
            video,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c",
            "copy",
            shifted,
        )
        with self.assertRaisesRegex(ValueError, "plus de 100 ms"):
            verify_sync(video, probe(video), shifted, probe(shifted), 0, False)

    def test_horodatages_absents_et_seuil(self):
        stream = {"index": 0, "start_time": "0.4"}
        with patch(
            "videofr.export.probe",
            side_effect=[{"packets": [{"pts_time": "0.1"}]}, {"packets": [{}]}],
        ):
            self.assertEqual(copied_starts("a", stream, "b", stream), (0.4, 0.4))
        with patch("videofr.export.probe", return_value={"packets": []}):
            with self.assertRaisesRegex(ValueError, "Horodatage manquant"):
                copied_starts("a", stream, "b", {"index": 0})

        def metadata():
            return {"format": {}, "streams": [{"codec_type": c} for c in ("video", "audio")]}

        for change in (-0.100001, -0.100, 0.100, 0.100001):
            with (
                self.subTest(change=change),
                patch("videofr.export.copied_starts", side_effect=[(0, 0.12), (-0.12, change)]),
            ):
                if abs(change) > 0.1:
                    with self.assertRaisesRegex(ValueError, "plus de 100 ms"):
                        verify_sync("a", metadata(), "b", metadata(), 0, False)
                else:
                    verify_sync("a", metadata(), "b", metadata(), 0, False)

    def test_mux_mix(self):
        d = self.d
        v = d / "vidéo [test].mp4"
        ff(
            "-f",
            "lavfi",
            "-i",
            "color=s=128x128:d=5",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=5",
            "-itsoffset",
            "0.4",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1100:duration=4.6",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            v,
        )
        original = digest(v)
        extract(v, d / "audio.wav", 1, 0)
        with wave.open(str(d / "audio.wav")) as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels()), (16000, 1))
            self.assertFalse(any(wav.readframes(5000)))
        params = options(
            [str(v), "--piste", "1", "--accord", "--extrait", "0.1", "--duree-extrait", "3"]
        )
        regions = {}
        ref = references(d, params, [{"intervenant": "P1"}], v, 5, regions=regions)["P1"]
        self.assertEqual(regions, {"P1": [0.1, 3.0]})
        with wave.open(str(ref)) as wav:
            self.assertEqual((wav.getframerate(), wav.getnframes()), (24000, 72000))
            self.assertFalse(any(wav.readframes(6000)))
            self.assertTrue(any(wav.readframes(4000)))
        rows = [
            {"start": 0.3, "end": 1.5, "fr": "Bonjour", "intervenant": "P1"},
            {"start": 0.7, "end": 2.2, "fr": "Ça va ?", "intervenant": "P2"},
            {"start": 1.6, "end": 3.9, "fr": "Oui.", "intervenant": "P1"},
        ]
        subtitles(rows, "fr", d / "fr.srt")
        (d / "clips").mkdir()
        ff("-f", "lavfi", "-i", "sine=duration=1.6", "-ar", 24000, d / "clips/son.wav")
        save(d / "voix.json", ["son.wav"] * 3)
        render(d, rows, 5)
        self.assertEqual(len(list((d / "pistes").glob("*.wav"))), 2)
        with wave.open(str(d / "pistes/P1-1.wav")) as w:
            self.assertEqual(w.getnframes(), 120000)
        mix(d, False)
        self.assertAlmostEqual(duration(d / "fr.wav"), 5, places=2)
        for dub in [False, True]:
            mux(v, d, dub, 0, 1)
            report = read(d / ("ffprobe-double.json" if dub else "ffprobe.json"))
            self.assertLess(abs(report["variation_av_s"]), 0.001)
            self.assertGreater(report["decalage_av_s"], 0.30)
            out = d / ("double.mkv" if dub else "sous-titre.mkv")
            info = probe(out)
            audio = streams(info, "audio")
            self.assertEqual(len(audio), 2 + dub)
            self.assertTrue(audio[0 if dub else 1]["disposition"]["default"])
            self.assertEqual(streams(info, "subtitle")[0]["tags"]["language"], "fra")
            if dub:
                self.assertIn("VF IA", audio[0]["tags"]["title"])
                self.assertEqual(audio[0]["tags"]["language"], "fra")
                self.assertFalse(streams(info, "subtitle")[0]["disposition"]["default"])
        self.assertEqual(digest(v), original)
        (d / "htdemucs/mix").mkdir(parents=True)
        ff("-i", v, "-vn", d / "htdemucs/mix/no_vocals.wav")
        render(d, rows, 5)
        mix(d, True)
        mux(v, d, True, 5, 1, True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
