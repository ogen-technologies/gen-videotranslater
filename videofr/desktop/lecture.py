"""Écoute locale, suivi du curseur et arrêt des lecteurs."""

import subprocess as sp

from videofr.export import playback_origin


def subtitle_filter(folder):
    # Le SRT externe suit les repères du projet. Rétablir les PTS après incrustation.
    origin = playback_origin(folder, dub=False)
    if not origin:
        return "subtitles=fr.srt"
    shift = f"round({origin}/TB)"
    return f"setpts=PTS-{shift},subtitles=fr.srt,setpts=PTS+{shift}"


class Playback:
    def stop_play(self):
        self.play_next = None
        self.play_clock = None
        if hasattr(self, "wave"):
            self.wave.playhead = None
            self.wave.update()
        for proc in (self.player, self.decoder):
            if not proc:
                continue
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=0.5)
                except sp.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            if proc.stderr:
                proc.stderr.close()
        self.player = self.decoder = None
        if not self.proc:
            self.timer.stop()
        self.stop.hide()
        self.project_time.setVisible(self.width() >= 810)

    def play(self, path, start=0, length=0, track=0, audio=False, sub=False):
        if not path.is_file():
            raise ValueError("Fichier indisponible. Vérifier le chemin ou terminer l’export.")
        self.stop_play()
        args = [
            "ffplay",
            "-hide_banner",
            "-loglevel",
            "error",
            "-autoexit",
            "-ast",
            f"a:{track}",
            "-ss",
            str(max(0, start)),
        ]
        args += ["-sn"]
        if sub:
            args += ["-vf", subtitle_filter(path.parent)]
        if audio:
            args += ["-nodisp"]
        # FFplay peut revenir à l'image clé précédente. FFmpeg décode précisément
        # les écoutes courtes et transmet le PCM au lecteur sans WAV intermédiaire.
        if length:
            self.decoder = sp.Popen(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-xerror",
                    "-ss",
                    str(max(0, start)),
                    "-i",
                    str(path.resolve()),
                    "-map",
                    f"0:a:{track}",
                    "-af",
                    "aresample=async=1:first_pts=0",
                    "-t",
                    str(length),
                    "-c:a",
                    "pcm_s16le",
                    "-f",
                    "wav",
                    "pipe:1",
                ],
                stdout=sp.PIPE,
                stderr=sp.PIPE,
            )
            try:
                self.player = sp.Popen(
                    [
                        "ffplay",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-autoexit",
                        "-nodisp",
                        "-i",
                        "pipe:0",
                    ],
                    stdin=self.decoder.stdout,
                    stdout=sp.DEVNULL,
                    stderr=sp.PIPE,
                    text=True,
                    errors="replace",
                )
            except OSError:
                self.stop_play()
                raise
            finally:
                if self.decoder:
                    self.decoder.stdout.close()
        else:
            self.player = sp.Popen(
                [*args, str(path.resolve())],
                cwd=path.parent,
                stderr=sp.PIPE,
                stdout=sp.DEVNULL,
                text=True,
                errors="replace",
            )
        self.timer.start()
        self.stop.show()
        self.project_time.setVisible(self.width() >= 1040)
        self.note("Lecture de " + path.name)

    def original(self):
        row = self.project.rows[self.index]
        start, end = (
            (self.begin.value(), self.end.value()) if self.page == 1 else (row["start"], row["end"])
        )
        if end <= start:
            raise ValueError("La fin doit suivre le début.")
        self.play(self.project.source, start, end - start, self.project.settings["piste"])

    def stem_play(self, vocals):
        row = self.project.rows[self.index]
        file = "vocals.wav" if vocals else "no_vocals.wav"
        self.play(
            self.project.dest / "htdemucs/mix" / file,
            row["start"],
            row["end"] - row["start"],
            audio=True,
        )

    def play_full(self, here=False, one=False):
        start = length = 0
        if here:
            row = self.project.rows[self.index]
            clip = self.project.clips.get(self.index, {})
            start = max(0, clip.get("debut", row["start"]) - 0.08)
            if one:
                length = clip.get("fin", row["end"]) - start + 0.16
            start += playback_origin(self.project.dest, dub=True)
        self.play(self.project.dest / "double.mkv", start, length)

    def play_sub(self):
        self.play(
            self.project.dest / "sous-titre.mkv", track=self.project.settings["piste"], sub=True
        )
