# Installer VideoFR sous Linux

La configuration de référence est un poste Linux x86_64 avec Bash. Le processeur suffit au parcours standard. Pour une première installation complète, prévoyez environ **10 Gio libres** pour les logiciels, les poids et la conversion temporaire, puis de la place pour les vidéos et les pistes de travail. Cette estimation varie avec les options et les modèles déjà présents.

## 1. Préparer le système

Sur Ubuntu avec Python système 3.11 ou plus récent, installez les outils multimédias, la bibliothèque de filtrage réseau et le bureau Qt.

```bash
sudo apt update
sudo apt install python3 ffmpeg libseccomp2 xdg-utils python3-pyqt6 libqt6svg6
python3 --version
```

Le traitement requiert **Python 3.13 avec le module venv**. Si votre distribution le propose, installez les paquets `python3.13` et `python3.13-venv`. Sinon, installez [uv](https://docs.astral.sh/uv/getting-started/installation/) et utilisez sa [gestion de Python](https://docs.astral.sh/uv/guides/install-python/).

```bash
uv python install 3.13
```

Gardez le Python système en place. VideoFR détecte `python3.13` ou celui installé par uv. Pour désigner un exécutable précis à la création de l’environnement, utilisez `PYTHON="/chemin/vers/python3.13" bash installer.sh complet`.

Sur une autre distribution, vérifiez la présence de `ffmpeg`, `ffprobe`, `ffplay`, `xdg-open` et `libseccomp.so.2`. Le bureau utilise PyQt6 avec le support SVG de Qt. Si le module manque, l’installateur essaie de le fournir dans un environnement séparé.

## 2. Extraire les sources

Téléchargez et décompressez l’archive dans un dossier personnel accessible en écriture. Si vous disposez des deux archives de publication et du fichier `SHA256SUMS`, placez-les ensemble et lancez `sha256sum --check SHA256SUMS` avant extraction. Les archives créées automatiquement par GitHub peuvent avoir une autre empreinte.

Ouvrez un terminal dans le dossier contenant `installer.sh`. Utilisez votre compte habituel pour les commandes suivantes. Git et Git LFS sont facultatifs pour installer les archives de cette version.

## 3. Installer les composants

```bash
bash installer.sh complet
bash installer.sh --check complet
./bureau
```

Le socle comprend Whisper Small, le modèle de traduction NLLB et sa conversion int8. L’option `complet` ajoute le bureau, la synthèse Estelle, la séparation du fond et le regroupement des intervenants. Vous pouvez aussi choisir les composants.

| Objectif | Commande |
| --- | --- |
| Sous-titres seuls, en ligne de commande | `bash installer.sh` |
| Bureau et sous-titres | `bash installer.sh bureau` |
| Doublage Estelle en ligne de commande | `bash installer.sh voix` |
| Ajouter la séparation du fond ou les groupes de voix | `bash installer.sh ambiance locuteurs` |
| Ajouter un modèle de transcription | `bash installer.sh medium`, `bash installer.sh turbo` ou `bash installer.sh large-v3` |
| Installer le parcours complet avec Turbo et les bibliothèques NVIDIA | `bash installer.sh complet turbo gpu` |
| Vérifier uniquement le moteur Qwen3-TTS déjà présent dans AI-Center | `bash installer.sh reference` |

Vous pouvez relancer l’installation pour ajouter des options. L’installateur réutilise les modèles vérifiés. Il crée `.venv/` pour les moteurs et, si nécessaire, `.bureau/` pour Qt. Les lanceurs choisissent leur interpréteur automatiquement. L’option `gpu` concerne uniquement la transcription et suppose un pilote NVIDIA compatible.

### Modèles partagés

Si vous avez déjà AI-Center, placez les deux dossiers côte à côte ou définissez la variable suivante **avant** l’installation et les lancements.

```bash
export VIDEOFR_AI_CENTER="/chemin/vers/AI-Center"
bash installer.sh complet
bash installer.sh --check complet
./bureau
```

VideoFR vérifie les modèles partagés en lecture seule. Les éléments manquants du parcours standard sont téléchargés ou convertis dans `modeles/`. Qwen3-TTS est facultatif et reste géré par AI-Center. Consultez les [sources, licences et chemins des modèles](modeles.md).

## 4. Faire un essai

Ouvrez une courte vidéo avec `./bureau` ou `./bureau "/chemin/vers/vidéo.mp4"`. Choisissez la langue source et les 90 premières secondes. Gardez la voix Estelle pour le premier essai. Le [guide de l’atelier](guide.md) détaille les corrections, l’écoute et l’export.

## Dépannage

Commencez par `bash installer.sh --version` et `bash installer.sh --check` suivi des options utilisées, par exemple `bash installer.sh --check complet turbo`. Le diagnostic fonctionne hors ligne. Les lignes **À vérifier** signalent les éléments absents ou incompatibles.

| Symptôme | Action |
| --- | --- |
| Permission refusée après extraction du ZIP | Lancez `bash installer.sh complet` dans un dossier personnel. Le script rétablit les droits d’exécution des lanceurs. Sur un volume monté avec `noexec`, choisissez un autre emplacement. |
| Python introuvable ou création de `.venv` impossible | Vérifiez Python 3.13 et son module `venv`. Si vous avez déplacé le dossier ou changé d’interpréteur, fermez VideoFR, renommez l’ancien environnement puis relancez l’installation. |
| Erreur de filtrage réseau | Vérifiez `libseccomp2` et la prise en charge de seccomp par le système. Les traitements locaux exigent ce filtrage. |
| Bureau ou icônes indisponibles | Utilisez une session graphique, vérifiez le support SVG et relancez `bash installer.sh bureau`. |
| Échec de lecture | Vérifiez `ffplay -version` et passez le chemin du fichier à `./voir-vf "/chemin/vers/double.mkv"`. |
| Téléchargement interrompu ou modèle modifié | Vérifiez l’espace libre, la connexion et `VIDEOFR_AI_CENTER`, puis relancez la commande initiale. Les fichiers déjà validés sont réutilisés. |
| Moteur vocal externe indisponible | Utilisez Estelle ou exécutez `bash installer.sh reference` pour identifier la ressource manquante. |

## Sauvegarde et désinstallation

Fermez VideoFR et sauvegardez le média original et chaque dossier de projet, y compris les corrections. Le bureau écrit dans `resultats/`. La ligne de commande peut aussi écrire près de la vidéo ou à l’emplacement fourni avec `--sortie`. Le [guide de reprise](reprise.md) indique ce qui dépend des prises en cache.

Pour désinstaller une copie extraite, retirez ensuite son dossier. Les médias, projets placés ailleurs, outils système et modèles partagés d’AI-Center restent à leurs emplacements respectifs.
