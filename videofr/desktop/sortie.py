"""Options de rendu, rapports de contrôle et gestion des sorties."""

import contextlib
import subprocess as sp

from PyQt6.QtWidgets import (
    QCheckBox,
    QMessageBox,
    QPlainTextEdit,
    QRadioButton,
)

from videofr.ai_center import ENGINE
from videofr.atelier import read
from videofr.desktop.interface import (
    SingleLine,
    label,
    line,
    panel,
)
from videofr.desktop.projet_bureau import person
from videofr.qualite import PROFILES

from .fenetre import Dialog


class ExportPage:
    def export_ui(self, b):
        pane, s = panel()
        b.addWidget(pane)
        s.addWidget(label("Résultat souhaité", "h"))
        self.dub = QRadioButton(
            "Doublage français avec VO et sous-titres sélectionnables   —   double.mkv"
        )
        self.sub_only = QRadioButton("VO avec sous-titres français uniquement   —   sous-titre.mkv")
        self.dub.setChecked(True)
        self.bg = QCheckBox("Préserver les bruitages et la musique avec Demucs")
        self.bg.setChecked(True)
        self.clean = QCheckBox("Effacer les fichiers audio de travail après l’export")
        s.addWidget(self.dub)
        s.addWidget(self.sub_only)
        self.plan = label("", "info", True)
        s.addWidget(self.plan)
        self.complete_voice = self.btn("", self.review_next, "minor")
        self.fix_voice = self.btn("", self.first_incident, "minor")
        line(s, self.complete_voice, self.fix_voice, None)
        s.addWidget(self.bg)
        self.assemble = self.btn("Assembler les prises", lambda: self.run("assemblage"))
        self.start_standard = self.btn(
            "Nouvelle VF avec Estelle…", lambda: self.run("doublage"), "minor"
        )
        self.assemble.setToolTip(
            "Vérifier et monter les prises du dernier lot sans lancer de synthèse. "
            "Le montage conserve les voix enregistrées et les fichiers de travail."
        )
        self.batch_info = label("", "muted", True)
        line(s, self.assemble, (self.batch_info, 1))
        s.addWidget(self.start_standard)
        s.addWidget(self.clean)
        self.bg.toggled.connect(self.bg_changed)
        self.dub.toggled.connect(self.refresh_export)
        pane, s = panel()
        b.addWidget(pane)
        self.export_state = label("", "h", True)
        self.report = label("", "muted", True)
        self.directory = SingleLine()
        s.addWidget(self.export_state)
        s.addWidget(self.report)
        s.addWidget(self.directory)
        self.full = self.btn("Voir la VF", self.play_full, symbol="play")
        self.from_seg = self.btn("Depuis la réplique", lambda: self.play_full(True))
        self.subplay = self.btn("VO sous-titrée", self.play_sub, symbol="play")
        line(
            s,
            self.full,
            self.from_seg,
            self.subplay,
            None,
            self.btn("Contrôles", self.show_report, symbol="journal"),
            threshold=790,
        )
        self.check_vf = self.btn("Vérifier la parole", lambda: self.run("relecture"))
        self.check_vf.setToolTip(
            "Retranscrire chaque réplique de la VF encodée avec Whisper sur CPU. "
            "Ce contrôle local prend quelques minutes et ne modifie pas le film."
        )
        self.review_vf = self.btn("", self.listen_priority, "minor")
        line(s, self.check_vf, self.review_vf, None)
        line(
            b,
            self.btn("Ouvrir les résultats", self.open_folder, symbol="folder"),
            None,
            self.btn("Effacer les caches audio…", self.purge, "danger", "Trash2"),
        )
        b.addStretch()

    def bg_changed(self, *_):
        if self.project:
            self.project.reviewed.clear()
        self.refresh_export()

    def last_voice(self, name):
        last = self.project.last
        voice = last.get("voix", {}).get(name, "une piste sans réplique")
        quality = last.get("qualites", {}).get(name)
        if quality in PROFILES:
            voice += " · " + PROFILES[quality]
        return voice

    def review_next(self):
        pr = self.project
        name = min(pr.refs.keys() - pr.reviewed.keys())
        self.index = next(
            (k[1] for k in reversed(pr.previews) if k[0] == name and k[-1] == pr.profile(name)),
            next(i for i, row in enumerate(pr.rows) if person(row) == name and not row.get("muet")),
        )
        self.go(3)

    def first_incident(self):
        self.index = self.project.incidents["segments"][0] - 1
        self.go(1)

    def use_saved_batch(self):
        pr = self.project
        return bool(not pr.refs and (pr.cached_batch() or {}).get("qualites"))

    def refresh_export(self, *_):
        if self.page != 4:
            return
        pr = self.project
        people = sorted({person(r) for r in pr.rows if not r.get("muet")})
        dub = self.dub.isChecked()
        missing = sorted(set(pr.refs) - set(pr.reviewed))
        self.complete_voice.setVisible(dub and bool(missing))
        issue = pr.incidents if dub else {}
        batch = pr.cached_batch() if dub else None
        reuse = bool(batch and self.use_saved_batch())
        self.start_standard.setVisible(reuse)
        self.assemble.setVisible(bool(batch))
        self.batch_info.setVisible(bool(batch))
        if batch:
            actors = ", ".join(
                f"{p} · {ENGINE} {PROFILES[batch['qualites'][p]]}"
                if p in batch["qualites"]
                else f"{p} · Estelle"
                for p in people
            )
            self.batch_info.setText(
                "Dernier lot enregistré   ·   "
                + actors
                + "\nSans nouvelle synthèse. "
                + ("Avec ambiance." if batch["ambiance"] or self.bg.isChecked() else "Voix seule.")
            )
            changes = pr.changed_batch(batch)
            if changes:
                affected = sum(person(r) in changes and not r.get("muet") for r in pr.rows)
                self.batch_info.setText(
                    self.batch_info.text()
                    + f"\nRéférence, piste ou profil différent pour {', '.join(changes)}. "
                    f"Une nouvelle synthèse peut recalculer jusqu’à {affected} répliques."
                )
        self.fix_voice.setVisible(bool(issue.get("segments")))
        if issue.get("segments"):
            self.fix_voice.setText(f"Vérifier la réplique {issue['segments'][0]}")
        if missing:
            self.complete_voice.setText("Écouter et valider " + missing[0])
        self.bg.setEnabled(dub)
        self.plan.setText(
            (
                "Voix prévues pour une nouvelle synthèse     "
                + "     •     ".join(f"{n}   {pr.voice_label(n)}" for n in people)
                + (
                    "\nValider à l’écoute les références de " + ", ".join(missing) + "."
                    if missing
                    else ""
                )
            )
            if dub
            else "La piste parlée restera en langue originale."
        )
        self.next.setText("Créer le doublage" if dub else "Exporter les sous-titres")
        if dub and "fidele" in pr.profiles.values():
            self.plan.setText(
                self.plan.text()
                + (
                    "\nFidèle strict. Guidage acoustique obligatoire."
                    if pr.fidele_strict
                    else "\nFidèle. En cas d’échec, reprise avec le timbre seul du même extrait et contrôle des mots."
                )
            )
        if issue:
            self.next.setText("Reprendre le doublage")
            verified = issue.get("controlees", issue["conservees"])
            instruction = (
                "Essayer d’abord d’assembler les prises du dernier lot."
                if batch
                else "Garder la même référence et le même profil pour reprendre."
            )
            self.plan.setText(
                self.plan.text()
                + f"\n{verified} / {issue['prises']} prises vérifiées. {instruction}"
            )
        elif dub and pr.legacy_clips:
            self.next.setText("Reprendre le doublage")
            self.plan.setText(
                self.plan.text()
                + f"\nAncienne synthèse Qwen interrompue. {pr.legacy_clips} WAV à vérifier, aperçus compris. "
                "Pour reprendre, conserver la piste, la référence autorisée et le profil d’origine."
            )
        if reuse:
            self.next.setText("Reprendre le montage" if issue else "Assembler le dernier lot")
            self.plan.setText(
                (
                    f"{issue.get('controlees', issue['conservees'])} / {issue['prises']} prises vérifiées. "
                    if issue
                    else ""
                )
                + "L’assemblage garde les voix enregistrées. Pour générer de nouvelles prises, "
                "ouvrir Voix et réécouter la référence autorisée."
            )
        self.next.setEnabled(not (dub and missing))
        self.directory.setText(str(pr.dest))
        self.directory.setToolTip(str(pr.dest))
        exists = pr.has("double.mkv")
        self.full.setEnabled(exists)
        self.from_seg.setEnabled(pr.rendered())
        self.check_vf.setVisible(pr.rendered())
        self.review_vf.setVisible(bool(pr.priorities))
        count = len(pr.priorities)
        self.review_vf.setText("Écouter l’alerte" if count == 1 else f"Écouter les {count} alertes")
        self.subplay.setEnabled(pr.has("sous-titre.mkv"))
        state = "Sous-titres disponibles" if pr.has("sous-titre.mkv") else "Aucun export disponible"
        if exists:
            state = "Dernier doublage   /   " + (
                ", ".join(sorted({self.last_voice(n) for n in pr.last["voix"]}))
                if pr.rendered()
                else "Version antérieure ou non vérifiée"
            )
            if issue:
                state += "   ·   Le nouveau lot reste à terminer."
        self.export_state.setText(state)
        messages = [
            f"{len(pr.rows)} segments",
            f"{sum(bool(r.get('muet')) for r in pr.rows)} sans voix",
        ]
        if pr.rendered() and pr.has("ffprobe-double.json"):
            info = read(pr.dest / "ffprobe-double.json")
            messages.append(f"{info['mix']['lufs']} LUFS")
            messages.append(f"crête à {info['mix']['crete_dbfs']} dBFS")
            messages.append("avec ambiance" if pr.last["ambiance"] else "voix seule")
            pauses = sum(clip.get("pauses_ajoutees", 0) for clip in pr.clips.values())
            if pauses:
                messages.append(f"Pauses ajustées dans la VF ({pauses})")
            early = sum(bool(clip.get("fin_en_avance_s")) for clip in pr.clips.values())
            if early:
                messages.append(f"Fins de réplique en avance à vérifier dans Traduction ({early})")
            takes = pr.last.get("prises_studio", {})
            if pr.last.get("reprises_voix"):
                messages.append(
                    f"{len(pr.last['reprises_voix'])} prise(s) à réécouter après reprise"
                )
            if pr.last.get("secours_timbre"):
                messages.append(f"{len(pr.last['secours_timbre'])} avec timbre seul")
            if pr.last.get("raccords"):
                messages.append(
                    "Mots repris à vérifier aux répliques " + ", ".join(pr.last["raccords"])
                )
            if pr.last.get("nombres_a_revoir"):
                messages.append(
                    "Nombres à vérifier aux répliques "
                    + ", ".join(map(str, pr.last["nombres_a_revoir"]))
                )
            if pr.last.get("ecarts_texte"):
                messages.append(f"{len(pr.last['ecarts_texte'])} écart(s) de retranscription")
            if takes:
                count = sum(r["ecart"] for r in takes.values())
                messages.append(f"Studio · {count} à vérifier sur {len(takes)}")
        self.report.setText("    /    ".join(messages))

    def show_report(self):
        dialog = Dialog(self, "Points à contrôler", 705, 465)
        info = QPlainTextEdit()
        info.setReadOnly(True)
        files = ["controle.txt", "controle-voix.txt"]
        pr = self.project
        if pr.rendered() and pr.has("mixage_export.json"):
            with contextlib.suppress(ValueError, OSError, TypeError, KeyError):
                expected = read(pr.dest / "mixage_export.json")["fichiers"]["double.mkv"]
                for name in ("relecture-vf.txt", "relecture-source.txt"):
                    if pr.has(name):
                        with (pr.dest / name).open(encoding="utf8") as file:
                            file.readline()
                            if file.readline().strip() == f"SHA-256 {expected}":
                                files.insert(0, name)
        info.setPlainText(
            "\n".join(
                (self.project.dest / f).read_text(encoding="utf-8")
                for f in files
                if self.project.has(f)
            ).strip()
            or "Aucune alerte disponible."
        )
        dialog.box.addWidget(info)
        dialog.exec()
        dialog.deleteLater()

    def open_folder(self):
        sp.Popen(["xdg-open", str(self.project.dest)])

    def purge(self):
        batch = self.project.cached_batch()
        consequences = (
            f"Le lot de {batch['prises']} prises ne sera plus réutilisable. "
            "Une nouvelle synthèse devra recalculer les voix.\n\n"
            if batch and "prises" in batch
            else ""
        )
        if (
            QMessageBox.question(
                self,
                "Effacer les caches",
                consequences
                + "Supprimer les WAV de travail, les références temporaires, les aperçus et les pistes isolées ? Les MKV, les sous-titres, les corrections et les WAV d’origine seront conservés.",
                defaultButton=QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.run("purge")
