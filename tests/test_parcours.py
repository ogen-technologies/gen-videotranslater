"""Parcours réel Qt, FFmpeg et IA depuis une vidéo synthétique. Isolation complète de la session."""

import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication, QMessageBox

from tests.test_langues import sample
from videofr.atelier import digest, read
from videofr.desktop.bureau import Studio
from videofr.desktop.interface import select
from videofr.horsligne import offline


def run(root, clone=False, quality="rapide"):
    app = QApplication([])
    app.setStyle("Fusion")
    win = Studio()
    warnings = []

    def tick(t=0.1):
        stop = time.monotonic() + t
        while time.monotonic() < stop:
            app.processEvents()
            time.sleep(0.02)

    def wait():
        stop = time.monotonic() + 180
        while win.proc and time.monotonic() < stop and not warnings:
            tick()
        print(win.action, win.status.toolTip(), flush=True)
        assert not win.proc and not warnings, (warnings, win.logs.toPlainText()[-1500:])

    with (
        patch("videofr.desktop.projet_bureau.RESULTS", root / "studio"),
        patch("videofr.desktop.projet_bureau.SESSION", root / "session.json"),
        patch.object(QMessageBox, "warning", side_effect=lambda w, t, m: warnings.append(m)),
    ):
        try:
            win.show()
            win.open(sample(root, "de"))
            select(win.device, "cpu")
            select(win.model, "small")
            win.next.click()
            tick(0.35)
            win.cancel()
            wait()
            assert win.page == 0
            win.next.click()
            wait()
            assert win.page == 1
            assert not win.project.has("audio.wav") and not win.project.has("audio.sha256.json")
            win.table.setCurrentCell(1, 0)
            assert win.index == 1
            win.editors["fr"].setPlainText("Le train pour Berlin ne part pas à huit heures.")
            win.store()
            win.next.click()
            assert win.page == 2
            tick(0.9)
            assert len(win.wave.samples) > 1000
            if clone:
                # La source a été créée par eSpeak NG juste au-dessus.
                assert win.qwen_ready and not win.apply_ref.isEnabled()
                win.region(0.6, 6.7)
                win.quality.options[quality].click()
                win.agree.setChecked(True)
                assert win.apply_ref.isEnabled()
                win.apply_ref.click()
                wait()
                assert not win.project.has("htdemucs/mix/vocals.wav")
                assert not win.project.has("travail-apercu")
                assert "Qwen3-TTS" in win.french_title.text()
            else:
                win.extract_voice.click()
                wait()
                assert (win.project.dest / "htdemucs/mix/vocals.wav").is_file()
                win.next.click()
                win.test_voice.click()
                wait()
            assert win.page == 3
            tick(5)
            assert win.preview_ready() and win.player is None
            if clone:
                pr = win.project
                assert pr.profile("P1") == quality
                if quality == "studio":
                    win.accept.click()
                    assert "P1" in pr.reviewed
                    win.ab.click()
                    assert win.play_next is not None
                    stop = time.monotonic() + 25
                    second = False
                    while win.player and time.monotonic() < stop:
                        tick()
                        second |= "2/2" in win.status.toolTip()
                    assert second and win.player is None and "P1" in pr.reviewed
                    assert pr.profile("P1") == "studio"
                    for mode in ("rapide", "fidele", "studio"):
                        win.compare_modes.options[mode].click()
                        tick(0.05)
                        assert win.preview_ready() and not win.proc
                        assert win.player and pr.profile("P1") == mode
                        assert "P1" not in pr.reviewed
                        win.stop_play()
                    assert len(pr.previews) == 3
            win.accept.click()
            win.next.click()
            assert win.page == 4
            win.next.click()
            wait()
            assert win.project.rendered()
            d = win.project.dest
            assert digest(d / "apercu.wav") == digest(d / "clips" / read(d / "voix.json")[1])
            assert win.project.last["voix"] == {"P1": "Qwen3-TTS" if clone else "Estelle"}
            assert win.project.last["qualites"] == ({"P1": quality} if clone else {})
            if quality == "studio":
                assert (
                    win.project.last["prises_studio"]["2"]["prise"]
                    == read(d / "apercu.json")["prise"]
                )
            assert (d / "htdemucs/mix/vocals.wav").exists()
            assert not (d / "mix.wav").exists() and not list((d / "pistes").glob("*.wav"))
            assert not (d / "travail-voix").exists() and not (d / "travail-apercu").exists()
            assert not list(d.rglob("*.spk")) and not list(d.rglob("*.rvq"))
            if quality != "studio":
                previous = (digest(d / "double.mkv"), (d / "double.mkv").stat().st_mtime_ns)
                win.project.forget()
                win.refresh_export()
                assert win.assemble.isVisible()
                win.assemble.click()
                wait()
                assert win.action == "assemblage" and win.project.rendered()
                assert "Doublage complet vérifié et réutilisé" in win.logs.toPlainText()
                assert previous == (digest(d / "double.mkv"), (d / "double.mkv").stat().st_mtime_ns)
            win.run("purge")
            wait()
            assert win.project.rendered() and not win.project.has("apercu.wav")
            assert not win.project.has("apercu.json") and not win.project.previews
            assert not (d / "clips").exists()
            assert not (d / "index-voix.json").exists() and win.assemble.isHidden()
            logs = list((d / "journaux").glob("*.log"))
            assert any("-doublage-" in p.name and "Vérifié" in p.read_text() for p in logs)
            assert any("-purge-" in p.name for p in logs)
            if quality != "studio":
                assert any(
                    "-assemblage-" in p.name
                    and "Doublage complet vérifié et réutilisé" in p.read_text()
                    for p in logs
                )
            print("Parcours complet validé", quality if clone else "Estelle", flush=True)
        finally:
            win.cancel()
            win.editing = False
            if not win.proc:
                win.close()


if __name__ == "__main__":
    os.environ.update(QT_QPA_PLATFORM="offscreen", SDL_AUDIODRIVER="dummy", SDL_VIDEODRIVER="dummy")
    offline()
    with tempfile.TemporaryDirectory() as temp:
        profile = next((p for p in ["studio", "fidele"] if "--" + p in sys.argv), "rapide")
        run(Path(temp), "--ai-center" in sys.argv or profile != "rapide", profile)
