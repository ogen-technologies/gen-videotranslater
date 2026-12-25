# Contribuer à VideoFR

Les contributions au code de VideoFR sont publiées sous [GPL-3.0-only](LICENSE). Pour proposer une correction, ouvrez une branche à partir de `main` et décrivez dans votre demande de fusion comment reproduire le problème et vérifier le résultat.

Le bureau et les moteurs communiquent par des commandes et des fichiers de projet. Préserver les lanceurs, la reprise des projets et les contrôles d’intégrité lors d’un changement de module. Le [guide d’architecture](docs/architecture.md) décrit les responsabilités.

## Vérifier une modification

Les tests unitaires s’exécutent sous Linux avec Python 3.11 ou supérieur, FFmpeg, libseccomp, NumPy et PyQt6 avec SVG. Sur Ubuntu, ajoutez `python3-numpy` aux [prérequis du bureau](docs/installation.md). Ils génèrent leurs médias dans des dossiers temporaires. Ils ne nécessitent ni modèle installé ni session graphique.

```bash
for f in bureau traduire voir-vf installer.sh scripts/distribution.sh; do bash -n "$f"; done
python3 -m compileall -q run.py videofr tests
python3 -B -m unittest tests.test_local tests.test_poids tests.test_synthese tests.test_bureau tests.test_distribution tests.test_rythme
```

Si NumPy et Qt sont dans des environnements distincts, exécuter `tests.test_bureau` avec le Python du bureau et les cinq autres modules avec `.venv/bin/python`. Les réglages de Ruff sont dans `pyproject.toml`.

```bash
ruff check run.py videofr tests
ruff format --check run.py videofr tests
```

Pour une évolution de l’interface, vérifier la navigation à la souris et au clavier, le redimensionnement, l’annulation, les erreurs, les écrans sans modèle et les mises en page étroites. Joindre des captures sur données synthétiques.

## Parcours complets facultatifs

Installer `espeak-ng` ou définir `ESPEAK` avec le chemin du binaire. Les parcours utilisent les modèles réels et des médias synthétiques. Le test de durée assemble 110 répliques. Le test de reprise interrompt un traitement et contrôle la reprise sur une heure de vidéo.

```bash
bash installer.sh complet turbo
python3 -B -m tests.test_parcours
python3 -B -m tests.test_langues
python3 -B -m tests.test_reprise
.venv/bin/python -B -m tests.test_duree
```

Avec AI-Center et le moteur vocal disponibles, vérifier également les profils Rapide, Fidèle et Studio.

```bash
bash installer.sh reference
python3 -B -m tests.test_parcours --ai-center
python3 -B -m tests.test_parcours --fidele
python3 -B -m tests.test_parcours --studio
```

## Préparer une contribution

- Décrire le problème, la correction et les tests effectués. Pour un défaut audio, décrire les conditions de reproduction avec des sons de synthèse.
- Retirer les chemins personnels, extraits de dialogue privés, références vocales et journaux identifiants. Garder les modèles et les environnements hors du dépôt.
- Vérifier les fichiers suivis, y compris les ressources binaires. Les règles Git LFS sont dans `.gitattributes`. Réserver `assets/` à la racine aux extraits destinés à la distribution et accompagnés de leur provenance.
- Pour une nouvelle copie de travail, installer Git LFS, puis activer le hook du dépôt et contrôler les fichiers.

```bash
git lfs install --local
git status --short
git diff --check
git lfs status
git lfs fsck
```

Une règle d’exclusion prévient les ajouts accidentels. Un fichier déjà suivi reste présent dans les anciens commits. Vérifier également l’historique avant de publier.

## Créer une version

Le [guide de publication](docs/publication.md) décrit le contrôle du commit, la balise Git et les archives de sources.
