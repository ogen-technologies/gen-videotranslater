"""Filtrage, correction et enregistrement des répliques."""

from PyQt6.QtCore import (
    QSignalBlocker,
    Qt,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
)

from videofr.desktop.interface import (
    choices,
    fields,
    label,
    line,
    panel,
    seconds,
    tc,
)
from videofr.desktop.projet_bureau import LANGS, person

from .theme import icon


class TextPage:
    def text_ui(self, b):
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("Search", "muted"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setPlaceholderText("Rechercher dans les répliques")
        self.search.setAccessibleName("Rechercher une réplique")
        self.flang = choices([(None, "Toutes les langues"), *LANGS.items()])
        self.fperson = choices([(None, "Toutes les voix")])
        self.flags = QCheckBox("À vérifier")
        self.flags.setToolTip(
            "Texte à traduire, prise à écouter, fin en avance, débit élevé ou réplique sans voix."
        )
        line(b, (self.search, 1), self.flang, self.fperson, self.flags)
        self.flang.setAccessibleName("Filtrer par langue")
        self.fperson.setAccessibleName("Filtrer par voix")
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName("Répliques et traductions")
        self.table.setHorizontalHeaderLabels(
            ["Début", "Voix", "Langue", "Transcription", "Sous-titre français"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        h = self.table.horizontalHeader()
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for i, width in enumerate((89, 72, 84)):
            h.resizeSection(i, width)
        for i in (3, 4):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(174)
        b.addWidget(self.table, 1)
        self.match = label("", "muted", True)
        b.addWidget(self.match)
        self.table.currentCellChanged.connect(self.on_row)
        self.table.cellDoubleClicked.connect(lambda *_: self.safe(self.original))
        self.search.textChanged.connect(self.filter)
        self.flang.currentIndexChanged.connect(self.filter)
        self.fperson.currentIndexChanged.connect(self.filter)
        self.flags.toggled.connect(self.filter)
        pane, s = panel(pad=16, space=12)
        b.addWidget(pane)
        self.begin, self.end = seconds(), seconds()
        self.who = QLineEdit()
        self.who.setMaximumWidth(110)
        self.who.setToolTip("Identifiant anonyme modifiable, par exemple P1 ou P2")
        self.silent = QCheckBox("Sans voix")
        self.uncertain = QCheckBox("Incertain")

        self.who.setAccessibleName("Identifiant de voix")
        self.begin.setAccessibleName("Début de la réplique")
        self.end.setAccessibleName("Fin de la réplique")
        line(
            s,
            "Début",
            self.begin,
            "Fin",
            self.end,
            "Voix",
            self.who,
            None,
            self.silent,
            self.uncertain,
            threshold=865,
        )
        self.editors = {k: QPlainTextEdit() for k in ("src", "fr", "oral")}
        for editor in self.editors.values():
            editor.setFixedHeight(100)
            editor.textChanged.connect(self.dirty)
        self.editors["oral"].setPlaceholderText("Vide pour lire le sous-titre")
        fields(
            s,
            ("Transcription", self.editors["src"]),
            ("Sous-titre français", self.editors["fr"]),
            ("Texte à prononcer", self.editors["oral"]),
        )
        self.saved = label("", "muted", True)
        line(
            s,
            self.btn("Écouter la VO", self.original, symbol="play"),
            (self.saved, 1),
            self.btn("Annuler la saisie", self.fill_editor),
            self.btn("Enregistrer", self.store, "primary", "Check"),
            threshold=760,
        )
        self.who.textChanged.connect(self.dirty)
        for obj in self.begin, self.end:
            obj.valueChanged.connect(self.dirty)
        for obj in self.silent, self.uncertain:
            obj.toggled.connect(self.dirty)

    def populate(self):
        rows = self.project.rows
        self.index = max(0, min(self.index, len(rows) - 1))
        self.editing = False
        self.clear_filter()
        with QSignalBlocker(self.table), QSignalBlocker(self.fperson):
            self.table.setRowCount(len(rows))
            self.fperson.clear()
            self.fperson.addItem("Toutes les voix", None)
            for name in sorted(set(map(person, rows))):
                self.fperson.addItem(name, name)
            self.table.setUpdatesEnabled(False)
            for i, r in enumerate(rows):
                self.set_line(i, r)
            self.table.setUpdatesEnabled(True)
            if rows:
                self.table.setCurrentCell(self.index, 0)
        self.filter()

    def set_line(self, i, r):
        flagged = self.attention(i, r)
        values = [
            tc(r["start"]) + ("  !" if flagged else ""),
            person(r),
            LANGS[r["lang"]],
            r["src"],
            r["fr"] or "À traduire",
        ]
        for j, text in enumerate(values):
            obj = QTableWidgetItem(text)
            obj.setToolTip(flagged if j == 0 and flagged else text)
            self.table.setItem(i, j, obj)

    def attention(self, i, row):
        pr = self.project
        if i + 1 in pr.incidents.get("segments", []):
            if pr.incidents.get("montage"):
                return "Durée incompatible avec le montage. Vérifier les horaires et le champ oral."
            return "Synthèse incomplète. Vérifier la formulation orale et l’aperçu."
        if not row["fr"].strip():
            return "Traduction manquante"
        if row.get("muet"):
            return "Réplique sans voix"
        if row.get("incertain"):
            return "Transcription incertaine"
        if pr.last.get("traduction") == pr.version:
            if i in pr.priorities:
                return "VF à écouter en priorité. Reconnaissance automatique — " + (
                    pr.priorities[i] or "aucun mot"
                )
            if i + 1 in pr.last.get("nombres_a_revoir", []):
                return "Ancienne lecture du nombre. Comparer à l’oral et reprendre cette réplique."
            splice = pr.last.get("raccords", {}).get(str(i + 1))
            if splice:
                return (
                    f"Mot repris de la réplique {splice['origine']}. "
                    "Écouter la source et vérifier le raccord en français."
                )
            if i + 1 in pr.last.get("mots_en_contexte", []):
                return "Mot isolé après synthèse en contexte. Vérifier la coupe à l’écoute."
            if i + 1 in pr.last.get("secours_timbre", []):
                return "Timbre seul du même extrait. Vérifier les mots et l’intonation."
            if i + 1 in pr.last.get("ecarts_texte", []):
                return "Écart entre le texte oral et la retranscription. Vérifier à l’écoute."
            if i + 1 in pr.last.get("reprises_voix", []):
                return "Prise obtenue après un nouvel essai. Vérifier les mots à l’écoute."
            if pr.last.get("prises_studio", {}).get(str(i + 1), {}).get("ecart"):
                return "Studio a relevé un écart entre le texte et la parole."
            timing = pr.clips.get(i, {})
            if timing.get("debit", 1) > 1.25:
                return "Débit supérieur à 1,25×"
            if timing.get("fin_en_avance_s"):
                seconds = f"{timing['fin_en_avance_s']:.2f}".replace(".", ",")
                return (
                    f"La VF finit {seconds} s avant la fin prévue. "
                    "Comparer à la VO et vérifier le texte oral."
                )
        return ""

    def clear_filter(self):
        self.search.clear()
        self.flang.setCurrentIndex(0)
        self.fperson.setCurrentIndex(0)
        self.flags.setChecked(False)

    def filter(self, *_):
        if not self.project:
            return
        lang = self.flang.currentData()
        name = self.fperson.currentData()
        text = self.search.text().casefold()
        visible = []
        with QSignalBlocker(self.table):
            for i, r in enumerate(self.project.rows):
                flag = self.attention(i, r)
                show = bool(
                    (not self.flags.isChecked() or flag)
                    and (not lang or lang == r["lang"])
                    and (not name or name == person(r))
                    and text in " ".join(r.get(k, "") for k in ("src", "fr", "oral")).casefold()
                )
                self.table.setRowHidden(i, not show)
                if show:
                    visible.append(i)
            if visible and self.index not in visible and not self.editing:
                self.index = visible[0]
                self.table.setCurrentCell(self.index, 0)
                self.fill_editor()
        self.match.setText(
            f"{len(visible)} sur {len(self.project.rows)} répliques.   Survoler les heures marquées d’un ! pour voir l’alerte."
            if visible
            else "Aucun résultat. La réplique précédente reste ouverte dans l’éditeur."
        )

    def on_row(self, i, *_):
        if i < 0 or i == self.index:
            return
        if not self.safe(self.confirm_edit):
            with QSignalBlocker(self.table):
                self.table.setCurrentCell(self.index, 0)
            return
        self.index = i
        with QSignalBlocker(self.table):
            self.table.setCurrentCell(i, 0)
        self.fill_editor()

    def fill_editor(self):
        if not self.project or not self.project.rows:
            return
        r = self.project.rows[self.index]
        for field, obj in self.editors.items():
            obj.setPlainText(r.get(field, ""))
        self.begin.setValue(r["start"])
        self.end.setValue(r["end"])
        self.who.setText(person(r))
        self.silent.setChecked(bool(r.get("muet")))
        self.uncertain.setChecked(bool(r.get("incertain")))
        self.saved.setText(
            f"Réplique {self.index + 1}     /     {tc(r['start'])}   –   {tc(r['end'])}"
        )
        self.editing = False

    def dirty(self, *_):
        self.editing = True
        self.saved.setText("Modifications en attente")

    def store(self):
        if self.page != 1 or not self.editing:
            return
        old = self.project.rows[self.index]
        row = old | {field: e.toPlainText().strip() for field, e in self.editors.items()}
        row.update(
            start=self.begin.value(),
            end=self.end.value(),
            intervenant=self.who.text().strip(),
            muet=self.silent.isChecked(),
            incertain=self.uncertain.isChecked(),
        )
        if (
            row["fr"] != old["fr"]
            and row["oral"]
            and row["oral"] == old.get("oral")
            and QMessageBox.question(
                self,
                "Texte oral",
                "Remplacer aussi l’ancienne formulation orale par la nouvelle traduction ?",
            )
            == QMessageBox.StandardButton.Yes
        ):
            row["oral"] = ""
        had_incidents = bool(self.project.incidents)
        self.project.store(self.index, row)
        if had_incidents or person(row) != person(old):
            self.populate()
        else:
            with QSignalBlocker(self.table):
                self.set_line(self.index, row)
        self.fill_editor()
        self.update_screen()
        self.note("Réplique enregistrée. Réexporter pour actualiser les fichiers.")
