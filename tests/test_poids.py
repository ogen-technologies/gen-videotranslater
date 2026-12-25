"""Résolution des modèles et reprise avec des fichiers minuscules, sans accès réseau."""

import hashlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from videofr import cache_voix
from videofr.installation import fetch, install
from videofr.poids import DATA, model_dir
from videofr.video import fingerprints, resume_manifest


def hashes(files):
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def populate(folder, files):
    folder.mkdir(parents=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)


class TestPoids(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.center = root / "IA partagée"
        self.speech = self.center / ".local/speech"
        self.local = root / "modeles"
        self.enterContext(patch.dict(os.environ, VIDEOFR_AI_CENTER=str(self.center)))
        self.enterContext(patch("videofr.poids.MODELS", self.local))
        self.enterContext(patch("videofr.installation.MODELS", self.local))
        self.download = self.enterContext(
            patch("videofr.installation.urlopen", side_effect=AssertionError)
        )
        self.files = {"model.bin": b"poids", "config.json": b"{}"}
        meta = {"repo": "org/test", "revision": "abc", "files": hashes(self.files)}
        self.enterContext(patch.dict(DATA, small=meta))

    def test_revision_exacte_et_repli_local(self):
        snapshots = self.speech / "huggingface/hub/models--org--test/snapshots"
        populate(snapshots / "autre", self.files)
        with self.assertRaisesRegex(ValueError, "installer.sh small"):
            model_dir("small")
        shared = snapshots / "abc"
        populate(shared, self.files)
        (shared / "README.md").write_text("Métadonnées du dépôt")
        install("small")
        self.assertFalse(self.local.exists())
        before = fingerprints("small")
        populate(self.local / "small", self.files)
        self.assertEqual(model_dir("small"), shared)
        (shared / "model.bin").write_bytes(b"faux!")
        self.assertEqual(model_dir("small"), self.local / "small")
        self.assertEqual(fingerprints("small"), before)

    def test_cache_incomplet_jamais_modifie(self):
        shared = self.speech / "models/small"
        populate(shared, {"model.bin": b"incomplet"})
        self.download.side_effect = lambda url, timeout: io.BytesIO(self.files[Path(url).name])
        install("small")
        self.assertEqual(model_dir("small"), self.local / "small")
        self.assertEqual((shared / "model.bin").read_bytes(), b"incomplet")
        self.assertFalse((shared / "config.json").exists())

    def test_empreinte_absente_refuse_le_modele_et_le_telechargement(self):
        shared = self.speech / "models/small"
        populate(shared, self.files)
        with patch.dict(DATA["small"]["files"], {"config.json": ""}):
            with self.assertRaises(ValueError):
                model_dir("small")
            with self.assertRaisesRegex(ValueError, "Empreinte manquante"):
                fetch("https://example.invalid/config.json", self.local / "config.json", "")
        self.download.assert_not_called()
        self.assertFalse(self.local.exists())

    def test_estelle_suit_le_changement_de_centre(self):
        files = {Path(name).name: name.encode() for name in cache_voix.REV}
        self.enterContext(patch.dict(DATA, estelle={"files": hashes(files)}))
        self.enterContext(patch.object(cache_voix, "CACHE", self.local / "hf"))
        for root in (self.center, self.center.parent / "autre"):
            os.environ["VIDEOFR_AI_CENTER"] = str(root)
            shared = root / ".local/speech/models/estelle"
            populate(shared, files)
            self.assertEqual(cache_voix.init(), hashes(files))
            for name in files:
                (link,) = cache_voix.CACHE.rglob(name)
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.resolve(), shared / name)

    def test_reprise_ct2_sans_poids_torch(self):
        tokenizer = {"tokenizer.json": b"jetons"}
        source = DATA["nllb"]["files"]["pytorch_model.bin"]
        spec = {**hashes(tokenizer), "pytorch_model.bin": source}
        self.enterContext(patch.dict(DATA["nllb"], files=spec))
        self.enterContext(patch.dict(DATA["nllb-int8"], files=hashes(self.files)))
        populate(self.local / "nllb", tokenizer)
        populate(self.local / "nllb-int8", self.files)
        current = fingerprints("nllb", "nllb-int8")
        with self.assertRaises(ValueError):
            model_dir("nllb")
        old = {
            "parametres": {"traduction": "ct2"},
            "modeles": {**current, "nllb/pytorch_model.bin": source},
        }
        self.assertEqual(resume_manifest(old)["modeles"], current)
        self.assertIn("nllb/pytorch_model.bin", old["modeles"])
        old["modeles"]["nllb/pytorch_model.bin"] = "modifié"
        self.assertNotEqual(resume_manifest(old)["modeles"], current)

    def test_reprise_torch_uniquement_si_equivalent(self):
        source = {"nllb/pytorch_model.bin": DATA["nllb"]["files"]["pytorch_model.bin"]}
        old = {"parametres": {"traduction": "torch"}, "modeles": source}
        compact = {"nllb/model.safetensors": DATA["nllb"]["safetensors_sha256"]}
        self.assertEqual(resume_manifest(old)["modeles"], compact)
        source["nllb/pytorch_model.bin"] = "autre"
        self.assertNotEqual(resume_manifest(old)["modeles"], compact)


if __name__ == "__main__":
    unittest.main()
