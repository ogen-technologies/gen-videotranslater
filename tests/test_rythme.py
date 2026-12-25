"""Synchronisation de la parole, découpage et montage sans poids ni données personnelles."""

import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from videofr import dialogue, rythme
from videofr.atelier import read, save
from videofr.texte import phrases, validate
from videofr.video import purge
from videofr.voix import RATE, delay_budget, time_slot


class TestSpeech(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_raccord_et_bloc_final(self):
        # Une zone d'activité traverse le raccord du détecteur à la seconde 64.
        rate = rythme.RATE
        pcm = np.zeros(65 * rate, dtype="<i2")
        pcm[63 * rate : 64 * rate + rate // 4] = 100
        pcm[-rate // 4 :] = 100
        sizes = []

        def detector(data):
            sizes.append(len(data))
            edges = np.flatnonzero(np.diff(data != 0, prepend=False, append=False))
            return [{"start": a, "end": b} for a, b in edges.reshape(-1, 2)]

        audio = io.BytesIO(pcm.tobytes())
        spans = rythme.detect(lambda n: audio.read(2 * n), detector)
        self.assertEqual(spans, [[63000, 64250], [64750, 65000]])
        self.assertLessEqual(max(sizes), rythme.BLOCK + 2 * rythme.CONTEXT)
        pulse = rythme.Speech(spans)
        self.assertEqual(pulse.within(64.25, 64.75), [])
        self.assertEqual(pulse.within(63.9, 64.9), [(63, 64.25), (64.75, 65)])
        with self.assertRaises(ValueError):
            rythme.Speech([[30, 80], [60, 200]])

    def test_cache_par_media_piste_duree_et_source(self):
        manifest = {"media_sha256": "a", "parametres": {"piste": 2, "essai": 90}}
        modules = {
            "onnxruntime": SimpleNamespace(disable_telemetry_events=lambda: None),
            "faster_whisper.vad": SimpleNamespace(
                VadOptions=lambda **kwargs: kwargs, get_speech_timestamps=Mock()
            ),
        }

        def analyse(**kwargs):
            return rythme.analyse(self.folder, manifest, video="vidéo", **kwargs)

        with (
            patch.dict(sys.modules, modules),
            patch.object(rythme, "version", return_value="1.2.1"),
            patch.object(rythme, "scan", return_value=[[10, 500], [1500, 1950]]) as scan,
        ):
            analyse(wav=self.folder / "audio.wav")
            self.assertEqual(analyse().within(0, 1), [(0.01, 0.5)])
            self.assertEqual(scan.call_count, 1)
            cache = self.folder / "rythme.json"
            record = read(cache)
            self.assertEqual(set(record), {"cle", "empreinte", "parole_ms"})
            record["parole_ms"][0][1] = 202
            save(cache, record)
            self.assertEqual(analyse().within(0, 1), [(0.01, 0.5)])
            manifest["parametres"]["piste"] = 1
            analyse()
            self.assertEqual(scan.call_args.kwargs["track"], 1)
            manifest["parametres"]["essai"] = 10
            analyse()
            self.assertEqual(scan.call_args.kwargs["limit"], 10)
            manifest["media_sha256"] = "b"
            analyse()
            self.assertEqual(scan.call_count, 5)
            for identity in ("empreinte A", "empreinte A", "empreinte B"):
                analyse(vocals="voix.wav", vocals_sha=identity)
            self.assertEqual(scan.call_count, 7)
            self.assertEqual(scan.call_args.kwargs["track"], 0)
            manifest["parametres"]["sans_vad"] = True
            self.assertIsNone(analyse())
            self.assertEqual(scan.call_count, 7)
            purge(self.folder)
            self.assertFalse(any(self.folder.glob("rythme*.json")))
            manifest["parametres"]["sans_vad"] = False
            scan.side_effect = ValueError("inaccessible")
            self.assertIsNone(analyse())
            self.assertFalse(cache.exists())

    def test_decoupage_sur_pause_confirmee_uniquement(self):
        folder = self.folder / "blocs"
        folder.mkdir()
        tokens = "When we arrived at the station, the train was there.".split()
        words = [
            {"text": " " + text, "start": i * 0.5, "end": (i + 1) * 0.5, "proba": 0.95}
            for i, text in enumerate(tokens)
        ]
        # Les horodatages contigus de deux mots couvrent le silence 2,6–3,4.
        save(folder / "00000000.json", {"lang": "en", "debut": 0, "mots": words})
        original = phrases(self.folder)
        self.assertEqual(len(original["rows"]), 1)
        for spans in ([], [[0, 5000]], [[0, 2950], [3050, 5000]]):
            self.assertEqual(phrases(self.folder, speech=rythme.Speech(spans)), original)
        result = phrases(self.folder, speech=rythme.Speech([[0, 2600], [3400, 5000]]))
        self.assertEqual(result["mots"], original["mots"])
        self.assertEqual(len(result["rows"]), 2)
        validate(result["rows"], 5, translated=False)
        self.assertEqual(" ".join(row["src"] for row in result["rows"]), " ".join(tokens))
        self.assertGreater(result["rows"][1]["start"] - result["rows"][0]["end"], 0.6)
        self.assertEqual(phrases(self.folder), original)

    def test_jonction_dans_un_silence_reel(self):
        voice = bytes((0, 18)) * RATE
        samples = voice + bytes(2 * RATE // 5) + voice
        plan = dialogue.Alignment(rythme.Speech([[0, 1000], [2000, 3000]]))
        details = {}
        row = {"start": 0, "end": 3, "fr": "Une première idée, puis la suite."}
        with patch.object(plan, "marks", side_effect=AssertionError):
            start, data, speed = plan.place(
                self.folder / "prise.wav", samples, row, 0, 3 * RATE, details
            )
        self.assertEqual(details["jonction"], "silence")
        self.assertEqual(details["pauses_ajoutees"], 1)
        self.assertTrue(data.startswith(voice) and data.endswith(voice))
        self.assertLessEqual(start + len(data) // 2, 3 * RATE)
        self.assertEqual(speed, 1.0)
        self.assertFalse(dialogue.quiet_points(voice * 3))
        self.assertEqual(
            dialogue.match_pauses([(RATE, RATE)], [(RATE, 2 * RATE)], 3 * RATE, 4 * RATE), []
        )

    def test_aucun_raccord_sans_creux_fiable(self):
        voice = bytes((0, 18)) * RATE * 3
        row = {"start": 0, "end": 6, "fr": "Une phrase continue."}
        plan = dialogue.Alignment(rythme.Speech([[0, 2500], [3400, 6000]]))
        with (
            patch.object(plan, "marks", return_value=[]),
            patch.object(dialogue, "slow_down", return_value=(voice, 1.0)),
        ):
            details = {}
            _, data, _ = plan.place(self.folder / "x.wav", voice, row, 0, 6 * RATE, details)
        self.assertEqual(data, voice)
        self.assertNotIn("pauses_ajoutees", details)
        self.assertIn("fin_en_avance_s", details)
        plan.source = rythme.Speech([[0, 6000]])
        with patch.object(plan, "marks", side_effect=AssertionError):
            plan.place(self.folder / "x.wav", voice, row, 0, 6 * RATE, {})

    def test_pauses_multiples_dans_la_limite_du_temps_disponible(self):
        gaps = [(RATE, 2 * RATE), (3 * RATE, 4 * RATE)]
        points = [(2 * RATE, 0), (RATE, 0), (RATE + RATE // 4, 0)]
        pauses = dialogue.match_pauses(points, gaps, 3 * RATE, 5 * RATE)
        self.assertEqual([pos for pos, _ in pauses], [RATE, 2 * RATE])
        self.assertLessEqual(sum(n for _, n in pauses), 2 * RATE - round(0.05 * RATE))
        self.assertEqual(dialogue.match_pauses(points, gaps, 5 * RATE, 5 * RATE), [])
        # La première pause de la prise est déjà assez longue.
        points = [(RATE, RATE), (2 * RATE, 0)]
        pauses = dialogue.match_pauses(points, gaps, 3 * RATE, 5 * RATE)
        self.assertEqual([pos for pos, _ in pauses], [2 * RATE])

    def test_preserver_le_silence_apres_la_derniere_parole(self):
        plan = dialogue.Alignment(rythme.Speech([[10000, 12000], [16000, 17000]]))
        row = {"start": 10, "end": 15, "fr": "Une phrase avec du silence à la fin."}
        data = bytes((0, 18)) * (2 * RATE)
        flags = {}
        with patch.object(plan, "marks", side_effect=AssertionError):
            start, result, speed = plan.place(
                self.folder / "prise.wav", data, row, 10 * RATE, 15 * RATE, flags
            )
        self.assertEqual((start, result, speed), (10 * RATE, data, 1.0))
        self.assertNotIn("fin_en_avance_s", flags)
        self.assertNotIn("pauses_ajoutees", flags)

    def test_planning_repartit_le_retard_sur_trois_prises(self):
        lane = [(i, {"start": i * 2, "end": i * 2 + 2}) for i in range(3)]
        sizes = [3 * RATE, 2 * RATE, RATE]
        reserve = delay_budget(lane, sizes, 6 * RATE)
        pos = 0
        for j, size in enumerate(sizes):
            start, stop = time_slot(lane, sizes, j, pos, 6 * RATE, reserve=reserve)
            self.assertGreaterEqual(start, pos)
            self.assertLessEqual(stop, 6 * RATE)
            self.assertLessEqual(size / (stop - start), 1.221 if j == 0 else 1)
            pos = start + min(size, stop - start)
        self.assertLessEqual(pos, 6 * RATE)
