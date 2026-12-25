"""Écoute comparée des pistes et validation des prises."""

import re
from pathlib import Path

from PyQt6.QtCore import (
    QSignalBlocker,
    Qt,
)
from PyQt6.QtWidgets import (
    QSizePolicy,
)

from videofr.atelier import digest, duration, read
from videofr.desktop.interface import (
    Profiles,
    choices,
    fields,
    icon_button,
    label,
    line,
    panel,
    tc,
)
from videofr.desktop.projet_bureau import LANGS, person
from videofr.qualite import DESCRIPTIONS, PROFILES, VARIANTS
from videofr.synthese import speech_text


class ComparePage:
    def compare_ui(self, b):
        self.chapters = choices()
        self.chapters.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.chapters.activated.connect(
            lambda _: self.chosen.setCurrentIndex(self.chapters.currentData())
        )
        self.chapters.setAccessibleName("Aller à un passage")
        self.chosen = choices()
        self.chosen.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.chosen.currentIndexChanged.connect(self.choose_preview)
        self.chosen.setAccessibleName("Réplique à comparer")
        fields(b, ("Passage", self.chapters), ("Réplique", self.chosen))
        pane, s = panel(pad=20, space=12)
        b.addWidget(pane)
        self.prev_line = icon_button(
            "ChevronLeft", "Réplique précédente", lambda: self.safe(lambda: self.step_line(-1))
        )
        self.next_line = icon_button(
            "ChevronRight", "Réplique suivante", lambda: self.safe(lambda: self.step_line(1))
        )
        self.prev_line.setToolTip("Alt + flèche gauche")
        self.next_line.setToolTip("Alt + flèche droite")
        self.compare_title = label("", "h", True)
        line(s, (self.compare_title, 1), self.prev_line, self.next_line, threshold=0)
        self.src_text = label("", "copy", True)
        s.addWidget(self.src_text)
        self.standalone = self.btn("Voix isolée", lambda: self.stem_play(True), symbol="play")
        self.ambient = self.btn("Fond seul", lambda: self.stem_play(False), symbol="play")
        original = self.btn("Écouter la VO", self.original, "minor", symbol="play")
        original.setToolTip("Alt+V")
        line(
            s,
            original,
            self.standalone,
            self.ambient,
            None,
            self.btn("Corriger le texte", lambda: self.go(1), symbol="Pencil"),
            threshold=760,
        )
        pane, s = panel(pad=20, space=12)
        b.addWidget(pane)
        self.french_title = label("", "h", True)
        self.spoken = label("", "copy", True)
        self.subbed = label("", "muted", True)
        self.test_voice = self.btn("Créer et écouter l’aperçu", self.try_voice, "primary")
        self.replay = self.btn("Réécouter la VF", self.play_preview, "minor", symbol="play")
        self.replay.setToolTip("Alt+F")
        self.accept = self.btn("Valider cette voix", self.accept_voice, "minor", "Check")
        self.hear_ref = self.btn("Référence", self.listen_assigned, symbol="play")
        self.ab = self.btn("Rapide puis Fidèle", self.listen_pair, symbol="play")
        self.ab.setToolTip(
            "Écouter les deux prises de cette phrase sans modifier le profil sélectionné."
        )
        self.edit_ref = self.btn("Régler la voix", lambda: self.go(2))
        line(s, (self.french_title, 1), self.hear_ref, self.edit_ref)
        s.addWidget(self.spoken)
        s.addWidget(self.subbed)
        self.compare_modes = Profiles()
        self.compare_modes.chosen.connect(
            lambda mode: self.safe(lambda: self.compare_profile(mode))
        )
        s.addWidget(self.compare_modes)
        self.test_hint = label("", "info", True)
        s.addWidget(self.test_hint)
        line(s, self.test_voice, self.replay, self.ab, None, self.accept, threshold=760)
        self.mixed = self.btn("Mix VF exporté", lambda: self.play_full(True, True), symbol="play")
        self.from_here = self.btn("Lire la VF depuis cette phrase", lambda: self.play_full(True))
        self.mix_warning = label("", "info", True)
        b.addWidget(self.mix_warning)
        self.next_issue = self.btn("Alerte suivante", self.listen_priority)
        line(b, self.mixed, self.from_here, self.next_issue, None)
        b.addStretch()

    def fill_comparison(self):
        self.chapters.clear()
        previous = None
        with QSignalBlocker(self.chosen):
            self.chosen.clear()
            for i, r in enumerate(self.project.rows):
                group = person(r), r["lang"]
                if group != previous:
                    self.chapters.addItem(
                        f"{tc(r['start'])}     {LANGS[r['lang']]}     {person(r)}",
                        i,
                    )
                    previous = group
                self.chosen.addItem(
                    f"{i + 1}  /  {len(self.project.rows)}     {tc(r['start'])}  –  {tc(r['end'])}     {person(r)}",
                    i,
                )
                self.chosen.setItemData(i, r["fr"], Qt.ItemDataRole.ToolTipRole)
            self.chosen.setCurrentIndex(self.index)
        self.update_comparison()

    def choose_preview(self, i):
        if self.page == 3 and i >= 0:
            self.stop_play()
            self.index = i
            self.update_comparison()

    def step_line(self, n):
        self.chosen.setCurrentIndex(max(0, min(self.chosen.count() - 1, self.index + n)))

    def listen_priority(self):
        indexes = sorted(self.project.priorities)
        if not indexes or not self.project.rendered():
            return
        after = self.index if self.page == 3 else -1
        self.index = next((i for i in indexes if i > after), indexes[0])
        self.go(3)
        self.play_full(True, True)

    def preview_key(self, mode=None):
        pr = self.project
        name = person(pr.rows[self.index])
        ref = pr.refs.get(name)
        stems = bool(ref and ref[0].startswith("@") and pr.use_stems())
        return (
            name,
            self.index,
            pr.version,
            ref,
            stems,
            self.bg.isChecked(),
            mode or pr.profile(name),
        )

    def remember_takes(self):
        pr = self.project
        report = read(pr.dest / "apercu.json")
        current = self.preview_key()[-1]
        takes = report["prises"]
        expected = {"rapide", "fidele"} if current == "studio" else {current}
        if set(takes) != expected or report["prise"] not in expected:
            raise ValueError("Aperçu incohérent. Relancer la synthèse.")
        results = {}
        for mode, name in takes.items():
            if not re.fullmatch(r"[a-f0-9]{64}\.wav", name):
                raise ValueError("Clip d’aperçu incorrect.")
            path = pr.dest / "clips" / name
            results[self.preview_key(mode)] = (path, digest(path), {})
        path, sha, _ = results[self.preview_key(report["prise"])]
        if report["sha256"] != sha or digest(pr.dest / "apercu.wav") != sha:
            raise ValueError("Le fichier de préécoute a changé. Regénérer l’aperçu.")
        results[self.preview_key()] = (path, sha, report)
        pr.previews.update(results)

    def preview_ready(self, mode=None):
        key = self.preview_key(mode)
        take = self.project.previews.get(key)
        if not take:
            return False
        if not take[0].is_file() or digest(take[0]) != take[1]:
            self.project.previews.pop(key)
            self.project.reviewed.pop(key[0], None)
            return False
        return True

    def compare_profile(self, mode):
        self.stop_play()
        name = person(self.project.rows[self.index])
        self.project.change_quality(name, mode)
        self.update_screen()
        if self.preview_ready():
            self.play_preview()
        else:
            self.note(f"{PROFILES[mode]} sélectionné pour {name}. Créer l’aperçu pour l’écouter.")

    def listen_assigned(self):
        name = person(self.project.rows[self.index])
        spec, sha = self.project.refs[name]
        if spec.startswith("@"):
            start, size = map(float, spec[1:].split(","))
            src, track = self.signal_source()
            self.play(src, start, size, track, audio=True)
        else:
            path = Path(spec)
            if digest(path) != sha:
                raise ValueError("Le fichier de référence a changé. Le sélectionner à nouveau.")
            self.play(path, length=20, audio=True)

    def update_comparison(self):
        pr = self.project
        r = pr.rows[self.index]
        self.prev_line.setEnabled(self.index > 0)
        self.next_line.setEnabled(self.index < len(pr.rows) - 1)
        self.chapters.setCurrentIndex(
            max(i for i in range(self.chapters.count()) if self.chapters.itemData(i) <= self.index)
        )
        name = person(r)
        silent = r.get("muet", False)
        clone = name in pr.refs and not silent
        length_text = f"{r['end'] - r['start']:.2f} s".replace(".", ",")
        self.compare_title.setText(
            f"Original   ·   {LANGS[r['lang']]}   ·   {name}   ·   {length_text}"
        )
        self.src_text.setText(r["src"])
        self.french_title.setText(
            "Français   ·   " + ("Sans voix" if silent else pr.voice_label(name)) + "   ·   " + name
        )
        self.spoken.setText("Réplique exclue du doublage." if silent else speech_text(r))
        self.subbed.setText("Sous-titre   ·   " + r["fr"])
        self.subbed.setVisible(bool(silent or speech_text(r) != r["fr"]))
        self.standalone.setVisible(pr.has("htdemucs/mix/vocals.wav"))
        self.ambient.setVisible(pr.has("htdemucs/mix/no_vocals.wav"))
        self.hear_ref.setVisible(clone)
        self.compare_modes.setVisible(clone)
        ready = self.preview_ready()
        if clone:
            self.compare_modes.select(pr.profile(name))
            self.compare_modes.available(
                {
                    m: duration(pr.previews[self.preview_key(m)][0])
                    for m in PROFILES
                    if self.preview_ready(m)
                }
            )
        self.ab.setVisible(bool(clone and all(self.preview_ready(m) for m in VARIANTS)))
        self.test_voice.setEnabled(not silent)
        self.test_voice.setVisible(not ready and not silent)
        self.test_voice.setText(
            "Créer et écouter l’aperçu"
            if not clone
            else f"Créer l’aperçu {PROFILES[pr.profile(name)]}"
        )
        self.replay.setVisible(ready)
        self.replay.setEnabled(ready)
        self.accept.setVisible(not silent)
        self.accept.setEnabled(ready and name not in pr.reviewed)
        self.accept.setText("Voix validée" if name in pr.reviewed else "Valider cette voix")
        self.mixed.setVisible(pr.rendered())
        self.from_here.setVisible(pr.rendered())
        alerts = sorted(pr.priorities)
        self.next_issue.setVisible(len(alerts) > 1 or bool(alerts and self.index not in alerts))
        self.mix_warning.setVisible(self.index in pr.priorities)
        if self.index in pr.priorities:
            heard = pr.priorities[self.index] or "aucun mot reconnu"
            self.mix_warning.setText(
                f"VF exportée · Alerte {alerts.index(self.index) + 1} / {len(alerts)}\n"
                f"Reconnaissance automatique — {heard}\nComparer avec la VO avant toute correction."
            )
        message = (
            DESCRIPTIONS[pr.profile(name)]
            if clone
            else "L’aperçu fait entendre le texte français seul, à vitesse naturelle."
        )
        if ready:
            path, _, report = pr.previews[self.preview_key()]
            length = duration(path)
            room = r["end"] - r["start"]
            message = f"Aperçu de {length:.2f} s pour {room:.2f} s à l’image.".replace(".", ",", 2)
            if report.get("timbre_seul"):
                message += " Reprise avec le timbre seul du même extrait. Vérifier l’intonation."
            elif report.get("repris"):
                message += " Prise obtenue après un nouvel essai. Vérifier les mots à l’écoute."
            if report.get("ecart_texte"):
                message += " Des mots diffèrent à la retranscription."
            if "ecart" in report:
                message += f" Studio a retenu la prise {PROFILES[report['prise']]}."
                if report["ecart"]:
                    message += (
                        " Des mots diffèrent à la retranscription. Vérifier la phrase à l’écoute."
                    )
            if length > 1.25 * room:
                message += " Vérifier la longueur du texte oral. Le montage utilisera d’abord les pauses disponibles."
        if silent:
            message = "Cette réplique restera sous-titrée. Pour la doubler, décocher « Sans voix » dans Traduction."
        elif clone:
            if name in pr.reviewed:
                message += f" Profil validé pour {name}."
            elif ready:
                message += f" Valider ce profil pour toutes les répliques de {name}."
            else:
                message += " Écouter et valider ce profil avant l’export."
        else:
            message += " Estelle est une voix standard."
        if pr.rendered():
            message += " Mix exporté avec " + self.last_voice(name) + "."
        elif pr.has("double.mkv"):
            message += " Le mix précédent doit être actualisé."
        self.test_hint.setText(message)

    def try_voice(self):
        self.run("aperçu")

    def play_preview(self):
        if not self.preview_ready():
            raise ValueError("Créer l’aperçu pour cette réplique.")
        self.play(self.project.previews[self.preview_key()][0], audio=True)
        self.note(
            f"Lecture de la VF   ·   {self.project.voice_label(person(self.project.rows[self.index]))}"
        )

    def listen_pair(self, mode="rapide"):
        if not self.preview_ready(mode):
            raise ValueError("Recréer les prises avec le profil Studio.")
        self.play(self.project.previews[self.preview_key(mode)][0], audio=True)
        if mode == "rapide":
            self.play_next = lambda: self.listen_pair("fidele")
        position = 1 if self.play_next else 2
        self.note(f"Comparaison {position}/2   ·   {PROFILES[mode]}")

    def accept_voice(self):
        if not self.preview_ready():
            raise ValueError("Cette réplique nécessite un nouvel aperçu.")
        key = self.preview_key()
        self.project.reviewed[key[0]] = (key, self.project.previews[key][1])
        self.update_screen()
        self.note(f"Voix validée pour {key[0]}.")

    def check_reviewed(self):
        pr = self.project
        for name in pr.refs.keys() & pr.reviewed.keys():
            approved, sha = pr.reviewed[name]
            take = pr.previews.get(approved)
            if (
                not take
                or not take[0].is_file()
                or digest(take[0]) != sha
                or approved[-1] != pr.profile(name)
                or approved[2] != pr.version
                or approved[3] != pr.refs[name]
                or (approved[3][0].startswith("@") and approved[4] != pr.use_stems())
            ):
                pr.reviewed.pop(name)
                pr.previews.pop(approved, None)
                self.refresh_export()
                raise ValueError(
                    f"L’aperçu validé pour {name} a changé. Le recréer à l’étape Écoute."
                )
