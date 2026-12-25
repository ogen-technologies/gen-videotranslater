"""Commande des processus, avancement, interruption et journal par projet."""

import contextlib
import os
import re
import signal
import subprocess as sp
import threading
import time
from pathlib import Path

from PyQt6.QtCore import (
    QSignalBlocker,
)
from PyQt6.QtWidgets import (
    QApplication,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
)

from videofr.desktop.interface import (
    choices,
    icon_button,
    line,
    tc,
)
from videofr.desktop.journal_local import RunLog, history, label_for_log, public_line
from videofr.desktop.projet_bureau import Project, person

from .fenetre import Dialog


class Jobs:
    def build_journal(self):
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setAccessibleName("Journal de la session")
        self.logs.setPlaceholderText("Les messages du traitement apparaîtront ici.")
        self.journal = Dialog(self, "Journal local", 810, 490)
        journal_box = self.journal.box
        self.history = choices()
        self.history.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.history.setAccessibleName("Exécutions de ce projet")
        self.history.currentIndexChanged.connect(lambda _: self.safe(self.saved_log))
        line(
            journal_box,
            (self.history, 1),
            icon_button("copy", "Copier le journal", lambda: self.safe(self.copy_log)),
            threshold=0,
        )
        self.log_pages = QStackedWidget()
        self.saved_logs = QPlainTextEdit()
        self.saved_logs.setReadOnly(True)
        self.saved_logs.setAccessibleName("Journal enregistré")
        self.log_pages.addWidget(self.logs)
        self.log_pages.addWidget(self.saved_logs)
        journal_box.addWidget(self.log_pages)

    def refresh_history(self):
        entries = history(self.project.dest)
        with QSignalBlocker(self.history):
            self.history.clear()
            self.history.addItem("En cours" if self.proc else "Session en cours")
            for path in entries:
                self.history.addItem(label_for_log(path), path)
            self.history.setCurrentIndex(
                int(bool(entries and not self.proc and self.logs.document().isEmpty()))
            )
        self.saved_log()

    def saved_log(self):
        path = self.history.currentData()
        if path is None:
            self.log_pages.setCurrentWidget(self.logs)
            self.saved_logs.clear()
            return
        self.saved_logs.clear()
        if path.is_symlink() or not path.is_file():
            raise ValueError("Ce journal n’est plus disponible.")
        self.saved_logs.setPlainText(path.read_text(encoding="utf-8", errors="replace"))
        self.log_pages.setCurrentWidget(self.saved_logs)

    def copy_log(self):
        QApplication.clipboard().setText(self.log_pages.currentWidget().toPlainText())

    def busy(self, flag):
        self.stack.setEnabled(not flag)
        self.progress.setVisible(flag)
        self.abort.setVisible(flag)
        self.elapsed.setVisible(flag)
        if flag:
            self.timer.start()
            self.elapsed.setText("00:00")
            self.voice_start = None
            self.progress.setToolTip("")
        elif not self.player:
            self.timer.stop()
        for obj in [self.back, self.next, self.listen, *self.nav]:
            obj.setEnabled(not flag)
        self.next.setVisible(not flag)
        self.progress.setRange(0, 0 if flag else 100)

    def run(self, action):
        if self.proc or not self.confirm_edit():
            return
        pr = self.project
        if action == "doublage":
            self.check_reviewed()
        if (
            action == "doublage"
            and (
                bool(pr.previous_profiles.keys() - pr.refs.keys())
                or (pr.legacy_clips and not pr.refs)
                or pr.has("double.mkv")
                and any(
                    name not in pr.refs and voice != "Estelle"
                    for name, voice in pr.last.get("voix", {}).items()
                )
            )
            and QMessageBox.question(
                self,
                "Vérifier les voix",
                "Des références du dernier traitement ne sont plus actives. Remplacer ces voix par Estelle dans double.mkv ?",
                defaultButton=QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if action == "relecture":
            cmd = pr.review_command()
        elif action == "aperçu":
            cmd = pr.preview(self.index, self.bg.isChecked())
        else:
            cmd = pr.command(self.parameters(), action, self.bg.isChecked(), self.clean.isChecked())
            self.pending = Path(cmd[cmd.index("--sortie") + 1])
        self.stop_play()
        self.logs.clear()
        self.cancelled = False
        self.action = action
        self.started = time.monotonic()
        self.proc = sp.Popen(
            cmd,
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        self.busy(True)
        log_folder = pr.dest if action in ("relecture", "aperçu") else self.pending
        self.refresh_history()
        if action == "aperçu":
            self.note(
                "Préparation de l’aperçu   ·   " + pr.voice_label(person(pr.rows[self.index]))
            )
        else:
            self.note("Traitement local en cours…")

        def collect(proc):
            log = RunLog(log_folder, action)
            with proc.stdout:
                for raw in proc.stdout:
                    log.append(raw)
                    if raw.strip():
                        self.events.put(public_line(raw.strip()))
            code = proc.wait()
            message = log.finish(code)
            if message:
                self.events.put(message)
            self.events.put(code)

        threading.Thread(target=collect, args=(self.proc,), daemon=True).start()

    def poll(self):
        if self.proc:
            self.elapsed.setText(tc(time.monotonic() - self.started))
        if self.play_clock and self.player:
            clock, start, length = self.play_clock
            self.wave.playhead = start + min(length, time.monotonic() - clock)
            self.wave.update()
        if self.player and self.player.poll() is not None:
            err = self.player.stderr.read().strip()
            follow = self.play_next if not self.player.returncode else None
            if self.decoder and self.decoder.poll() is not None:
                err += self.decoder.stderr.read().decode(errors="replace").strip()
            self.stop_play()
            if err:
                self.logs.appendPlainText(err)
                self.note("Lecture à vérifier dans le journal.")
            elif follow:
                follow()
            else:
                self.note("Lecture terminée.")
        while not self.events.empty():
            line = self.events.get_nowait()
            if isinstance(line, int):
                self.done(line)
                return
            self.logs.appendPlainText(line)
            if line.startswith(("chargement_qwen", "chargement_voix")):
                self.note("Synthèse vocale sur CPU…")
            elif not (line.startswith(("[", "Résultats ", "Vérifié ")) or "onnxruntime" in line):
                self.note(line)
            m = re.match(
                r"(Transcrit|Traduits|Voix|Comparaison|Assemblage|Contrôle vocal|Contrôle du MKV) ([\d.]+) / ([\d.]+)",
                line,
            )
            if m:
                done, total = float(m[2]), float(m[3])
                percent = min(100, round(100 * done / max(0.001, total)))
                if done < total:
                    percent = min(percent, 99)
                message = f"{m[0]}   ·   {percent} %"
                if m[1] == "Voix":
                    if self.voice_start is None:
                        self.voice_start = time.monotonic(), done
                    start, cached = self.voice_start
                    if done - cached >= 3 and done < total:
                        remaining = (time.monotonic() - start) * (total - done) / (done - cached)
                        message += f"   ·   reste ≈ {tc(remaining)} pour les voix"
                if line[m.end() :].strip():
                    message += "   " + line[m.end() :].strip()
                self.note(message)
                self.progress.setToolTip(message)
                self.progress.setRange(0, 100)
                self.progress.setValue(percent)
            elif line.startswith(
                (
                    "Repérage des pauses",
                    "Assemblage",
                    "Séparation",
                    "Mixage",
                    "Export du MKV",
                    "Transcription locale",
                )
            ):
                self.progress.setRange(0, 0)
                self.progress.setToolTip(line)
            elif m := re.search(r"(\d+)%\|", line):
                self.progress.setRange(0, 100)
                self.progress.setValue(int(m[1]))
                self.progress.setToolTip(f"Séparation des pistes   ·   {m[1]} %")
                self.note(self.progress.toolTip())

    def done(self, code):
        self.proc = None
        self.busy(False)
        ok = not code and not self.cancelled
        if ok:
            self.progress.setValue(100)
            self.progress.setToolTip("Terminé")
        pr = self.project
        selected_region = (
            (self.left.value(), self.clip_duration.value()) if self.action == "isoler" else None
        )
        try:
            if self.action == "analyse" and (self.pending / "projet.json").exists():
                if self.pending != pr.dest:
                    pr = Project(pr.source)
                    pr.restore(self.pending)
                    self.project = pr
                    self.index = 0
                    self.agree.setChecked(False)
                    self.wavfile.clear()
                else:
                    pr.reload()
                self.populate()
                self.apply_settings()
                if ok:
                    self.go(1)
            elif self.action == "aperçu" and ok:
                self.remember_takes()
                self.play_preview()
            elif self.action not in ("aperçu", "analyse"):
                if self.action == "purge" or (
                    ok and self.action in ("doublage", "sous-titres") and self.clean.isChecked()
                ):
                    pr.forget()
                    self.wavfile.clear()
                pr.reload()
                if self.action in ("doublage", "assemblage", "relecture"):
                    self.populate()
                if self.action == "isoler" and ok:
                    self.bg.setChecked(True)
                    pr.choose_track(True)
            pr.remember(self.index)
        finally:
            self.refresh_history()
            self.update_screen()
            if selected_region is not None:
                self.region(*selected_region, center=True)
            if self.closing:
                self.close()
        if self.closing:
            return
        if self.cancelled:
            self.note("Annulé. Relancer la même étape pour reprendre.")
        elif code:
            self.note("Échec du traitement. Consulter le journal.")
            lines = [
                line
                for line in self.logs.toPlainText().splitlines()
                if not line.startswith("Journal local ·")
            ]
            hint = next(
                (
                    x
                    for x in reversed(lines)
                    if x.startswith(("Erreur VideoFR", "ValueError", "Aperçu impossible"))
                ),
                lines[-1] if lines else f"Processus arrêté ({code})",
            )
            QMessageBox.warning(
                self,
                "Traitement interrompu",
                hint + "\n\nLes détails sont disponibles dans le journal.",
            )
        else:
            self.note(
                {
                    "analyse": "Traduction ouverte. Vérifier les répliques.",
                    "aperçu": "Aperçu prêt en "
                    + f"{time.monotonic() - self.started:.1f} s".replace(".", ",")
                    + ".",
                    "isoler": "Les pistes séparées sont disponibles.",
                    "doublage": "Doublage exporté et contrôlé.",
                    "assemblage": "Prises assemblées. Doublage exporté et contrôlé.",
                    "relecture": f"VF vérifiée. {len(pr.priorities)} réplique(s) à écouter en priorité.",
                    "sous-titres": "Sous-titres exportés et contrôlés.",
                    "purge": "Fichiers audio de travail effacés.",
                }[self.action]
            )

    def cancel(self):
        if self.proc and self.proc.poll() is None:
            self.cancelled = True
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.proc.pid, signal.SIGTERM)
            self.note("Annulation en cours…")
