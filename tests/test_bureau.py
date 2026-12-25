"""Validation de l'interface Qt sans serveur graphique, modèles ni haut-parleurs."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtCore import QEvent, QPoint, QProcess, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from videofr.atelier import digest, ff, read, save
from videofr.desktop.bureau import Studio
from videofr.desktop.interface import select
from videofr.desktop.projet_bureau import suggest_excerpt
from videofr.video import options


class TestBureau(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.session = root / "session.json"
        self.enterContext(patch("videofr.desktop.projet_bureau.SESSION", self.session))
        self.enterContext(patch("videofr.desktop.projet_bureau.RESULTS", root))
        self.window = Studio()
        self.addCleanup(self.close_studio)
        self.target = root / "Projet été"
        self.source = root / "Film numéro 1.mkv"
        self.target.mkdir()
        ff(
            "-f",
            "lavfi",
            "-i",
            "color=size=128x80:rate=1:duration=14",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=14",
            "-c:a",
            "flac",
            self.source,
        )
        save(
            self.target / "projet.json",
            {
                "media_sha256": digest(self.source),
                "parametres": {
                    "lang": "de",
                    "piste": 0,
                    "essai": 0,
                    "modele": "turbo",
                    "sans_vad": False,
                    "bloc": 180,
                    "plage": [[5, 10, "en"]],
                    "traduction": "ct2",
                    "intervenants": 0,
                    "device": "auto",
                },
            },
        )
        save(
            self.target / "traduction.json",
            [
                {
                    "start": 0,
                    "end": 4,
                    "lang": "de",
                    "src": "Guten Tag.",
                    "fr": "Bonjour.",
                    "intervenant": "P1",
                },
                {
                    "start": 6,
                    "end": 9,
                    "lang": "en",
                    "src": "Thanks.",
                    "fr": "Merci.",
                    "intervenant": "P2",
                    "incertain": True,
                },
                {
                    "start": 11,
                    "end": 13,
                    "lang": "de",
                    "src": "Hallo.",
                    "fr": "Salut.",
                    "intervenant": "P1",
                    "muet": True,
                },
            ],
        )
        self.window.open(self.source, self.target)

    def close_studio(self):
        self.window.editing = False
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_signaler_les_blancs_du_montage_actuel(self):
        w = self.window
        pr = w.project
        pr.last = {"traduction": pr.version}
        pr.clips = {0: {"fin_en_avance_s": 1.752}}
        self.assertIn("1,75 s", w.attention(0, pr.rows[0]))
        w.flags.setChecked(True)
        self.assertFalse(w.table.isRowHidden(0))
        pr.last["traduction"] = "ancienne traduction"
        w.filter()
        self.assertTrue(w.table.isRowHidden(0))

    def test_steps(self):
        w = self.window
        self.assertTrue(w.matches())
        w.next.click()
        self.assertEqual(w.page, 1)
        w.search.setText("thanks")
        self.assertEqual(w.index, 1)
        self.assertTrue(w.table.isRowHidden(0))
        w.go(2)
        self.assertEqual(w.speaker.currentData(), "P2")
        w.region(7.5, 4.2)
        self.assertEqual(w.wave.start, 7.5)
        self.assertIn("autre voix", w.selection_hint.text())
        w.go(3)
        self.assertEqual(w.chapters.count(), 3)
        self.assertEqual(w.chapters.currentData(), 1)
        self.assertIn("Estelle", w.french_title.text())
        w.step_line(1)
        self.assertFalse(w.test_voice.isEnabled())
        w.go(4)
        w.sub_only.click()
        self.assertFalse(w.bg.isEnabled())
        self.assertNotIn("--doubler", w.project.command(w.parameters(), "sous-titres"))
        self.assertNotIn("accord", self.session.read_text())

    def test_progression(self):
        w = self.window
        self.assertFalse(w.timer.isActive())
        w.busy(True)
        self.assertTrue(w.timer.isActive())
        self.assertFalse(w.progress.isHidden())
        w.events.put("Voix 14 / 109 (14 en cache, 95 à générer)")
        w.poll()
        self.assertEqual(w.progress.value(), 13)
        self.assertNotIn("reste", w.status.toolTip())
        w.events.put("Voix 17 / 109 (segment 18, Fidèle, 6.26 s)")
        w.poll()
        self.assertEqual(w.progress.value(), 16)
        self.assertIn("reste", w.status.toolTip())
        w.events.put("Prise calculée 1/20 (segment 87, Fidèle, audio 0.51 s, calcul 6.28 s)")
        w.events.put("Contrôle local du lot 5/20")
        w.poll()
        self.assertEqual(w.progress.value(), 16)
        w.events.put("Voix 36 / 109 (prises vérifiées, 1 à reprendre dans ce lot)")
        w.poll()
        self.assertEqual(w.progress.value(), 33)
        w.events.put(" 68%|######    |")
        w.poll()
        self.assertEqual(w.progress.value(), 68)
        w.events.put("Repérage des pauses et des reprises de parole…")
        w.poll()
        self.assertEqual(w.progress.maximum(), 0)
        self.assertIn("Repérage", w.status.toolTip())
        w.events.put("Assemblage 12 / 20")
        w.poll()
        self.assertEqual(w.progress.value(), 60)
        w.events.put("Mixage et normalisation de la VF…")
        w.poll()
        self.assertEqual(w.progress.maximum(), 0)
        w.busy(False)
        self.assertFalse(w.timer.isActive())
        self.assertTrue(w.progress.isHidden())

    def test_journal_integral_apres_reprise_et_reouverture(self):
        from videofr.desktop.journal_local import RunLog, history

        w = self.window
        log = RunLog(self.target, "doublage")
        for i in range(4100):
            log.append(f"Calcul {i}")
        log.append("Segment 87 en attente de reprise")
        log.append("hf_identifiantFictif")
        log.finish(1)
        following = RunLog(self.target, "assemblage")
        following.append("Tous les clips sont disponibles localement.")
        following.finish(0)
        entries = history(self.target)
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(path.stat().st_mode & 0o077 == 0 for path in entries))
        w.open(self.source, self.target)
        self.assertEqual(w.history.count(), 3)
        self.assertIn("Tous les clips", w.saved_logs.toPlainText())
        w.history.setCurrentIndex(2)
        data = w.saved_logs.toPlainText()
        self.assertIn("Calcul 0\n", data)
        self.assertIn("Calcul 4099\n", data)
        self.assertIn("Segment 87", data)
        self.assertNotIn("identifiantFictif", data)
        self.assertIn("code de sortie 1", data)
        w.history.setCurrentIndex(0)
        self.assertIs(w.log_pages.currentWidget(), w.logs)

    def test_journal_analyse_ne_bloque_pas_creation_du_projet(self):
        from videofr.desktop.journal_local import RunLog, history

        folder = self.target / "suite"
        log = RunLog(folder, "analyse")
        log.append("Démarrage")
        self.assertFalse(folder.exists())
        folder.mkdir()
        save(folder / "projet.json", {})
        log.append("Analyse")
        self.assertIn("Démarrage", history(folder)[0].read_text())
        log.finish(0)
        blocked = self.target / "journaux"
        blocked.write_text("ne pas remplacer")
        log = RunLog(self.target, "doublage")
        log.append("Démarrage")
        self.assertIn("impossible", log.finish(1))
        self.assertEqual(blocked.read_text(), "ne pas remplacer")

    def test_reprise(self):
        w = self.window
        pr = w.project
        save(
            self.target / "reprise-voix.json",
            {
                "traduction": pr.version,
                "segments": [1],
                "prises": 2,
                "conservees": 1,
                "qualites": {"P1": "fidele"},
            },
        )
        pr.reload()
        w.populate()
        w.go(4)
        self.assertIn("1 / 2", w.plan.text())
        self.assertIn("Reprendre", w.next.text())
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ) as ask:
            w.run("doublage")
            ask.assert_called_once()
            self.assertIsNone(w.proc)
        w.fix_voice.click()
        self.assertEqual((w.index, w.page), (0, 1))
        self.assertIn("Synthèse", w.attention(0, pr.rows[0]))
        w.editors["oral"].setPlainText("Bienvenue.")
        w.store()
        pr.reload()
        self.assertFalse(pr.incidents)
        self.assertEqual(pr.previous_profiles, {"P1": "fidele"})

    def test_assembler_sans_changer_les_voix(self):
        from videofr.synthese import save_index

        w = self.window
        pr = w.project
        w.go(4)
        self.assertTrue(w.assemble.isHidden())
        save_index(
            self.target,
            {
                "qualites": {"P1": "fidele"},
                "traduction": pr.version,
                "ambiance": True,
                "fidele_strict": False,
                "reperes_video": {"P1": [1.125, 7.625]},
                "isolee": False,
            },
            ["a" * 64 + ".wav", "b" * 64 + ".wav", None],
        )
        w.refresh_export()
        self.assertFalse(w.assemble.isHidden())
        self.assertIn("P1 · Qwen3-TTS Fidèle", w.batch_info.text())
        self.assertEqual(pr.previous_region("P1"), (1.125, 7.625))
        self.assertIsNone(pr.previous_region("P2"))
        self.assertTrue(pr.cached_batch())
        self.assertFalse(pr.refs or pr.reviewed)
        self.assertIn("Assembler", w.next.text())
        with patch.object(w, "run") as action:
            w.next.click()
            action.assert_called_once_with("assemblage")
        with patch.object(w, "run") as action:
            w.assemble.click()
            action.assert_called_once_with("assemblage")
        args = pr.command(w.parameters(), "assemblage", True, True)
        self.assertIn("--assembler", args)
        self.assertFalse({"--voix", "--accord", "--nettoyer"} & set(args))
        self.assertTrue(options(args[1:]).doubler)
        pr.refs["P1"] = ("@1.125,7.625", None)
        pr.profiles["P1"] = "fidele"
        self.assertFalse(pr.changed_batch(pr.cached_batch()))
        pr.refs["P1"] = ("@1.135,7.625", None)
        self.assertEqual(pr.changed_batch(pr.cached_batch()), ["P1"])
        w.refresh_export()
        self.assertIn("recalculer", w.batch_info.text())
        pr.forget()
        pr.last = {"traduction": pr.version, "raccords": {"1": {"origine": 2}}}
        self.assertIn("réplique 2", w.attention(0, pr.rows[0]))
        pr.store(0, dict(pr.rows[0], oral="Bienvenue."))
        w.refresh_export()
        self.assertTrue(w.assemble.isHidden())
        pr.restore(self.target)
        self.assertEqual(pr.previous_region("P1"), (1.125, 7.625))
        self.assertFalse(pr.refs or pr.reviewed or pr.cached_batch())
        with self.assertRaisesRegex(ValueError, "lot de prises"):
            pr.command(w.parameters(), "assemblage")

    def test_alertes_du_mkv_et_navigation(self):
        w = self.window
        pr = w.project
        d = self.target
        movie = d / "double.mkv"
        with self.assertRaisesRegex(ValueError, "Exporter"):
            pr.review_command()
        movie.write_bytes(b"film")
        save(
            d / "rendu.json",
            {"traduction": pr.version, "taille": 4, "voix": {"P1": "Estelle", "P2": "Estelle"}},
        )
        save(d / "mixage_export.json", {"fichiers": {"double.mkv": digest(movie)}})
        save(
            d / "relecture-vf.json",
            {
                "sha256": digest(movie),
                "repliques": [
                    {"segment": 1, "prioritaire": True, "reconnu": "Bonsoir"},
                    {"segment": 2, "prioritaire": True, "reconnu": "Merci bien"},
                ],
            },
        )
        pr.reload()
        self.assertEqual(pr.review_command()[-2:], [str(d), "--repliques"])
        w.go(4)
        self.assertFalse(w.check_vf.isHidden())
        self.assertIn("2 alertes", w.review_vf.text())
        with patch.object(w, "run") as action:
            w.check_vf.click()
            action.assert_called_once_with("relecture")
        with patch.object(w, "play_full") as play:
            w.review_vf.click()
            play.assert_called_once_with(True, True)
            self.assertEqual((w.page, w.index), (3, 0))
            self.assertIn("Bonsoir", w.mix_warning.text())
            w.next_issue.click()
            self.assertEqual((w.chosen.currentIndex(), w.index), (1, 1))
            self.assertIn("Merci bien", w.mix_warning.text())
            w.next_issue.click()
            self.assertEqual(w.index, 0)
        movie.write_bytes(b"faux")
        pr.reload()
        self.assertFalse(pr.priorities)
        w.go(4)
        self.assertTrue(w.review_vf.isHidden())

    def test_ancienne_synthese_sans_index(self):
        w = self.window
        save(self.target / "chargement_qwen.json", {"secondes": 1})
        clips = self.target / "clips"
        clips.mkdir()
        (clips / "ancien.wav").touch()
        (clips / "autre.tmp.wav").touch()
        w.project.reload()
        w.go(4)
        self.assertIn("1 WAV", w.plan.text())
        self.assertIn("Reprendre", w.next.text())
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ) as ask:
            w.run("doublage")
            ask.assert_called_once()
            self.assertIsNone(w.proc)

    def test_interruption_sans_erreur(self):
        w = self.window
        save(
            self.target / "reprise-voix.json",
            {
                "traduction": w.project.version,
                "segments": [],
                "prises": 2,
                "conservees": 1,
                "ambiance": False,
                "isolee": False,
                "reperes_video": {"P1": [0.5, 3.2]},
                "qualites": {"P1": "fidele"},
            },
        )
        w.open(self.source, self.target)
        w.go(4)
        self.assertFalse(w.bg.isChecked())
        self.assertIn("Reprendre", w.next.text())
        self.assertTrue(w.fix_voice.isHidden())
        self.assertFalse(w.project.refs)
        self.assertFalse(w.project.reviewed)
        w.go(2)
        self.assertEqual(w.quality.current(), "fidele")
        self.assertEqual((w.left.value(), w.clip_duration.value()), (0.5, 3.2))
        self.assertFalse(w.agree.isChecked())
        self.assertFalse(w.project.refs)
        (self.target / "reprise-voix.json").write_text("{")
        w.project.reload()
        self.assertFalse(w.project.incidents)
        self.assertTrue(w.project.ready())

    def test_command(self):
        w = self.window
        a = options(w.project.command(w.parameters(), "doublage", True)[1:])
        self.assertEqual(a.sortie, self.target)
        self.assertTrue(a.doubler and a.ambiance)
        self.assertFalse(a.accord)
        self.assertEqual(a.plage, [[5, 10, "en"]])
        w.limit.setValue(90)
        self.assertFalse(w.nav[3].isEnabled())
        self.assertNotEqual(
            options(w.project.command(w.parameters(), "analyse")[1:]).sortie, self.target
        )
        with self.assertRaises(ValueError):
            w.project.command(w.parameters(), "doublage")
        w.apply_settings()
        self.assertTrue(w.matches())
        w.ranges.setText("de:1:0")
        with self.assertRaises(ValueError):
            w.project.command(w.parameters(), "analyse")

    def test_consent(self):
        w = self.window
        pr = w.project
        with self.assertRaisesRegex(ValueError, "Consentement"):
            pr.assign("P1", "@0,3", False)
        with (
            patch.dict(os.environ, {"VIDEOFR_AI_CENTER": str(self.target / "absent")}),
            self.assertRaisesRegex(ValueError, "indisponible"),
        ):
            pr.assign("P1", "@0,3", True)
        with patch("videofr.desktop.projet_bureau.require_clone"):
            pr.assign("P1", "@0,3", True)
            with self.assertRaisesRegex(ValueError, "aperçu"):
                pr.command(w.parameters(), "doublage")
            self.assertNotIn("--accord", pr.preview(1, True))
            self.assertIn("P1=@0,3", pr.preview(0, True))
            pr.reviewed["P1"] = True
            a = options(pr.command(w.parameters(), "doublage")[1:])
            self.assertTrue(a.accord)
            self.assertEqual(a.voix, ["P1=@0,3"])
            w.go(4)
            self.assertNotIn("@0,3", self.session.read_text())
            w.bg.setChecked(False)
            self.assertFalse(w.next.isEnabled())
            pr.forget()
            self.assertFalse(pr.refs)

    def test_integration_ai_center(self):
        w = self.window
        pr = w.project
        with (
            patch("videofr.desktop.voix.require_clone", return_value=self.target / "python"),
            patch("videofr.desktop.projet_bureau.require_clone"),
        ):
            w.go(2)
            self.assertTrue(w.agree.isEnabled())
            self.assertFalse(w.apply_ref.isEnabled())
            w.agree.click()
            self.assertTrue(w.apply_ref.isEnabled())
            w.region(0, 4)
            self.assertFalse(w.agree.isChecked())
            w.agree.click()
            with patch.object(w, "try_voice") as preview:
                w.apply_ref.click()
                preview.assert_called_once()
            self.assertEqual(w.page, 3)
            self.assertIn("Qwen3-TTS", w.french_title.text())
            self.assertIn("originale", pr.preview(0, True))
            self.assertNotIn("--accord", pr.preview(1, True))
            stems = self.target / "htdemucs/mix"
            stems.mkdir(parents=True)
            for f in ["vocals.wav", "no_vocals.wav"]:
                (stems / f).touch()
            pr.reviewed["P1"] = True
            self.assertIn("originale", pr.command(w.parameters(), "doublage", True))
            pr.reset_voice("P1")
            pr.assign("P1", "@0,4", True)
            self.assertIn("isolee", pr.preview(0, False))
            pr.reviewed["P1"] = True
            w.go(2)
            w.extract_voice.click()
            self.assertIn("originale", pr.preview(0, True))
            self.assertNotIn("P1", pr.reviewed)
            self.assertEqual(w.clip_duration.value(), 4)
            w.extract_voice.click()
            self.assertIn("isolee", pr.preview(0, False))

    def test_ai_center_absent(self):
        w = self.window
        with patch.dict(os.environ, {"VIDEOFR_AI_CENTER": str(self.target / "absent")}):
            w.go(2)
            self.assertFalse(w.agree.isEnabled())
            self.assertIn("AI-Center", w.weights.text())
            self.assertNotIn("login", w.weights.text())
            self.assertFalse(w.apply_ref.isEnabled())
            self.assertEqual(w.project.voice("P1"), "Estelle")

    def test_edit(self):
        w = self.window
        w.go(1)
        w.editors["fr"].setPlainText("Bonjour à tous.")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            w.go(2)
            self.assertEqual(w.page, 1)
        w.store()
        path = self.target / "traduction.json"
        self.assertEqual(read(path)[0]["fr"], "Bonjour à tous.")
        save(path, [])
        w.editors["oral"].setPlainText("Bonjour.")
        with self.assertRaisesRegex(ValueError, "externe"):
            w.store()
        self.assertEqual(read(path), [])

    def test_fidele_strict(self):
        w = self.window
        pr = w.project
        with (
            patch("videofr.desktop.voix.require_clone", return_value=self.source),
            patch("videofr.desktop.projet_bureau.require_clone"),
        ):
            pr.assign("P1", "@0,4", True, "fidele")
            w.go(2)
            self.assertTrue(w.voice_rescue.isChecked())
            self.assertFalse(w.voice_rescue.isHidden())
            self.assertNotIn("--fidele-strict", pr.preview(0, False))
            pr.reviewed["P1"] = True
            w.voice_rescue.click()
            self.assertNotIn("P1", pr.reviewed)
            self.assertIn("--fidele-strict", pr.preview(0, False))
            pr.reviewed["P1"] = True
            self.assertTrue(options(pr.command(w.parameters(), "doublage")[1:]).fidele_strict)
            w.quality.options["rapide"].click()
            self.assertTrue(w.voice_rescue.isHidden())
            self.assertNotIn("--fidele-strict", pr.preview(0, False))

    def test_quality_per_person(self):
        w = self.window
        pr = w.project
        with (
            patch("videofr.desktop.voix.require_clone", return_value=self.source),
            patch("videofr.desktop.projet_bureau.require_clone"),
        ):
            w.go(2)
            self.assertEqual(w.quality.current(), "rapide")
            w.quality.options["studio"].click()
            self.assertFalse(w.apply_ref.isEnabled())
            self.assertEqual(pr.profile("P1"), "estelle")
            w.agree.click()
            with patch.object(w, "try_voice"):
                w.apply_ref.click()
            self.assertIn("P1=studio", pr.preview(0, False))
            pr.assign("P2", "@6,3", True, "fidele")
            self.assertIn("P2=fidele", pr.preview(1, False))
            self.assertNotIn("P1=studio", pr.preview(1, False))
            pr.reviewed.update({"P1": True, "P2": True})
            w.compare_modes.options["rapide"].click()
            self.assertEqual(pr.reviewed, {"P2": True})
            self.assertEqual(pr.profile("P1"), "rapide")
            self.assertEqual(pr.profile("P2"), "fidele")
            w.go(4)
            self.assertFalse(w.next.isEnabled())
            self.assertIn("P1", w.complete_voice.text())
            w.complete_voice.click()
            self.assertEqual(w.page, 3)
            self.assertEqual(w.index, 0)
            self.assertFalse(w.accept.isEnabled())
            pr.reviewed["P1"] = True
            a = options(pr.command(w.parameters(), "doublage")[1:])
            self.assertEqual(a.profil_voix, {"P1": "rapide", "P2": "fidele"})
            self.assertNotIn("studio", self.session.read_text())
            pr.forget()
            self.assertFalse(pr.profiles)

    def test_suggest(self):
        w = self.window
        w.go(2)
        w.agree.setChecked(True)
        w.suggest.click()
        self.assertEqual((w.wave.start, w.wave.duration), (0, 4))
        self.assertFalse(w.agree.isChecked())
        w.zoom.click()
        self.assertLess(w.wave.span, 14)
        w.wave_warning("Signal très faible.")
        self.assertIn("faible", w.selection_hint.text())
        rows = [
            {"start": 0, "end": 10, "intervenant": "P2"},
            {"start": 1, "end": 8, "intervenant": "P1"},
            {"start": 11, "end": 14, "intervenant": "P1"},
            {"start": 14.25, "end": 18, "intervenant": "P1"},
        ]
        self.assertEqual(suggest_excerpt(rows, 1, 18), (11, 7))
        with self.assertRaises(ValueError):
            suggest_excerpt(rows[:2], 1, 18)

    def test_custom_header(self):
        w = self.window
        self.assertTrue(w.windowFlags() & Qt.WindowType.FramelessWindowHint)
        w.show()
        self.app.processEvents()
        w.move(QPoint(10, 20))
        self.assertEqual(w.pos(), QPoint(10, 20))
        for button in (w.header.minimize, w.header.maximize, w.header.close_btn, *w.nav):
            self.assertTrue(button.accessibleName())
            self.assertFalse(button.icon().isNull())
            self.assertGreaterEqual(button.height(), 44)
        w.header.maximize.click()
        self.app.processEvents()
        self.assertTrue(w.isMaximized())
        self.assertEqual(w.header.maximize.accessibleName(), "Restaurer")
        QTest.mouseDClick(w.header, Qt.MouseButton.LeftButton, pos=QPoint(160, 20))
        self.app.processEvents()
        self.assertFalse(w.isMaximized())
        w.header.minimize.click()
        self.app.processEvents()
        self.assertTrue(w.isMinimized())
        w.showNormal()
        self.app.processEvents()
        w.nav[1].click()
        w.editors["fr"].setPlainText("Correction en cours")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            w.header.close_btn.click()
        self.assertTrue(w.isVisible())
        self.assertTrue(w.editing)
        self.assertEqual(w.editors["fr"].toPlainText(), "Correction en cours")

    def test_modes_et_journal(self):
        w = self.window
        w.show()
        w.header.reduced.setChecked(True)
        w.header.performance.setChecked(True)
        w.go(3)
        self.app.processEvents()
        self.assertIsNone(w.stack.graphicsEffect())
        self.assertTrue(w.performance)
        self.assertTrue(w.reduced)
        w.open_journal.click()
        self.app.processEvents()
        self.assertTrue(w.journal.isVisible())
        self.assertTrue(w.journal.windowFlags() & Qt.WindowType.FramelessWindowHint)
        QTest.keyClick(w.journal, Qt.Key.Key_Escape)
        self.assertFalse(w.journal.isVisible())
        self.assertTrue(w.isVisible())
        self.assertEqual(w.page, 3)

    def test_layout_etroit(self):
        w = self.window
        w.set_reduced(True)
        w.show()
        for width in (320, 390, 540, 700, 720, 765, 845, 1000, 1440):
            w.resize(width, 650)
            for i in range(5):
                w.go(i)
                self.app.processEvents()
                self.app.processEvents()
                with self.subTest(width=width, step=i):
                    self.assertEqual(w.width(), width)
                    self.assertEqual(w.stack.currentWidget().horizontalScrollBar().maximum(), 0)
                    self.assertTrue(w.rect().contains(w.next.mapTo(w, w.next.rect().bottomRight())))
                    self.assertTrue(w.nav[i].isChecked())
                    self.assertGreaterEqual(w.nav[i].width(), 44)
        self.assertEqual(w.project.rows[0]["fr"], "Bonjour.")

    def test_video_sans_session_et_vignette(self):
        w = self.window
        w.open(self.source)
        self.assertEqual(w.track.currentData(), 0)
        self.assertEqual(w.parameters()["piste"], 0)
        self.assertFalse(w.nav[1].isEnabled())
        if w.poster.process.state() != QProcess.ProcessState.NotRunning:
            self.assertTrue(w.poster.process.waitForFinished(6000))
        self.assertFalse(w.poster.pixmap.isNull())
        self.assertEqual(w.poster.pixmap.width(), 528)

    def test_laptop_layout(self):
        w = self.window
        w.resize(865, 610)
        w.show()
        for i in range(5):
            w.go(i)
            self.app.processEvents()
            self.assertEqual(w.stack.currentWidget().horizontalScrollBar().maximum(), 0, i)
        w.resize(1180, 810)
        w.go(2)
        self.app.processEvents()
        self.assertFalse(w.stack.currentWidget().verticalScrollBar().maximum())

    def test_audition_pair(self):
        w = self.window
        pr = w.project
        with patch("videofr.desktop.projet_bureau.require_clone"):
            pr.assign("P1", "@0,4", True, "studio")
        w.go(3)
        cache = pr.dest / "clips"
        cache.mkdir()
        first, second = "a" * 64 + ".wav", "b" * 64 + ".wav"
        for path, freq in [(first, 440), (second, 700)]:
            ff(
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={freq}:duration=0.25",
                "-ar",
                24000,
                cache / path,
            )
        (pr.dest / "apercu.wav").write_bytes((cache / second).read_bytes())
        save(
            pr.dest / "apercu.json",
            {
                "prises": {"rapide": first, "fidele": second},
                "prise": "fidele",
                "sha256": digest(cache / second),
                "ecart": True,
            },
        )
        w.remember_takes()
        w.update_comparison()
        self.assertIn("diffèrent", w.test_hint.text())
        w.accept.click()
        with patch.object(w, "play", side_effect=lambda *a, **kw: w.stop_play()) as play:
            w.ab.click()
            self.assertEqual(play.call_args.args[0], cache / first)
            w.play_next()
            self.assertEqual(play.call_args.args[0], cache / second)
            self.assertIn("P1", pr.reviewed)
            w.compare_modes.options["rapide"].click()
            self.assertNotIn("P1", pr.reviewed)
            self.assertEqual(pr.profile("P1"), "rapide")
            self.assertEqual(play.call_args.args[0], cache / first)
        w.accept.click()
        w.go(4)
        (cache / first).write_bytes(b"modifie")
        with self.assertRaisesRegex(ValueError, "a changé"):
            w.run("doublage")
        self.assertFalse(w.next.isEnabled())
        self.assertFalse(w.preview_ready())
        pr.forget()
        self.assertFalse(pr.previews)

    def test_track_playback(self):
        from videofr.desktop.lecture import subtitle_filter

        w = self.window
        w.go(3)
        with patch.object(w, "play") as play:
            w.original()
            self.assertEqual(play.call_args.args[0], self.source)
            w.play_full(True, True)
            self.assertEqual(play.call_args.args[0], self.target / "double.mkv")
            _, start, length = play.call_args.args
            save(self.target / "ffprobe-double.json", {"origine_montage_s": 0.115})
            w.play_full(True, True)
            self.assertAlmostEqual(play.call_args.args[1], start + 0.115)
            self.assertEqual(play.call_args.args[2], length)
            w.play_sub()
            self.assertTrue(play.call_args.kwargs["sub"])
            self.assertEqual(subtitle_filter(self.target), "subtitles=fr.srt")
            save(self.target / "ffprobe.json", {"origine_montage_s": 0.143})
            self.assertIn("0.143", subtitle_filter(self.target))

    def test_early_stop(self):
        w = self.window
        w.open(self.source)
        select(w.model, "small")
        w.action = "analyse"
        w.pending = self.target / "absent"
        w.cancelled = True
        w.done(1)
        self.assertTrue(w.next.isEnabled())
        self.assertFalse(w.nav[1].isEnabled())


if __name__ == "__main__":
    unittest.main(verbosity=2)
