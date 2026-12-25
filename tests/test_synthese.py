"""Reprise de la synthèse sans poids, GPU ni voix enregistrée."""

import contextlib
import io
import json
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from videofr import raccord, synthese
from videofr.ai_center import (
    FRAME,
    RATE,
    IncompleteSpeech,
    Qwen,
    RunawaySpeech,
    checked_take,
    divide_phrase,
    token_budget,
)
from videofr.atelier import digest, read, save
from videofr.qualite import Inspector, check_content


def signal_test(seconds=1):
    return np.sin(np.arange(int(seconds * RATE), dtype="float32") * 0.1) / 4


class TestPrises(unittest.TestCase):
    def test_creux_rapide_seulement_entre_deux_sons_et_avec_alignement(self):
        frame = RATE // 100
        audio = np.full(RATE, 0.2, dtype="float32")
        audio[: 7 * frame] = 0.01
        audio[20 * frame : 25 * frame] = 0.072
        self.assertIsNone(raccord.boundary(audio, 0.18))
        start, stop = raccord.boundary(audio, 0.18, linked=True)
        self.assertLess(start, 7 * frame)
        self.assertEqual(stop, round(RATE * 0.225))
        audio[25 * frame :] = 0.072
        self.assertIsNone(raccord.boundary(audio, 0.18, linked=True))
        self.assertIsNone(raccord.boundary(signal_test(), 0.18, linked=True))

    def test_premier_mot_confirme_par_le_suivant(self):
        inspector = Mock()
        first = SimpleNamespace(word="On", start=0, end=0.24, probability=0.583)
        following = SimpleNamespace(word=" dit", start=0.24, end=0.4, probability=0.98)
        inspector.asr.transcribe.return_value = ([SimpleNamespace(words=[first, following])], None)
        signal = signal_test()
        signal[: int(RATE * 0.08)] = 0
        signal[int(RATE * 0.25) : int(RATE * 0.32)] = 0
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("videofr.raccord.samples", return_value=signal),
        ):
            path = Path(tmp) / "origine.wav"
            synthese.write_clip(path, signal)
            audio, region = raccord.extract_word(inspector, path, "on")
            self.assertTrue(np.any(audio))
            self.assertLessEqual(region["debut"], 0.08)
            self.assertTrue(0.25 < region["fin"] < 0.32)
            self.assertIsNone(raccord.extract_word(inspector, path, "non"))
            following.start = 0.7
            self.assertIsNone(raccord.extract_word(inspector, path, "on"))
            following.start, following.probability = 0.24, 0.66
            self.assertIsNone(raccord.extract_word(inspector, path, "on"))
            first.probability, following.probability = 0.32, 0.99
            self.assertIsNone(raccord.extract_word(inspector, path, "on"))

    def test_contexte_ne_garde_que_le_mot(self):
        inspector = Mock()
        tokens = [
            SimpleNamespace(word=t, start=a, end=b, probability=0.98)
            for t, a, b in [("Merci", 0, 0.42), ("puis", 0.85, 1.05), ("nous", 1.05, 1.35)]
        ]
        inspector.asr.transcribe.return_value = ([SimpleNamespace(words=tokens)], None)
        signal = signal_test(1.6)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("videofr.raccord.samples", return_value=signal),
        ):
            path = Path(tmp) / "appui.wav"
            synthese.write_clip(path, signal)
            self.assertIsNone(raccord.extract_prefix(inspector, path, "merci"))
            signal[int(RATE * 0.43) : int(RATE * 0.82)] = 0
            synthese.write_clip(path, signal)
            part = raccord.extract_prefix(inspector, path, "merci")
            self.assertTrue(0.43 < len(part) / RATE < 0.82)
            self.assertTrue(np.any(part))
            tokens[1].word = "pour"
            self.assertIsNone(raccord.extract_prefix(inspector, path, "merci"))

    def test_frontiere_mot_isole(self):
        self.assertTrue(raccord.starts_with("On arrive.", raccord.word("ont")))
        for token in ("ne pas", "10", "d'or", "-on", ""):
            self.assertIsNone(raccord.word(token))
        self.assertIsNone(raccord.boundary(signal_test(), 0.32))
        self.assertIsNone(raccord.boundary(np.zeros(RATE), 0.32))
        sample = np.zeros(RATE, dtype="float32")
        sample[2400:7200] = signal_test(0.2)
        sample[10200:] = signal_test()[10200:]
        start, stop = raccord.boundary(sample, 0.3)
        self.assertLess(start, 2400)
        self.assertGreater(stop, 7200)
        self.assertLess(stop, 10200)

    def test_phrase_courte_plafond(self):
        q = Qwen.__new__(Qwen)
        path = Path("test.wav")
        prompt = SimpleNamespace(ref_spk_emb=object(), ref_codes=object())
        q.prompts = {path: prompt}
        q.split = lambda text, limit: [text]
        q.model = Mock()
        limit = token_budget("Regardez!")
        self.assertLess(limit, 90)
        q.model.synthesize.side_effect = [(np.ones(FRAME * limit), RATE), (signal_test(0.75), RATE)]
        job = (2, "principal.wav", "Regardez !", str(path), "fidele")
        data = {
            "alternatives": {"principal.wav": "secours.wav"},
            "transcripts": {str(path): "Guten Tag"},
            "rescue": False,
            "timbre": [],
        }
        audio, actual = synthese.generate_take(q, job, data)
        self.assertEqual(actual, "secours.wav")
        self.assertEqual(len(audio), 18000)
        direct, retry = [call.kwargs for call in q.model.synthesize.call_args_list]
        self.assertEqual(direct["text"], retry["text"])
        self.assertIs(direct["ref_spk_emb"], retry["ref_spk_emb"])
        self.assertIn("ref_codes", direct)
        self.assertNotIn("ref_codes", retry)
        self.assertNotIn("ref_text", retry)
        self.assertEqual(direct["max_new_tokens"], retry["max_new_tokens"])

    def test_verification_des_mots(self):
        self.assertEqual(check_content("Regardez !", "Regardez."), {"valide": True, "ecart": False})
        self.assertFalse(check_content("Regardez !", "")["valide"])
        self.assertFalse(check_content("Regardez !", "Regardez " * 8)["valide"])
        self.assertFalse(
            check_content("Le train arrive à Berlin.", "Ceci est une autre phrase.")["valide"]
        )
        self.assertTrue(check_content("Le train part en 1933.", "Le train part en 1943.")["ecart"])
        self.assertTrue(check_content("Le train ne part pas.", "Le train part.")["ecart"])

    def test_verdict_local(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "essai.wav"
            path.write_bytes(b"test")
            inspector = Inspector()
            with (
                patch("videofr.qualite.samples", return_value=[0]),
                patch.object(inspector, "transcribe", return_value="Regardez.") as listen,
            ):
                self.assertTrue(inspector.review("Regardez !", path, "v1")["valide"])
                self.assertTrue(inspector.review("Regardez !", path, "v1")["valide"])
                self.assertEqual(listen.call_count, 1)
                self.assertNotIn("Regardez", path.with_suffix(".parole.json").read_text())
                path.write_bytes(b"nouveau")
                inspector.review("Regardez !", path, "v1")
                inspector.review("Regardez !", path, "v2")
                self.assertEqual(listen.call_count, 3)

    def test_phrase(self):
        phrase = (
            "Pour les téléspectateurs qui veulent suivre dans leur propre langue, "
            "YouTube propose une fonctionnalité de traducteur automatique."
        )
        a, b = divide_phrase(phrase)
        self.assertEqual(a + " " + b, phrase)
        self.assertTrue(a.endswith(",") and b.startswith("YouTube"))
        for short in ["Ne partez pas.", "À 16 h 30.", "Saint-Étienne"]:
            self.assertEqual(divide_phrase(short), [short])

    def test_refus(self):
        for take, reason in [
            (np.zeros(RATE), "silencieux"),
            (np.array([np.nan]), "non fini"),
            (np.ones(FRAME * 89), "jetons"),
            (np.ones(80), "brève"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(IncompleteSpeech, reason):
                checked_take(take, RATE, 90, "Bonjour.")

    def test_redécoupe(self):
        q = Qwen.__new__(Qwen)
        ref = Path("synthetique.wav")
        prompt = SimpleNamespace(ref_spk_emb=object(), ref_codes=object())
        q.prompts = {ref: prompt}
        q.split = lambda text, limit: [text]
        q.model = Mock()
        good = (signal_test(1.2), RATE)
        bad = (np.zeros(RATE), RATE)
        q.model.synthesize.side_effect = [bad, bad, good, good]
        phrase = "Le train ne passe pas à huit heures, il part à neuf heures."
        audio = q.render(ref, phrase, "Guten Tag", segment=16)
        self.assertTrue(q.recovered)
        self.assertEqual(len(audio), len(good[0]) * 2)
        attempts = [call.kwargs for call in q.model.synthesize.call_args_list]
        self.assertEqual(len(attempts), 4)
        self.assertEqual(
            [x["text"] for x in attempts[2:]],
            ["Le train ne passe pas à huit heures.", "il part à neuf heures."],
        )
        for call in attempts:
            self.assertIs(call["ref_spk_emb"], prompt.ref_spk_emb)
            self.assertIs(call["ref_codes"], prompt.ref_codes)
            self.assertEqual(call["ref_text"], "Guten Tag")
            self.assertEqual(call["lang"], "french")
        # Pour une phrase longue rejetée, passer aux fragments dès le premier refus.
        q.model.reset_mock()
        good = (signal_test(2.5), RATE)
        q.model.synthesize.side_effect = [bad, good, good]
        phrase = "Le train qui part de la gare de Berlin traverse la campagne et ne reviendra à la gare que demain soir."
        q.render(ref, phrase, "Guten Tag", segment=17)
        self.assertEqual(q.model.synthesize.call_count, 3)
        self.assertEqual(
            sum(call.kwargs["text"] == phrase for call in q.model.synthesize.call_args_list), 1
        )

    def test_sonde_cpu(self):
        process = subprocess.CompletedProcess(
            [],
            0,
            stderr=(
                "ggml_cuda_init: failed to initialize CUDA: no CUDA-capable device is detected\n"
                "autre diagnostic\n"
            ),
        )
        errors = io.StringIO()
        with (
            patch("videofr.synthese.sp.run", return_value=process),
            contextlib.redirect_stderr(errors),
        ):
            synthese.run_worker(Path(sys.executable), True, {}, 1)
            self.assertEqual(errors.getvalue(), "autre diagnostic\n")
            process.returncode = 1
            with self.assertRaisesRegex(ValueError, "autre diagnostic"):
                synthese.run_worker(Path(sys.executable), True, {}, 1)


class TestLot(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.d = Path(tmp)
        self.ref = self.d / "référence.wav"
        self.ref.write_bytes(b"test")
        self.rows = [{"fr": f"Ligne numéro {i}."} for i in range(1, 111)]
        self.jobs = []
        self.calls = []
        self.persistent = self.crash = False
        self.log = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(
            patch("videofr.synthese.require_clone", return_value=Path(sys.executable))
        )
        self.enterContext(patch("videofr.synthese.verify_files", return_value="test"))
        self.enterContext(patch("videofr.synthese.check_model", return_value="test"))
        self.enterContext(patch("videofr.synthese.Inspector.reference", return_value="Guten Tag"))
        self.enterContext(
            patch(
                "videofr.synthese.Inspector.review", return_value={"valide": True, "ecart": False}
            )
        )
        self.enterContext(patch("videofr.synthese.run_worker", self.run_worker))
        self.engine = self.enterContext(patch("videofr.synthese.Qwen")).return_value
        self.engine.render.side_effect = self.render

    def render(self, path, text, transcript, *, segment, rescue):
        self.assertEqual(path, self.ref)
        self.assertEqual(transcript, "Guten Tag")
        self.calls.append((segment, rescue))
        self.engine.recovered = rescue
        if segment == 16 and (not rescue or self.persistent):
            raise IncompleteSpeech("signal silencieux")
        return signal_test(0.2)

    def run_worker(self, exe, custom, params, fd):
        self.assertTrue(custom)
        self.jobs.append([job[0] for job in params["jobs"]])
        crash = self.crash
        if crash:
            self.crash = False
            params = dict(params, jobs=params["jobs"][:15])
        with patch.object(sys, "stdin", io.StringIO(json.dumps(params))):
            result = synthese.worker(custom)
        return -signal.SIGSEGV if crash else result

    def lot(self, rows, *, strict=True):
        save(self.d / "traduction.json", rows)
        return synthese.synth(self.d, {"P1": self.ref}, 1, profiles={"P1": "fidele"}, strict=strict)

    def test_110_et_reprise(self):
        self.lot(self.rows[:15])
        clips = self.d / "clips"
        initial = {p: (p.stat().st_mtime_ns, digest(p)) for p in clips.glob("*.wav")}
        report = self.lot(self.rows)
        self.assertEqual(self.jobs[1:], [list(range(16, 111)), [16]])
        self.assertEqual(self.calls[-2:], [(110, False), (16, True)])
        self.assertIn("Voix 15 / 110 (15 en cache, 95 à générer)", self.log.getvalue())
        self.assertIn("Voix 110 / 110", self.log.getvalue())
        self.assertTrue(report[15]["repris"])
        self.assertEqual(len(read(self.d / "voix.json")), 110)
        self.assertEqual(self.lot(self.rows), report)
        self.assertEqual(len(self.jobs), 3)
        for p, stamp in initial.items():
            self.assertEqual((p.stat().st_mtime_ns, digest(p)), stamp)
        self.rows[51]["oral"] = "Une seule modification."
        self.lot(self.rows)
        self.assertEqual(self.jobs[3:], [[52]])

    def test_persistant(self):
        self.persistent = True
        with self.assertRaisesRegex(ValueError, "109/110"):
            self.lot(self.rows)
        incident = self.d / "reprise-voix.json"
        self.assertEqual(read(incident)["segments"], [16])
        self.assertNotIn(str(self.ref), incident.read_text())
        self.assertFalse((self.d / "voix.json").exists())
        self.persistent = False
        self.jobs.clear()
        self.lot(self.rows)
        self.assertEqual(self.jobs, [[16], [16]])
        self.assertFalse(incident.exists())

    def test_montage_cache_109_sur_110(self):
        # Le donneur est postérieur au mot manquant. Aucune nouvelle voix n'est permise.
        self.rows[86] = {"fr": "ont"}
        self.rows[91] = {"fr": "On arrive."}
        save(self.d / "traduction.json", self.rows)
        data = {"ambiance": True, "reperes_video": {"P1": [19.744, 11.185]}, "isolee": False}

        def generation(path, text, transcript, *, segment, rescue):
            self.engine.recovered = rescue
            if segment == 87:
                raise RunawaySpeech("limite de 48 jetons atteinte")
            return signal_test()

        self.engine.render.side_effect = generation
        with (
            patch("videofr.raccord.extract_word", return_value=None),
            self.assertRaisesRegex(ValueError, "109/110.*87 « ont »"),
        ):
            synthese.synth(self.d, {"P1": self.ref}, 1, profiles={"P1": "fidele"}, montage=data)
        self.assertEqual(read(self.d / "reprise-voix.json")["segments"], [87])
        batch = synthese.load_index(self.d, digest(self.d / "traduction.json"))
        self.assertNotIn(str(self.ref), str(batch))
        initial = {w: digest(w) for w in (self.d / "clips").glob("*.wav")}
        self.assertEqual(len(initial), 109)

        def assemble():
            return synthese.synth(
                self.d, {}, 1, profiles=batch["qualites"], saved_names=batch["noms"], montage=data
            )

        self.jobs.clear()
        take = (signal_test(0.25), {"mot": "On", "debut": 0.24, "fin": 0.46})
        with (
            patch("videofr.synthese.Inspector.reference", side_effect=AssertionError),
            patch("videofr.synthese.require_clone", side_effect=AssertionError),
            patch("videofr.raccord.extract_word", return_value=take) as cut,
            patch("videofr.raccord.confirm", return_value=False) as confirm,
        ):
            with self.assertRaisesRegex(ValueError, "109/110"):
                assemble()
            self.assertFalse((self.d / "voix.json").exists())
            confirm.return_value = True
            report = assemble()
            self.assertEqual(report[86]["raccord"]["origine"], 92)
            self.assertEqual(read(self.d / "reprise-voix.json")["conservees"], 110)
            self.assertEqual(len(read(self.d / "voix.json")), 110)
            cut.reset_mock()
            self.assertEqual(assemble(), report)
            cut.assert_not_called()
            self.assertFalse(self.jobs)
            self.assertTrue(all(digest(w) == h for w, h in initial.items()))
            # La suppression du donneur interdit toute reprise de la coupe seule.
            (self.d / "clips" / batch["noms"][91]).unlink()
            with self.assertRaisesRegex(ValueError, "108/110"):
                assemble()

    def test_raccord_avant_seconde_passe(self):
        def generation(path, text, transcript, *, segment, rescue):
            if segment == 1:
                raise RunawaySpeech("limite")
            self.engine.recovered = rescue
            return signal_test()

        self.engine.render.side_effect = generation
        take = (signal_test(0.25), {"mot": "Bonjour", "debut": 0.01, "fin": 0.26})
        with (
            patch("videofr.raccord.extract_word", return_value=take),
            patch("videofr.raccord.confirm", return_value=True),
        ):
            report = self.lot([{"fr": "Bonjour !"}, {"fr": "Bonjour tout le monde."}], strict=False)
        self.assertEqual(self.jobs, [[1, 2]])
        self.assertEqual(report[0]["raccord"]["origine"], 2)
        self.assertNotIn("timbre_seul", report[0])

    def test_lot_110_autre_donneur_avant_fin_de_lot(self):
        self.rows[86] = {"fr": "ont"}
        self.rows[91] = {"fr": "On arrive."}
        self.rows[94] = {"fr": "On dit que vous voulez nous séparer."}

        def generation(path, text, transcript, *, segment, rescue):
            if segment == 87:
                raise RunawaySpeech("limite de 48 jetons atteinte")
            self.engine.recovered = rescue
            return signal_test()

        def review(text, *_):
            return {"valide": True, "ecart": text == "On arrive."}

        self.engine.render.side_effect = generation
        take = (signal_test(0.27), {"mot": "On", "debut": 0.02, "fin": 0.29})
        with (
            patch("videofr.synthese.Inspector.review", side_effect=review),
            patch("videofr.raccord.extract_word", return_value=take) as cut,
            patch("videofr.raccord.confirm", return_value=True),
        ):
            reports = self.lot(self.rows, strict=False)
            self.assertTrue({87, 92, 95}.issubset(self.jobs[1]))
            self.assertEqual(sum(87 in batch for batch in self.jobs), 1)
            self.assertEqual(reports[86]["raccord"]["origine"], 95)
            self.assertEqual(cut.call_count, 1)
            self.jobs.clear()
            self.assertEqual(self.lot(self.rows, strict=False), reports)
            self.assertFalse(self.jobs)
            self.assertEqual(cut.call_count, 1)

    def test_rapide_reprise_109_sans_fidele_et_sans_nouveau_calcul(self):
        self.rows[86] = {"fr": "ont"}
        self.rows[91] = {"fr": "On arrive."}
        self.rows[94] = {"fr": "On dit que vous voulez nous séparer."}
        save(self.d / "traduction.json", self.rows)

        def generation(path, text, transcript, *, segment, rescue):
            self.assertIsNone(transcript)
            self.engine.recovered = rescue
            if segment == 87:
                raise RunawaySpeech("limite de 48 jetons atteinte")
            return signal_test()

        self.engine.render.side_effect = generation

        def produce(**kwargs):
            return synthese.synth(
                self.d,
                {} if kwargs else {"P1": self.ref},
                1,
                profiles={"P1": "rapide"},
                montage={"ambiance": True},
                **kwargs,
            )

        with (
            patch("videofr.raccord.extract_word", return_value=None),
            self.assertRaisesRegex(ValueError, "109/110.*87"),
        ):
            produce()
        index = synthese.load_index(self.d, digest(self.d / "traduction.json"))
        self.assertTrue({87, 92, 95}.issubset(self.jobs[0]))
        initial = {p: digest(p) for p in (self.d / "clips").glob("*.wav")}
        self.assertEqual(len(initial), 109)
        self.jobs.clear()
        take = (signal_test(0.25), {"mot": "On", "debut": 0.01, "fin": 0.225})
        with (
            patch(
                "videofr.synthese.Inspector.review", return_value={"valide": True, "ecart": False}
            ) as review,
            patch("videofr.synthese.Inspector.reference", side_effect=AssertionError),
            patch("videofr.raccord.extract_word", side_effect=[None, take]) as cut,
            patch("videofr.raccord.confirm", return_value=True),
            patch("videofr.synthese.require_clone", side_effect=AssertionError),
        ):
            result = produce(saved_names=index["noms"])
            self.assertEqual(len(result), 110)
            self.assertEqual(result[86]["prise"], "rapide")
            self.assertEqual(result[86]["raccord"]["origine"], 95)
            self.assertEqual(review.call_count, 2)
            self.assertEqual(produce(saved_names=index["noms"]), result)
            self.assertEqual(cut.call_count, 2)
        self.assertEqual(produce(), result)
        self.assertFalse(self.jobs)
        self.assertTrue(all(digest(p) == sha for p, sha in initial.items()))

    def test_rapide_prise_ordonnee_et_echec_general_sur_un_mot(self):
        def generation(path, text, transcript, *, segment, rescue):
            self.assertIsNone(transcript)
            if text == "Salut":
                raise RunawaySpeech("limite")
            self.engine.recovered = rescue
            return signal_test()

        self.engine.render.side_effect = generation
        save(self.d / "traduction.json", [{"fr": "Salut"}, {"fr": "Salut les amis."}])
        with (
            patch("videofr.raccord.extract_word", side_effect=AssertionError),
            patch(
                "videofr.synthese.Inspector.review", return_value={"valide": True, "ecart": True}
            ),
            patch("videofr.raccord.extract_prefix", return_value=signal_test(0.5)),
            patch("videofr.raccord.confirm", return_value=True),
        ):
            reports = synthese.synth(self.d, {"P1": self.ref}, 1, profiles={"P1": "rapide"})
            self.assertTrue(reports[0]["contexte"])
            self.assertEqual(reports[0]["prise"], "rapide")
            self.assertFalse(list((self.d / "travail-voix").rglob("*.wav")))

    def test_rapide_ne_depend_pas_de_whisper_hors_secours(self):
        def generation(path, text, transcript, *, segment, rescue):
            self.engine.recovered = False
            return signal_test()

        self.engine.render.side_effect = generation
        save(self.d / "traduction.json", self.rows[:5])
        with (
            patch("videofr.synthese.check_model", side_effect=AssertionError),
            patch("videofr.synthese.Inspector.review", side_effect=AssertionError),
        ):
            synthese.synth(self.d, {"P1": self.ref}, 1, profiles={"P1": "rapide"})
            self.assertEqual(self.jobs, [[1, 2, 3, 4, 5]])

    def test_secours_en_contexte_verifie_avant_le_reste_du_film(self):
        self.rows[0] = {"fr": "Merci"}

        def generation(path, text, transcript, *, segment, rescue):
            self.engine.recovered = rescue
            if segment == 1:
                if text == "Merci":
                    raise RunawaySpeech("limite atteinte")
                self.assertEqual(text, "Merci… puis nous continuons.")
                self.assertIsNone(transcript)
            return signal_test()

        self.engine.render.side_effect = generation
        with (
            patch("videofr.raccord.extract_prefix", return_value=signal_test(0.5)),
            patch("videofr.raccord.confirm", return_value=True),
        ):
            reports = self.lot(self.rows, strict=False)
            self.assertEqual(self.jobs[0], [2, 3, 4])
            self.assertIn(1, self.jobs[1])
            self.assertEqual(self.jobs[2:4], [[1], [1]])
            self.assertTrue(reports[0]["contexte"])
            self.assertTrue(reports[0]["timbre_seul"])
            self.assertFalse(list((self.d / "travail-voix").rglob("*.wav")))
            self.jobs.clear()
            self.assertEqual(self.lot(self.rows, strict=False), reports)
            self.assertFalse(self.jobs)

    def test_appui_non_confirme_jamais_monte(self):
        def generation(path, text, transcript, *, segment, rescue):
            self.engine.recovered = rescue
            if text == "Merci":
                raise RunawaySpeech("limite atteinte")
            return signal_test()

        self.engine.render.side_effect = generation
        with (
            patch("videofr.raccord.extract_prefix", return_value=signal_test(0.5)),
            patch("videofr.raccord.confirm", return_value=False),
            self.assertRaisesRegex(ValueError, "0/1"),
        ):
            self.lot([{"fr": "Merci"}], strict=False)
        self.assertFalse((self.d / "voix.json").exists())
        self.assertFalse(list(self.d.rglob("*.wav.tmp")))
        self.assertFalse(list((self.d / "travail-voix").rglob("*.wav")))
        self.assertFalse(list((self.d / "clips").glob("*.wav")))

    def test_raccord_jamais_entre_voix_ni_en_strict(self):
        path = self.d / "test.wav"
        synthese.write_clip(path, signal_test())
        cache = synthese.TakeCache(self.d, Mock(), "test")
        cache.monitor("test.wav", 2, "On passe.", False, "P1")
        cache.accepted["test.wav"] = (path, {"sha256": digest(path)})
        with patch("videofr.raccord.extract_word", side_effect=AssertionError):
            cache.monitor("strict.wav", 1, "ont", True, "P1")
            self.assertFalse(cache.splice("strict.wav", create=True))
            cache.monitor("autre.wav", 1, "ont", False, "P2")
            self.assertFalse(cache.splice("autre.wav", create=True))
            cache.monitor("autre-texte.wav", 1, "non", False, "P1")
            self.assertFalse(cache.splice("autre-texte.wav", create=True))

    def test_index_modifie(self):
        save(self.d / "traduction.json", self.rows[:1])
        version = digest(self.d / "traduction.json")
        data = {
            "ambiance": False,
            "qualites": {"P1": "fidele"},
            "fidele_strict": False,
            "traduction": version,
        }
        synthese.save_index(self.d, data, ["a" * 64 + ".wav"])
        with self.assertRaisesRegex(ValueError, "Index"):
            synthese.load_index(self.d, "ancienne-traduction")
        path = self.d / "index-voix.json"
        body = read(path)
        body["lot"]["fidele_strict"] = True
        save(path, body)
        with self.assertRaisesRegex(ValueError, "Index"):
            synthese.load_index(self.d, version)
        with self.assertRaisesRegex(ValueError, "Nom de prise"):
            synthese.synth(self.d, {}, 1, profiles=data["qualites"], saved_names=["../test.wav"])

    def test_arret_natif(self):
        self.crash = True
        self.lot(self.rows)
        self.assertEqual(self.jobs[1:], [list(range(17, 111)), [16]])
        self.assertEqual(len(self.calls), 110)
        self.assertIn("Arrêt natif", self.log.getvalue())

    def test_secours_isole_du_cache_strict(self):
        def generation(path, text, transcript, *, segment, rescue):
            self.engine.recovered = rescue
            if transcript is not None:
                raise RunawaySpeech("limite")
            return signal_test()

        self.engine.render.side_effect = generation
        rows = self.rows[:4]
        with patch(
            "videofr.synthese.Inspector.review", return_value={"valide": True, "ecart": False}
        ):
            reports = self.lot(rows, strict=False)
            self.assertEqual(self.jobs, [[1, 2, 3], [4]])
            self.assertTrue(all(report["timbre_seul"] for report in reports))
            self.assertEqual(self.lot(rows, strict=False), reports)
            self.assertEqual(len(self.jobs), 2)
            self.assertEqual(self.engine.render.call_count, 8)
            self.engine.render.side_effect = self.render
            direct = self.lot(rows, strict=True)
            self.assertTrue(all("timbre_seul" not in report for report in direct))
            self.assertNotEqual(direct[0]["prises"], reports[0]["prises"])
            self.assertEqual(len(self.jobs), 3)

    def test_journal_110(self):
        issues = {2, 3, 4, 8}

        def generation(path, text, transcript, *, segment, rescue):
            self.assertEqual(path, self.ref)
            self.calls.append((segment, transcript))
            self.engine.recovered = rescue
            if segment in issues and transcript is not None:
                raise RunawaySpeech("limite")
            return signal_test(0.25)

        self.engine.render.side_effect = generation
        self.lot(self.rows[:1], strict=False)
        self.jobs.clear()
        self.calls.clear()
        reports = self.lot(self.rows, strict=False)
        self.assertIn("Voix 1 / 110 (1 en cache, 109 à générer)", self.log.getvalue())
        self.assertIn("Voix 110 / 110", self.log.getvalue())
        self.assertEqual(self.jobs[0], [2, 3, 4])
        self.assertTrue(all(len(job) <= 20 for job in self.jobs))
        self.assertEqual(len(self.calls), 109 + 4)
        self.assertEqual([i for i, t in self.calls if t is None], sorted(issues))
        self.assertEqual({i for i, r in enumerate(reports, 1) if r.get("timbre_seul")}, issues)
        self.assertEqual(len(read(self.d / "voix.json")), 110)
        self.assertFalse((self.d / "reprise-voix.json").exists())
        self.jobs.clear()
        self.assertEqual(reports, self.lot(self.rows, strict=False))
        self.assertFalse(self.jobs)

    def test_controle_refuse_puis_secours(self):
        def generation(path, text, transcript, *, segment, rescue):
            self.calls.append((segment, transcript))
            self.engine.recovered = rescue
            return signal_test()

        self.engine.render.side_effect = generation
        with patch(
            "videofr.synthese.Inspector.review",
            side_effect=[{"valide": False, "ecart": True}, {"valide": True, "ecart": True}],
        ):
            reports = self.lot(self.rows[:1], strict=False)
        self.assertEqual(self.calls, [(1, "Guten Tag"), (1, None)])
        self.assertTrue(reports[0]["ecart_texte"] and reports[0]["timbre_seul"])

    def test_echec_generalise_limite(self):
        self.engine.render.side_effect = RunawaySpeech("limite")
        with self.assertRaisesRegex(ValueError, "trois prises"):
            self.lot(self.rows, strict=False)
        self.assertEqual(self.jobs, [[1, 2, 3], [1, 2, 3]])
        self.assertEqual(read(self.d / "reprise-voix.json")["segments"], [1, 2, 3])
        self.assertFalse((self.d / "voix.json").exists())

    def test_annulation_apres_quatorze_prises(self):
        def cancellation(*args, **kwargs):
            if kwargs["segment"] == 15:
                raise KeyboardInterrupt
            return self.render(*args, **kwargs)

        self.engine.render.side_effect = cancellation
        with self.assertRaises(KeyboardInterrupt):
            self.lot(self.rows)
        checkpoint = read(self.d / "reprise-voix.json")
        self.assertEqual(checkpoint["conservees"], 14)
        self.assertEqual(checkpoint["prises"], 110)
        self.assertNotIn(str(self.ref), str(checkpoint))
        self.assertNotIn("Guten Tag", str(checkpoint))
        self.assertFalse((self.d / "voix.json").exists())
        self.engine.render.side_effect = self.render
        self.jobs.clear()
        self.lot(self.rows)
        self.assertEqual(self.jobs, [list(range(15, 111)), [16]])

    def test_cache_abime_et_deduplication(self):
        rows = [self.rows[0], {"muet": True}, self.rows[0], self.rows[2]]
        self.lot(rows)
        a, b, c, d = read(self.d / "voix.json")
        self.assertIsNone(b)
        self.assertEqual(a, c)
        path = self.d / "clips" / d
        path.with_suffix(".controle.json").unlink()
        self.assertIsNotNone(synthese.clip_check(path))
        path.write_bytes(path.read_bytes()[:-4])
        other = self.d / "clips" / a
        other.write_bytes(other.read_bytes()[:-1] + b"z")
        self.lot(rows)
        self.assertEqual(self.jobs, [[1, 4], [1, 4]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
