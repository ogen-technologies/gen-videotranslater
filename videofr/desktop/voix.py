"""Attribution des voix et préparation des références autorisées."""

import time
from collections import Counter
from pathlib import Path

from PyQt6.QtCore import (
    QSignalBlocker,
    Qt,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QLineEdit,
)

from videofr.ai_center import require_clone
from videofr.desktop.interface import (
    Profiles,
    choices,
    label,
    line,
    panel,
    seconds,
    select,
    tc,
)
from videofr.desktop.projet_bureau import person, suggest_excerpt
from videofr.qualite import DESCRIPTIONS, PROFILES
from videofr.texte import stamp

from .signal_audio import Wave
from .theme import style_property


class VoicePage:
    def voice_ui(self, b):
        self.speaker = choices()
        self.speaker.setMinimumWidth(202)
        self.speaker.setAccessibleName("Intervenant à doubler")
        self.voice_state = label("", "field", True)
        self.revert = self.btn("Rétablir Estelle", self.reset_voice)
        line(b, "Intervenant", self.speaker, (self.voice_state, 1), self.revert)
        self.mapping = label("", "muted", True)
        b.addWidget(self.mapping)
        self.speaker.currentIndexChanged.connect(self.switch_speaker)

        pane, s = panel(pad=16, space=8)
        b.addWidget(pane)
        self.origin = choices([("video", "Extrait vidéo"), ("file", "Fichier WAV")])
        self.origin.setAccessibleName("Origine de la référence")
        self.extract_voice = self.btn("Séparer le fond", self.switch_reference_track)
        self.stem = label("", "muted", True)
        self.suggest = self.btn("Suggérer un extrait", self.suggest_region, "minor")
        self.suggest.setToolTip(
            "Chercher environ huit secondes de répliques proches et attribuées à cette seule voix."
        )
        line(
            s,
            label("Référence", "h"),
            self.origin,
            (self.stem, 1),
            self.extract_voice,
            self.suggest,
            threshold=760,
        )
        self.video_part, v = panel("plain", 0, 8)
        self.wave = Wave()
        v.addWidget(self.wave)
        self.left, self.clip_duration = seconds(), seconds(3, 20)
        self.left.setAccessibleName("Début de l’extrait en secondes")
        self.clip_duration.setAccessibleName("Durée de l’extrait en secondes")
        self.clip_duration.setValue(10)
        self.end_text = label("", "muted")
        self.zoom = self.btn("Zoom +", self.zoom_wave)
        self.zoom.setToolTip("Agrandir la sélection ou revenir à la vue d’ensemble")
        self.center = self.btn("Réplique", self.center_voice)
        self.center.setToolTip("Revenir à la réplique sélectionnée dans Traduction")
        self.audition = self.btn("Écouter", self.listen_ref, symbol="play")
        line(
            v,
            "Début",
            self.left,
            "Durée",
            self.clip_duration,
            self.end_text,
            None,
            self.zoom,
            self.center,
            self.audition,
            threshold=845,
        )
        s.addWidget(self.video_part)
        self.wav_part, z = panel("plain", 0)
        self.wavfile = QLineEdit()
        self.wavfile.setReadOnly(True)
        self.wavfile.setPlaceholderText("Déposer un WAV ici. De 3 à 20 s seront utilisées.")
        self.listen_file = self.btn("Écouter", self.listen_ref, symbol="play")
        line(z, (self.wavfile, 1), self.btn("Choisir le WAV…", self.pick_wave), self.listen_file)
        s.addWidget(self.wav_part)
        self.selection_hint = label("", "muted", True)
        s.addWidget(self.selection_hint)

        pane, s = panel(pad=16, space=8)
        b.addWidget(pane)
        self.access = label("", "ok", True)
        self.recheck = self.btn("Revérifier", lambda: self.refresh_voice(refresh=True))
        self.access.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line(s, label("Qualité du clonage", "h"), (self.access, 1), self.recheck)
        self.quality = Profiles()
        self.quality.chosen.connect(lambda mode: self.safe(lambda: self.choose_quality(mode)))
        s.addWidget(self.quality)
        self.explain = label("", "muted", True)
        s.addWidget(self.explain)
        self.voice_rescue = QCheckBox(
            "En cas d’échec, réessayer avec le timbre seul du même extrait"
        )
        self.voice_rescue.setToolTip(
            "Pour toutes les voix en profil Fidèle. La reprise conserve le timbre de la référence "
            "et peut modifier l’intonation. Les mots sont contrôlés localement."
        )
        self.voice_rescue.toggled.connect(self.toggle_rescue)
        s.addWidget(self.voice_rescue)
        self.weights = label("", "notice", True)
        s.addWidget(self.weights)
        self.agree = QCheckBox(
            "J’ai l’accord explicite et licite de cette personne pour reproduire sa voix."
        )
        self.qwen_ready = False
        self.apply_ref = self.btn("Cloner et écouter", self.clone_preview, "primary", "AudioLines")
        consent, foot = panel("plain", 0, 2)
        foot.addWidget(self.agree)
        self.activation = label("", "muted", True)
        foot.addWidget(self.activation)
        line(s, (consent, 1), self.apply_ref, threshold=830)
        b.addStretch()
        self.left.valueChanged.connect(self.changed_clip)
        self.clip_duration.valueChanged.connect(self.changed_clip)
        self.wave.selection.connect(self.region)
        self.wave.level.connect(self.wave_warning)
        self.origin.currentIndexChanged.connect(self.change_origin)
        self.agree.toggled.connect(self.enable_ref)

    def fill_speakers(self):
        names = Counter(person(r) for r in self.project.rows)
        with QSignalBlocker(self.speaker):
            self.speaker.clear()
            for name, total in sorted(names.items()):
                self.speaker.addItem(
                    f"{name}   ·   {total} réplique{'s' if total > 1 else ''}", name
                )
            select(self.speaker, person(self.project.rows[self.index]))
        self.switch_speaker()

    def switch_speaker(self, *_):
        if self.page != 2:
            return
        pr = self.project
        self.stop_play()
        name = self.speaker.currentData()
        if person(pr.rows[self.index]) != name:
            matches = [i for i, r in enumerate(pr.rows) if person(r) == name]
            self.index = next((i for i in matches if not pr.rows[i].get("muet")), matches[0])
        self.wavfile.clear()
        previous = pr.previous_profiles.get(name, pr.last.get("qualites", {}).get(name))
        mode = pr.profiles.get(name, previous if previous in PROFILES else "rapide")
        self.quality.select(mode)
        self.explain.setText(DESCRIPTIONS[mode])
        with QSignalBlocker(self.voice_rescue):
            self.voice_rescue.setChecked(not pr.fidele_strict)
        self.voice_rescue.setVisible(mode == "fidele")
        spec = pr.refs.get(name, ("", None))[0]
        self.origin.setCurrentIndex(int(bool(spec and not spec.startswith("@"))))
        if spec.startswith("@"):
            self.region(*map(float, spec[1:].split(",")), center=True)
        elif not spec and (previous_region := pr.previous_region(name)):
            self.region(*previous_region, center=True)
            self.note(
                "Repères du dernier essai restaurés. Réécouter l’extrait et vérifier l’accord."
            )
        else:
            self.center_voice()
            self.wavfile.setText(spec)
        self.change_origin()
        self.refresh_voice()

    def toggle_rescue(self, enabled):
        self.project.set_strict(not enabled)
        self.note(
            "Fidèle avec reprise et contrôle des mots."
            if enabled
            else "Fidèle strict. Le guidage acoustique reste obligatoire."
        )

    def choose_quality(self, mode):
        name = self.speaker.currentData()
        self.explain.setText(DESCRIPTIONS[mode])
        self.voice_rescue.setVisible(mode == "fidele")
        if name in self.project.refs:
            self.project.change_quality(name, mode)
            self.refresh_voice()
        self.enable_ref()

    def zoom_wave(self):
        self.wave.zoomed = not self.wave.zoomed
        self.zoom.setText(self.zoom_title())
        self.draw_wave(True)

    def zoom_title(self):
        return ("Zoom " if self.width() >= 1040 else "") + ("−" if self.wave.zoomed else "+")

    def suggest_region(self):
        start, length = suggest_excerpt(self.project.rows, self.index, self.project.limit)
        self.region(start, length, center=True)
        self.note("Extrait proposé à partir des répliques. Vérifier la voix à l’écoute.")

    def wave_warning(self, text):
        self.level_warning = text
        if self.page == 2:
            self.selection_message()

    def refresh_voice(self, refresh=False):
        pr = self.project
        name = self.speaker.currentData()
        ref = pr.refs.get(name, ("", None))[0]
        detail = ""
        if ref.startswith("@"):
            start, size = map(float, ref[1:].split(","))
            detail = f" de {tc(start)} à {tc(start + size)}"
        elif ref:
            detail = "  /  " + Path(ref).name
        self.voice_state.setText("Voix active   ·   " + pr.voice_label(name) + detail)
        self.revert.setVisible(name in pr.refs)
        speakers = sorted(set(map(person, pr.rows)))
        self.mapping.setVisible(len(speakers) > 1)
        self.mapping.setText("     •     ".join(f"{n}   {pr.voice_label(n)}" for n in speakers))
        if pr.separated():
            self.extract_voice.setText(
                "Utiliser l’original" if pr.use_stems() else "Utiliser la voix isolée"
            )
            self.extract_voice.setToolTip(
                "Change la source de tous les extraits vidéo. Réécouter ces voix avant l’export."
            )
        else:
            self.extract_voice.setText("Séparer le fond")
            self.extract_voice.setToolTip(
                "Isoler les voix de la vidéo sur CPU avec Demucs. Cette opération peut être longue."
            )
        self.stem.setText("Voix isolées" if pr.use_stems() else "Piste d’origine")
        try:
            python = require_clone(refresh=refresh)
        except (ValueError, OSError) as exc:
            self.qwen_ready = False
            self.weights.setText(str(exc))
            self.access.setText("Moteur vocal à vérifier")
            style_property(self.access, "objectName", "notice")
            self.access.setToolTip("")
            self.agree.setChecked(False)
        else:
            self.qwen_ready = True
            self.weights.clear()
            style_property(self.access, "objectName", "ok")
            self.access.setText("AI-Center   ·   Qwen3-TTS prêt sur CPU")
            self.access.setToolTip(str(python))
        self.quality.setVisible(self.qwen_ready)
        self.explain.setVisible(self.qwen_ready)
        self.voice_rescue.setVisible(self.qwen_ready and self.quality.current() == "fidele")
        self.weights.setVisible(not self.qwen_ready)
        self.recheck.setVisible(not self.qwen_ready)
        self.enable_ref()
        self.draw_wave(True)

    def enable_ref(self, *_):
        if self.page != 2 or not self.project:
            return
        name = self.speaker.currentData()
        video = self.origin.currentIndex() == 0
        source_ok = self.project.limit >= 3 if video else bool(self.wavfile.text())
        has_dialogue = any(person(r) == name and not r.get("muet") for r in self.project.rows)
        enabled = self.qwen_ready and source_ok and has_dialogue
        self.listen_file.setEnabled(bool(self.wavfile.text()))
        self.audition.setEnabled(self.project.limit >= 3)
        self.agree.setEnabled(enabled)
        self.apply_ref.setEnabled(enabled and self.agree.isChecked())
        style_property(self.next, "secondary", name in self.project.refs)
        self.next.setVisible(not self.agree.isChecked() and not self.proc)
        self.next.setText(
            "Passer à l’écoute" if name in self.project.refs else "Continuer avec Estelle"
        )
        if not has_dialogue:
            hint = "Cette personne n’a aucune réplique à doubler."
        elif not source_ok:
            hint = (
                "Choisir un fichier WAV de 3 s minimum."
                if not video
                else "Extrait trop court. Choisir un WAV."
            )
        elif self.agree.isChecked():
            hint = f"Tester {PROFILES[self.quality.current()]} sur la réplique {self.index + 1} de {name}."
        elif name in self.project.refs:
            previous = self.project.refs[name][0]
            if previous == self.reference_spec():
                hint = "La référence active est conservée pour cette session."
            else:
                hint = "Nouvelle sélection. La référence précédente reste active jusqu’au prochain clonage."
        else:
            hint = "Sans référence autorisée, la voix standard Estelle reste active."
        self.activation.setText(hint)

    def toggle_reference(self):
        video = self.origin.currentIndex() == 0
        self.video_part.setVisible(video)
        self.wav_part.setVisible(not video)
        self.selection_hint.setVisible(video)
        self.stem.setVisible(video)
        self.suggest.setVisible(video)
        self.extract_voice.setVisible(video)

    def switch_reference_track(self):
        pr = self.project
        if not pr.separated():
            self.run("isoler")
            return
        self.stop_play()
        self.agree.setChecked(False)
        pr.choose_track(not pr.use_stems())
        self.refresh_voice()
        self.note("Source changée. Réécouter les voix issues de la vidéo avant l’export.")

    def change_origin(self, *_):
        self.stop_play()
        self.toggle_reference()
        self.agree.setChecked(False)
        self.enable_ref()

    def center_voice(self):
        row = self.project.rows[self.index]
        self.region(row["start"], min(20, max(3, row["end"] - row["start"])), True)

    def region(self, start, size, center=False):
        if self.play_clock:
            self.stop_play()
        cap = self.project.limit
        with QSignalBlocker(self.left), QSignalBlocker(self.clip_duration):
            self.left.setMaximum(max(0, cap - 3))
            self.left.setValue(start)
            self.clip_duration.setMaximum(max(3, min(20, cap - self.left.value())))
            self.clip_duration.setValue(size)
        self.agree.setChecked(False)
        self.enable_ref()
        self.draw_wave(center)

    def changed_clip(self, *_):
        self.region(self.left.value(), self.clip_duration.value())

    def signal_source(self):
        if self.project.use_stems():
            return self.project.dest / "htdemucs/mix/vocals.wav", 0
        return self.project.source, self.track.currentData()

    def draw_wave(self, center=False):
        start, size = self.left.value(), self.clip_duration.value()
        self.end_text.setText("Fin  " + stamp(start + size).removeprefix("00:")[:-1])
        self.end_text.setToolTip(f"{start + size:.3f} s")
        self.selection_message()
        self.wave.show_region(*self.signal_source(), start, size, self.project.limit, center)

    def selection_message(self):
        start, size = self.left.value(), self.clip_duration.value()
        other = {
            person(r) for r in self.project.rows if r["start"] < start + size and r["end"] > start
        }
        hint = "Glisser les repères pour isoler 3 à 20 secondes de voix seule."
        alert = True
        if other - {self.speaker.currentData()}:
            hint = (
                "Une autre voix est indiquée ici. Vérifier les intervenants et ajuster l’extrait."
            )
        elif not other:
            hint = "Aucune parole transcrite ici. Écouter la plage avant de la retenir."
        elif self.level_warning:
            hint = self.level_warning
        else:
            alert = False
        style_property(self.selection_hint, "alert", bool(alert))
        self.selection_hint.setText(hint)

    def pick_wave(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Référence autorisée", str(Path.home()), "Audio WAV (*.wav *.WAV)"
        )
        if path:
            self.wavfile.setText(path)
            self.agree.setChecked(False)
            self.enable_ref()

    def listen_ref(self):
        if self.origin.currentIndex() == 0:
            src, track = self.signal_source()
            self.play(src, self.left.value(), self.clip_duration.value(), track, audio=True)
            self.play_clock = (time.monotonic(), self.left.value(), self.clip_duration.value())
        else:
            self.play(Path(self.wavfile.text()), length=20, audio=True)

    def reference_spec(self):
        return (
            f"@{self.left.value()},{self.clip_duration.value()}"
            if self.origin.currentIndex() == 0
            else self.wavfile.text()
        )

    def assign(self):
        name = self.speaker.currentData()
        self.project.assign(
            name, self.reference_spec(), self.agree.isChecked(), self.quality.current()
        )
        self.agree.setChecked(False)
        self.refresh_voice()
        self.note(f"Référence attribuée à {name}. Valider l’aperçu à l’étape suivante.")

    def clone_preview(self):
        self.assign()
        pr = self.project
        name = self.speaker.currentData()
        if pr.rows[self.index].get("muet"):
            self.index = next(
                i for i, row in enumerate(pr.rows) if person(row) == name and not row.get("muet")
            )
        self.go(3)
        self.try_voice()

    def reset_voice(self):
        name = self.speaker.currentData()
        self.project.reset_voice(name)
        self.switch_speaker()
        self.note(f"{name} utilise Estelle.")
