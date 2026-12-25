"""Ouverture, reprise, transcription et langue de la source."""

from pathlib import Path

from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QLineEdit,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
)

from videofr.atelier import digest, read
from videofr.desktop.interface import (
    SingleLine,
    choices,
    fields,
    label,
    line,
    panel,
    select,
    tc,
)
from videofr.desktop.projet_bureau import LANGS, RESULTS, Project
from videofr.poids import candidates

from .media import Poster
from .theme import icon, style_property


class SourcePage:
    def source_ui(self, b):
        self.drop_zone, zone = panel("source", 20, 12, True)
        b.addWidget(self.drop_zone)
        copy = QVBoxLayout()
        copy.setSpacing(6)
        zone.addLayout(copy, 1)
        self.file = SingleLine("h")
        self.file.setText("Déposez une vidéo ici")
        self.details = label(
            "MP4, MKV, MOV, WebM ou autre format reconnu par FFmpeg.", "muted", True
        )
        copy.addWidget(self.file)
        copy.addWidget(self.details)
        copy.addSpacing(6)
        self.pick_source = self.btn("Choisir une vidéo", self.pick, "primary", "Plus")
        self.play_source = self.btn(
            "Lire la source",
            lambda: self.play(self.project.source, track=self.track.currentData()),
            symbol="play",
        )
        self.resume_source = self.btn("Reprendre un projet", self.existing, symbol="folder")
        line(copy, self.pick_source, self.resume_source, self.play_source, None, threshold=680)
        self.poster = Poster()
        zone.addWidget(self.poster)
        pane, s = panel()
        b.addWidget(pane)
        s.addWidget(label("Transcription et traduction", "h", True))
        self.track = choices()
        self.language = choices([*LANGS.items(), ("auto", "Détection automatique")])
        self.model = choices(
            [
                ("turbo", "Turbo   ·   Précision"),
                ("small", "Small   ·   Rapidité"),
                ("medium", "Medium"),
                ("large-v3", "Large v3"),
            ]
        )
        turbo = any((root / "model.bin").is_file() for root in candidates("turbo"))
        select(self.model, "turbo" if turbo else "small")
        self.device = choices(
            [("auto", "Automatique"), ("cpu", "CPU int8"), ("cuda", "CUDA puis CPU")]
        )
        self.limit = QSpinBox()
        self.limit.setRange(0, 360000)
        self.limit.setSuffix(" s")
        self.limit.setSpecialValueText("Vidéo entière")
        self.limit.setAccessibleName("Durée à traiter")
        self.trial = self.btn("Essai de 90 s", lambda: self.limit.setValue(90))
        self.count = choices(
            [(0, "Attribution manuelle")] + [(n, f"{n} intervenants") for n in range(2, 13)]
        )
        self.vad = QCheckBox("Détecter les silences")
        self.vad.setChecked(True)
        fields(
            s,
            ("Piste audio", self.track),
            ("Langue principale", self.language),
            ("Modèle", self.model),
        )
        fields(
            s,
            ("Calcul", self.device),
            ("Voix à distinguer", self.count),
            ("Durée à traiter", self.limit),
        )
        line(
            s, self.vad, None, self.trial, self.btn("Tout traiter", lambda: self.limit.setValue(0))
        )
        self.ranges = QLineEdit()
        self.ranges.setPlaceholderText(
            "Facultatif, par exemple en:31:165 pour l’anglais de 31 à 165 s"
        )
        self.ranges.setClearButtonEnabled(True)
        line(s, "Autres langues", (self.ranges, 1))
        self.ranges.setToolTip(
            "Langue, début et fin en secondes. Séparer plusieurs plages par des espaces."
        )

        self.track.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.track.setPlaceholderText("Aucune piste")
        self.ranges.setAccessibleName("Autres langues")
        self.state = label("", "info", True)
        self.reset = self.btn("Rétablir les réglages", self.apply_settings)
        line(b, (self.state, 1), self.reset)
        b.addStretch()
        for box in (self.track, self.language, self.model, self.device, self.count):
            box.currentIndexChanged.connect(self.update_source)
        self.vad.toggled.connect(self.update_source)
        self.limit.valueChanged.connect(self.update_source)
        self.ranges.textChanged.connect(self.update_source)

    def parameters(self):
        saved = self.project.settings or {}
        return {
            "lang": self.language.currentData(),
            "piste": self.track.currentData(),
            "modele": self.model.currentData(),
            "device": self.device.currentData(),
            "essai": self.limit.value(),
            "sans_vad": not self.vad.isChecked(),
            "plage": self.ranges.text().split(),
            "intervenants": self.count.currentData(),
            "bloc": saved.get("bloc", 180),
            "traduction": saved.get("traduction", "ct2"),
        }

    def apply_settings(self):
        p = self.project.settings
        for box, key in [
            (self.track, "piste"),
            (self.language, "lang"),
            (self.model, "modele"),
            (self.device, "device"),
            (self.count, "intervenants"),
        ]:
            select(box, p[key])
        self.limit.setValue(p["essai"])
        self.vad.setChecked(not p["sans_vad"])
        self.ranges.setText(" ".join(f"{c}:{a}:{b}" for a, b, c in p["plage"]))
        self.update_screen()

    def matches(self):
        if not self.project or not self.project.settings:
            return False
        p = self.project.settings
        return self.parameters() == {**p, "plage": [f"{c}:{a}:{b}" for a, b, c in p["plage"]]}

    def update_source(self, *_):
        if not hasattr(self, "next") or self.page != 0:
            return
        pr = self.project
        same = self.matches()
        ready = same and pr.ready()
        self.reset.setVisible(bool(pr and pr.settings and not same))
        self.play_source.setVisible(bool(pr))

        self.next.setEnabled(bool(pr))
        self.next.setText(
            "Ouvrir la traduction"
            if ready
            else "Reprendre l’analyse"
            if same
            else "Analyser et traduire"
        )
        if not pr:
            self.state.setText(
                "L’analyse crée les sous-titres. Le doublage se prépare ensuite, voix par voix."
            )
        elif ready:
            langs = ", ".join(LANGS[c].lower() for c in sorted({r["lang"] for r in pr.rows}))
            self.state.setText(
                f"{len(pr.rows)} segments traduits en français. Langues sources — {langs}."
                + (
                    "  La VF exportée utilise "
                    + ", ".join(sorted({self.last_voice(n) for n in pr.last["voix"]}))
                    + "."
                    if pr.rendered()
                    else "  Les corrections seront conservées."
                )
            )
        elif same:
            self.state.setText(
                "Analyse incomplète. Les blocs et traductions déjà terminés seront réutilisés."
            )
        elif pr.dest:
            self.state.setText(
                "Ces réglages ouvrent un projet distinct. Les corrections de la version précédente seront conservées."
            )
        else:
            self.state.setText(
                "L’analyse copie la vidéo et la VO, puis ajoute des sous-titres français. Le doublage vient après la relecture."
            )
        for i in range(1, 5):
            self.nav[i].setEnabled(bool(ready or (i == 1 and same and pr.rows)))

    def pick(self):
        if not self.confirm_edit():
            return
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Choisir la vidéo source",
            str(self.project.source.parent if self.project else Path.home()),
            "Vidéos (*.mp4 *.mkv *.avi *.mov *.webm *.m4v *.ts *.MP4 *.MKV);;Tous les fichiers (*)",
        )
        if name:
            self.open(name)

    def existing(self):
        if not self.confirm_edit():
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Dossier contenant projet.json", str(RESULTS)
        )
        if not folder:
            return
        source = self.project.source if self.project else None
        if not source or digest(source) != read(Path(folder) / "projet.json")["media_sha256"]:
            source, _ = QFileDialog.getOpenFileName(self, "Choisir la vidéo originale de ce projet")
        if source:
            self.open(source, folder)

    def open(self, source, dest=None, index=0):
        pr = Project(source)
        if dest:
            pr.restore(dest)
        self.stop_play()
        self.page = 0
        self.project = pr
        self.logs.clear()
        self.refresh_history()
        self.editing = False
        self.index = max(0, min(int(index), len(pr.rows) - 1))
        self.wave.zoomed = False
        self.zoom.setText(self.zoom_title())
        self.agree.setChecked(False)
        self.wavfile.clear()
        self.pick_source.setText("Changer de vidéo")
        style_property(self.pick_source, "objectName", "minor")
        self.pick_source.setIcon(icon("video", "light"))
        self.poster.load(pr)
        self.file.setText(pr.source.name)
        self.file.setToolTip(str(pr.source))
        tracks = "1 piste audio" if len(pr.tracks) == 1 else f"{len(pr.tracks)} pistes audio"
        self.details.setText(
            f"{tc(pr.length)}   ·   {pr.source.stat().st_size / 1048576:.1f} Mo   ·   {tracks}"
        )
        self.track.clear()
        for i, t in enumerate(pr.tracks):
            tags = t.get("tags", {})
            desc = tags.get("title") or tags.get("language", "")
            self.track.addItem(
                f"{i}   {t['codec_name'].upper()}    {t.get('channels', 1)} ch   {desc if desc != 'und' else ''}",
                i,
            )
        self.track.setCurrentIndex(0)
        self.ranges.clear()
        self.limit.setValue(0)
        self.count.setCurrentIndex(0)
        if dest:
            self.apply_settings()
        self.bg.setChecked((pr.incidents or pr.last).get("ambiance", True))
        self.dub.setChecked(True)
        self.clean.setChecked(False)
        self.populate()
        self.update_screen()
        self.note("Projet ouvert." if dest else "Vidéo prête pour l’analyse.")
