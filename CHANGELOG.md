# Notes de version de VideoFR

## Modifications non publiées

- **Rythme** — VideoFR repère les pauses de la piste choisie pour découper les nouvelles transcriptions et recaler les prises françaises. Les projets existants conservent leurs répliques et leurs corrections.
- **Synchronisation** — Le contrôle du MKV tient compte du préroulage audio de certains MP4. La lecture par réplique et la vérification de la VF utilisent la même origine temporelle que le montage.

## v1.0.0

Première version publique du code sous [GPL-3.0-only](LICENSE).

- **Atelier Linux** — En-tête personnalisé, navigation au clavier et cinq étapes pour passer de la vidéo à l’export.
- **Sous-titrage** — Transcription de cinq langues, traduction vers le français et correction séparée du texte affiché et du texte prononcé.
- **Doublage** — Voix Estelle, séparation de l’ambiance, regroupement des intervenants et écoute comparative. Les profils de voix autorisées utilisent un moteur externe facultatif dans AI-Center.
- **Montage** — Reprise des prises vérifiées, assemblage depuis le cache et contrôle du MKV avec conservation des pistes originales.
- **Installation** — Sélection des composants, réutilisation des modèles compatibles d’AI-Center et diagnostic hors ligne.
- **Distribution** — Archives de sources ZIP et tar.gz avec empreintes SHA-256. Les données de travail, environnements Python et poids des modèles restent en dehors des archives.

Consultez les [prérequis et instructions](docs/installation.md) et les [licences des modèles](docs/modeles.md) avant votre premier essai.
