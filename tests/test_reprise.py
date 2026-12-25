"""Essai d'une heure avec arrêt réel après un bloc et vérification de la dernière phrase."""

import os
import signal
import subprocess as sp
import tempfile
from pathlib import Path

from tests.test_langues import ESPEAK
from videofr.atelier import BASE, digest, ff, read, save


def test():
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        speech = folder / "voix.wav"
        video = folder / "Séquence longue.mkv"
        dest = folder / "sortie"
        sp.run(
            [
                ESPEAK,
                "-v",
                "de",
                "-s",
                "135",
                "-w",
                speech,
                "Guten Morgen. Der Zug nach Berlin fährt um neun Uhr.",
            ],
            check=True,
        )
        ff(
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=128x80:r=1:d=3600",
            "-i",
            speech,
            "-filter_complex",
            "[1:a]aresample=16000,asplit=3[a][b][c];[b]adelay=178000[mid];"
            "[c]adelay=3593500[fin];[a][mid][fin]amix=inputs=3:duration=longest:normalize=0,apad=whole_dur=3600",
            "-t",
            3600,
            "-c:v",
            "libx264",
            "-c:a",
            "flac",
            video,
        )
        cmd = [BASE / "traduire", video, "--sortie", dest, "--lang", "de"]
        proc = sp.Popen(cmd, stdout=sp.PIPE, stderr=sp.STDOUT, text=True, start_new_session=True)
        for line in proc.stdout:
            print(line.strip(), flush=True)
            if "Transcrit " in line:
                os.killpg(proc.pid, signal.SIGTERM)
                break
        assert proc.wait() != 0
        assert read(dest / "audio.sha256.json") == digest(dest / "audio.wav")
        block = dest / "blocs/00000000.json"
        old = block.stat().st_mtime_ns
        sp.run(cmd, check=True)
        assert not (dest / "audio.wav").exists() and not (dest / "audio.sha256.json").exists()
        target = dest / "traduction.json"
        rows = read(target)
        print([(r["start"], r["end"], r["src"]) for r in rows])
        assert len(list((dest / "blocs").glob("*.json"))) == 20
        assert rows[-1]["end"] > 3595 and block.stat().st_mtime_ns == old
        assert sum("Berlin" in r["src"] and 171 < r["start"] < 190 for r in rows) == 1
        rows[0]["fr"] = "Bonjour, texte corrigé."
        save(target, rows)
        stamp = digest(target)
        sp.run(cmd, check=True)
        assert stamp == digest(target) and rows[0]["fr"] in (dest / "fr.txt").read_text()
        print("Reprise, correction manuelle, fin et déduplication validées.")


if __name__ == "__main__":
    test()
