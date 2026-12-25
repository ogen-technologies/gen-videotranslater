# VideoFR v1.0.0

Sous-titrez et doublez vos vidéos en français sur **Linux x86_64**. VideoFR transcrit la piste de votre choix, traduit les dialogues et permet de corriger chaque réplique avant de produire un MKV. La vidéo et les pistes audio originales sont conservées.

L’atelier fonctionne sur CPU. Une connexion sert à installer les dépendances et les modèles manquants. Vous pouvez ensuite traiter vos médias hors ligne. La voix française Estelle fonctionne sans compte et sans AI-Center.

[Installation](docs/installation.md) · [Guide de l’atelier](docs/guide.md) · [Modèles et licences](docs/modeles.md) · [Notes de version](CHANGELOG.md)

![Atelier VideoFR, sélection de la vidéo et réglages de la transcription](docs/accueil.png)

## Télécharger et lancer

1. Sur GitHub, sélectionnez **Code → Download ZIP** ou téléchargez l’archive de la version souhaitée. Extrayez **tout le dossier** dans un emplacement où vous pouvez écrire.
2. Préparez [les prérequis Linux](docs/installation.md). Il faut Python système 3.11 ou supérieur, Python 3.13 avec `venv` pour les moteurs, FFmpeg, libseccomp et les outils du bureau. Prévoyez plusieurs gigaoctets pour la première installation.
3. Ouvrez un terminal dans le dossier contenant `installer.sh`. Lancez les commandes suivantes avec votre compte utilisateur.

```bash
bash installer.sh complet
./bureau
```

Pour les lancements suivants, utilisez simplement `./bureau`. En cas de problème, `bash installer.sh --check complet` vérifie l’installation sans télécharger de fichier. Consultez le [dépannage](docs/installation.md#dépannage).

## Créer une première VF

1. **Vidéo** — Déposez un fichier, sélectionnez la piste et la langue, puis essayez les 90 premières secondes.
2. **Traduction** — Filtrez les lignes **À vérifier**. Vous pouvez corriger le sous-titre et préparer une formulation plus courte à prononcer.
3. **Voix** — Choisissez **Continuer avec Estelle** pour utiliser la voix standard.
4. **Écoute** — Comparez la version originale et la VF, puis validez chaque voix.
5. **Export** — Créez `sous-titre.mkv` pour la VO sous-titrée ou `double.mkv` pour le doublage. Lancez `./voir-vf` pour lire la dernière VF vérifiée du bureau.

Le bureau enregistre chaque projet dans `resultats/`. Conservez ce dossier et la vidéo source pour reprendre vos corrections. Les journaux, les extraits sonores et les chemins de fichiers peuvent être personnels. Relisez en particulier les noms, nombres et négations avant diffusion.

## Utiliser le terminal

Pour un essai sur une vidéo en anglais après l’installation complète, remplacez le chemin de la première ligne par celui de votre vidéo.

```bash
film="/chemin/vers/ma vidéo.mp4"
./traduire "$film" --lang en --modele small --device cpu \
  --essai 90 --sortie resultats/essai --doubler --ambiance
./voir-vf resultats/essai/double.mkv
```

Langues source prises en charge — allemand (`de`), anglais (`en`), russe (`ru`), arabe (`ar`) et hébreu (`he`). L’option `--lang auto` estime la langue principale. Pour traiter la vidéo entière, retirez `--essai 90` et choisissez un autre dossier de sortie.

Pour les sous-titres seuls, installez le socle avec `bash installer.sh` puis omettez `--doubler --ambiance`. Les commandes `bash installer.sh --help` et `bash traduire --help` sont disponibles avant installation.

## Aller plus loin

- [Installation à la carte, diagnostic et stockage](docs/installation.md)
- [Raccourcis, correction des dialogues et profils de voix](docs/guide.md)
- [Reprendre un doublage et contrôler le rendu](docs/reprise.md)
- [Architecture de l’application](docs/architecture.md) et [guide de contribution](CONTRIBUTING.md)

## Licence et conditions d’utilisation

Le code de VideoFR est distribué sous [GNU GPL version 3 uniquement](LICENSE) (`GPL-3.0-only`). Les [polices et icônes](docs/ressources.md), les bibliothèques et les [modèles installés séparément](docs/modeles.md) conservent leurs licences.

**Le modèle de traduction [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M) est sous CC BY-NC 4.0 et réservé à un usage non commercial.** Les poids des modèles ne sont pas inclus dans le dépôt. La reproduction d’une voix avec Qwen3-TTS demande une installation compatible d’AI-Center et l’accord explicite de la personne concernée.
