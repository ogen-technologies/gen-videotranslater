"""Orchestration des cinq étapes de l’atelier VideoFR."""

import os
import queue
import subprocess as sp
import sys

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QLibraryInfo,
    QLocale,
    QPropertyAnimation,
    QSignalBlocker,
    Qt,
    QTimer,
    QTranslator,
)
from PyQt6.QtGui import QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QMenu,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from videofr import VERSION_LABEL, __version__
from videofr.atelier import read
from videofr.desktop.interface import (
    Row,
    SingleLine,
    button,
    icon_button,
    label,
    line,
    panel,
    select,
    tc,
    wrap_choice,
)
from videofr.desktop.projet_bureau import SESSION

from .ecoute import ComparePage
from .fenetre import PAGES, Grip, TitleBar, mark
from .lecture import Playback
from .sortie import ExportPage
from .source import SourcePage
from .theme import apply_theme, background, icon, palette, style_property
from .traduction import TextPage
from .traitements import Jobs
from .voix import VoicePage

ERRORS = (ValueError, TypeError, KeyError, IndexError, OSError, RuntimeError, sp.SubprocessError)


class Studio(SourcePage, TextPage, VoicePage, ComparePage, ExportPage, Playback, Jobs, QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(f"{VERSION_LABEL} — Atelier de doublage")
        self.setObjectName("root")
        self.setWindowIcon(QIcon(mark()))
        self.setAcceptDrops(True)
        self.performance = os.environ.get("VIDEOFR_PERFORMANCE") == "1"
        self.reduced = os.environ.get(
            "VIDEOFR_REDUCED_MOTION"
        ) == "1" or not QApplication.isEffectEnabled(Qt.UIEffect.UI_AnimateCombo)
        apply_theme(self, self.performance)
        self.resize(1180, 810)
        self.setMinimumSize(320, 400)
        self.project = self.proc = self.player = self.decoder = None
        self.play_clock = None
        self.voice_start = None
        self.play_next = None
        self.level_warning = ""
        self.events = queue.Queue()
        self.index = 0
        self.closing = self.cancelled = self.editing = False
        self.page = 0

        self.build_journal()
        box = QVBoxLayout(self)
        box.setSpacing(0)
        box.setContentsMargins(0, 0, 0, 0)
        self.header = TitleBar(self)
        self.nav, self.group = self.header.nav, self.header.group
        box.addWidget(self.header)
        self.build_heading(box)
        self.build_pages(box)
        self.build_footer(box)
        self.grips = Grip.create(self)
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.safe(self.poll))
        self.timer.setInterval(140)
        for keys, fn in [("Ctrl+O", self.pick), ("Ctrl+S", self.store), ("Escape", self.stop_play)]:
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(lambda fn=fn: self.safe(fn) if not self.proc else None)
        for i in range(len(PAGES)):
            shortcut = QShortcut(QKeySequence(f"Alt+{i + 1}"), self)
            shortcut.activated.connect(lambda i=i: self.nav[i].click())
        for keys, fn in [
            ("Alt+Left", lambda: self.step_line(-1)),
            ("Alt+Right", lambda: self.step_line(1)),
            ("Alt+V", self.original),
            ("Alt+F", self.play_preview),
        ]:
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(
                lambda fn=fn: self.safe(fn) if self.page == 3 and not self.proc else None
            )
        self.update_screen()
        self.pick_source.setFocus()
        self.note("Choisir une vidéo pour commencer.")

    def build_heading(self, layout):
        self.heading = QVBoxLayout()
        title_area, t = panel("plain", 0, 3)
        self.title = label("", "title", True)
        self.name = SingleLine()
        t.addWidget(self.title)
        t.addWidget(self.name)
        self.project_time = label("", "time")
        self.stop = icon_button("stop", "Arrêter la lecture · Échap", self.stop_play)
        self.stop.hide()
        self.listen = icon_button("play", "Lire la VF", lambda: self.safe(self.play_full))
        self.folder = icon_button(
            "folder", "Ouvrir les résultats", lambda: self.safe(self.open_folder)
        )
        self.open_journal = icon_button("journal", "Journal local", self.journal.show)
        self.more = icon_button("more", "Actions du projet", self.project_menu)
        self.tools, actions = panel("plain", 0, 8, True)
        for obj in (
            self.project_time,
            self.stop,
            self.listen,
            self.folder,
            self.open_journal,
            self.more,
        ):
            actions.addWidget(obj)
        line(self.heading, (title_area, 1), self.tools, threshold=0)
        layout.addLayout(self.heading)

    def project_menu(self):
        menu = QMenu(self)
        for control in (self.listen, self.folder, self.open_journal):
            action = menu.addAction(control.icon(), control.accessibleName())
            action.setEnabled(control.isEnabled())
            action.triggered.connect(control.click)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def build_pages(self, layout):
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.pages = []
        for build in (self.source_ui, self.text_ui, self.voice_ui, self.compare_ui, self.export_ui):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            obj, b = panel("page", 0, 12)
            build(b)
            scroll.setWidget(obj)
            self.stack.addWidget(scroll)
            self.pages.append(b)
        self.fade = QPropertyAnimation(self)
        self.fade.setPropertyName(b"opacity")
        self.fade.setDuration(150)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.fade.setStartValue(0.55)
        self.fade.setEndValue(1.0)
        self.fade.finished.connect(self.clear_effect)

    def clear_effect(self):
        self.stack.setGraphicsEffect(None)

    def switch_page(self):
        if self.stack.currentIndex() == self.page:
            return
        self.fade.stop()
        self.clear_effect()
        self.stack.setCurrentIndex(self.page)
        self.stack.currentWidget().widget().layout().activate()
        if self.isVisible() and not (self.performance or self.reduced):
            effect = QGraphicsOpacityEffect(self.stack)
            self.stack.setGraphicsEffect(effect)
            self.fade.setTargetObject(effect)
            self.fade.start()

    def build_footer(self, layout):
        foot, self.footer = panel("footer", 0, 6)
        layout.addWidget(foot)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(4)
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        self.progress.hide()
        self.footer.addWidget(self.progress)
        self.status = SingleLine("status")
        self.elapsed = label("", "field")
        self.elapsed.hide()
        self.abort = self.btn("Annuler", self.cancel, "danger")
        self.abort.hide()
        self.next = self.btn("", self.forward, "primary")
        self.back = icon_button(
            "ArrowLeft", "Étape précédente", lambda: self.safe(lambda: self.go(self.page - 1))
        )
        status, bar = panel("plain", 0, 8, True)
        shield = label()
        shield.setPixmap(icon("ShieldCheck", "live").pixmap(19, 19))
        shield.setToolTip("Traitement local")
        bar.addWidget(shield)
        bar.addWidget(self.status, 1)
        bar.addWidget(self.elapsed)
        buttons, actions = panel("plain", 0, 8, True)
        for obj in (self.abort, self.back, self.next):
            actions.addWidget(obj)
        line(self.footer, (status, 1), buttons, threshold=600)

    def set_performance(self, enabled):
        self.performance = enabled
        if enabled:
            self.fade.stop()
            self.clear_effect()
        apply_theme(self, enabled)

    def set_reduced(self, enabled):
        self.reduced = enabled
        self.fade.stop()
        self.clear_effect()

    def paintEvent(self, event):
        background(self, self.performance)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "grips"):
            self.header.sync_max()
            Grip.place(self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.width()
        compact = width < 1040
        gutter = max(20 if width < 680 else 32, (width - 1120) // 2)
        self.heading.setContentsMargins(gutter, 4, gutter, 12)
        self.footer.setContentsMargins(gutter, 10, gutter, 12)
        for b in self.pages:
            b.setContentsMargins(gutter, 0, gutter, 12)
        self.header.adapt(width)
        Grip.place(self)
        for row in self.findChildren(Row):
            row.adapt(width)
        style_property(self.title, "small", width < 700)
        self.project_time.setVisible(width >= 810 and (not compact or self.stop.isHidden()))
        self.more.setVisible(width < 560)
        for control in (self.listen, self.folder, self.open_journal):
            control.setVisible(width >= 560)
        self.name.setVisible(self.height() >= 570)
        self.access.setAlignment(
            Qt.AlignmentFlag.AlignVCenter
            | (Qt.AlignmentFlag.AlignLeft if width < 680 else Qt.AlignmentFlag.AlignRight)
        )
        self.poster.setVisible(width >= 1000)
        self.end_text.setVisible(not compact)
        self.zoom.setText(self.zoom_title())
        self.center.setText("Cibler" if compact else "Réplique")
        self.suggest.setText("Suggérer" if compact else "Suggérer un extrait")
        self.wave.setMinimumHeight(98 if self.height() < 850 else 128)
        for widget in (self.dub, self.sub_only, self.bg, self.clean, self.voice_rescue, self.agree):
            wrap_choice(widget, width - 2 * gutter - 86)
        for i in (0, 1, 2, 3):
            self.table.setColumnHidden(i, width < (520, 420, 620, 450)[i])

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if not self.proc and len(urls) == 1 and urls[0].isLocalFile():
            style_property(self.drop_zone, "drag", True)
            event.acceptProposedAction()

    def dropEvent(self, event):
        style_property(self.drop_zone, "drag", False)
        if self.proc or not self.safe(self.confirm_edit):
            return
        path = event.mimeData().urls()[0].toLocalFile()
        if self.page == 2 and path.lower().endswith(".wav"):
            select(self.origin, "file")
            self.wavfile.setText(path)
            self.agree.setChecked(False)
            self.enable_ref()
        else:
            self.safe(lambda: self.open(path))
        event.acceptProposedAction()

    def safe(self, fn):
        try:
            return fn()
        except ERRORS as error:
            self.note(str(error))
            self.logs.appendPlainText(str(error))
            self.nav[self.page].setChecked(True)
            QMessageBox.warning(self, "VideoFR", str(error))
            return None

    def dragLeaveEvent(self, event):
        style_property(self.drop_zone, "drag", False)

    def btn(self, text, fn, style="", symbol=""):
        return button(text, lambda: self.safe(fn), style, symbol)

    def note(self, text):
        self.status.setToolTip(text)
        self.status.setText(text)

    def update_screen(self):
        pr = self.project
        self.nav[self.page].setChecked(True)
        self.switch_page()
        self.title.setText(PAGES[self.page][1])
        style_property(
            self.next, "secondary", self.page == 3 and bool(pr.refs.keys() - pr.reviewed.keys())
        )
        self.name.setText(
            pr.source.name
            if pr and self.page
            else "Traduction et doublage en français, sur cet ordinateur."
        )
        self.project_time.setText(
            f"{len(pr.rows)} répliques     ·     {tc(pr.limit)}"
            if pr and pr.rows
            else tc(pr.limit)
            if pr
            else ""
        )
        self.next.setVisible(not self.proc)
        self.name.setToolTip(str(pr.source) if pr else "")
        self.next.setEnabled(True)
        self.back.setVisible(self.page > 0)
        self.folder.setEnabled(bool(pr and pr.dest))
        self.listen.setEnabled(bool(pr and pr.has("double.mkv")))
        for i in range(1, 5):
            self.nav[i].setEnabled(bool(pr and (pr.ready() or (pr.rows and i == 1))))
        if self.page == 0:
            self.update_source()
        if self.page == 1:
            self.next.setText("Choisir les voix" if pr.ready() else "Traduire les lignes vides")
            self.fill_editor()
        if self.page == 2:
            self.next.setText("Passer à l’écoute")
            self.fill_speakers()
        if self.page == 3:
            self.next.setText("Préparer l’export")
            self.fill_comparison()
        if self.page == 4:
            self.refresh_export()

    def confirm_edit(self):
        if not self.editing:
            return True
        buttons = QMessageBox.StandardButton
        reply = QMessageBox.question(
            self,
            "Réplique modifiée",
            "Enregistrer les modifications de cette réplique ?",
            buttons.Save | buttons.Discard | buttons.Cancel,
            buttons.Save,
        )
        if reply == buttons.Cancel:
            return False
        if reply == buttons.Save:
            self.store()
        else:
            self.fill_editor()
        return True

    def go(self, page):
        if self.proc or not self.confirm_edit():
            self.nav[self.page].setChecked(True)
            return
        if page > 0 and (not self.matches() or not self.project.rows):
            raise ValueError("Terminer l’analyse de cette vidéo avant de poursuivre.")
        if page > 1 and not self.project.ready():
            raise ValueError("Terminer les traductions manquantes à l’étape 2.")
        if self.page == 2 and page > 2 and self.agree.isChecked():
            raise ValueError(
                "Cliquer sur « Cloner et écouter » ou décocher l’accord avant de quitter cette étape."
            )
        self.stop_play()
        if (
            self.page != page
            and self.group.checkedButton()
            and self.group.checkedButton().hasFocus()
        ):
            self.nav[page].setFocus()
        self.page = page
        if page == 1:
            with QSignalBlocker(self.table):
                self.table.setCurrentCell(self.index, 0)
                if self.table.isRowHidden(self.index):
                    self.clear_filter()
                self.table.scrollToItem(self.table.item(self.index, 0))
        self.update_screen()
        if self.project and self.project.dest:
            self.project.remember(self.index)

    def forward(self):
        if self.page == 0 and (not self.matches() or not self.project.ready()):
            self.run("analyse")
        elif self.page == 1 and (not self.confirm_edit() or not self.project.ready()):
            if not self.editing:
                self.run("analyse")
        elif self.page == 4:
            if self.dub.isChecked() and self.use_saved_batch():
                self.run("assemblage")
            else:
                self.run("doublage" if self.dub.isChecked() else "sous-titres")
        else:
            self.go(self.page + 1)

    def closeEvent(self, event):
        if self.proc:
            event.ignore()
            if (
                QMessageBox.question(
                    self, "Quitter", "Interrompre le traitement et fermer VideoFR ?"
                )
                == QMessageBox.StandardButton.Yes
            ):
                self.closing = True
                self.cancel()
            return
        if not self.safe(self.confirm_edit):
            event.ignore()
            return
        self.timer.stop()
        self.stop_play()
        self.poster.stop()
        self.wave.stop()
        self.journal.close()
        if self.project:
            self.project.forget()
        event.accept()


def main():
    from videofr.horsligne import offline

    os.umask(0o077)
    offline()
    QLocale.setDefault(QLocale(QLocale.Language.French, QLocale.Country.France))
    qt = QApplication([sys.argv[0]])
    qt.setApplicationName("VideoFR")
    qt.setApplicationVersion(__version__)
    translator = QTranslator(qt)
    if translator.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        qt.installTranslator(translator)
    qt.setStyle("Fusion")
    qt.setPalette(palette())
    win = Studio()
    try:
        if len(sys.argv) > 1:
            win.open(*sys.argv[1:3])
        elif SESSION.exists():
            last = read(SESSION)
            win.open(last["fichier"], last["resultats"], last.get("segment", 0))
    except ERRORS as error:
        win.logs.appendPlainText(str(error))
        win.note("Choisir une vidéo. " + str(error))
    screen = qt.primaryScreen().availableGeometry()
    win.resize(min(screen.width() - 30, 1180), min(screen.height() - 60, 810))
    win.show()
    return qt.exec()


if __name__ == "__main__":
    sys.exit(main())
