# Architecture de VideoFR

Le bureau pilote les traitements avec les mêmes arguments que la ligne de commande. Il peut ainsi démarrer avec le Python du système sans charger les bibliothèques d’inférence. Les calculs qui nécessitent Python 3.13 ou le moteur natif AI-Center vivent dans leurs propres processus.

```text
./bureau ──► videofr.desktop.bureau.Studio
                 │
                 ├──► projet_bureau.Project ──► projet, corrections, session
                 ├──► lecture, signal_audio, media ──► FFmpeg et FFplay
                 └──► traitements.Jobs
                          ├──► aperçu et contrôle de la VF
./traduire ───────────────┴──► videofr.video ──► transcription et traduction
                                      ├──────► synthèse, séparation et mixage
                                      └──────► export et vérification du MKV
```

Les lanceurs résolvent leur emplacement sans changer le dossier de l’appelant. `run.py` distribue les commandes internes aux modules du paquet depuis n’importe quel répertoire de travail. Cette entrée sert aussi au Python isolé d’AI-Center, qui ignore `PYTHONPATH`.

## Version et installation

Le champ `project.version` de [pyproject.toml](../pyproject.toml) fournit la version publique au paquet `videofr`, aux lanceurs et à la fenêtre « À propos ». Les versions des formats de sauvegarde et des modèles évoluent indépendamment de celle de l’application.

[installer.sh](../installer.sh) sélectionne les composants, prépare les environnements Python et appelle `videofr.installation`. Avec `--check`, `videofr.diagnostic` vérifie les outils, les versions installées et les modèles demandés hors ligne.

## Bureau

| Fichier dans `videofr/desktop/` | Responsabilité |
| --- | --- |
| `bureau.py` | Fenêtre, état de navigation, raccourcis et fermeture protégée |
| `fenetre.py` | En-tête personnalisé, déplacement système, bords de redimensionnement et dialogues |
| `theme.py`, `atelier.qss`, `assets/` | Palette, polices locales, pictogrammes et états visuels |
| `interface.py` | Champs, groupes adaptatifs et sélecteur de profil |
| `source.py`, `traduction.py`, `voix.py`, `ecoute.py`, `sortie.py` | Construction et comportement de chaque étape |
| `projet_bureau.py` | Lecture et reprise, choix de voix, génération des commandes sans dépendance Qt |
| `media.py`, `signal_audio.py`, `lecture.py` | Vignette, édition d’une plage et lecture |
| `traitements.py`, `journal_local.py` | Suivi des tâches, arrêt, progression et journaux |

Le port natif de l’apparence Accueil de gen-uix partage ses couleurs entre feuilles de style et dessins Qt. Les champs restent les mêmes lorsque les colonnes se replient. Le contenu principal est limité à 1 120 pixels logiques. La barre d’étapes et les actions de navigation restent accessibles pendant le défilement.

Pour démarrer sans transition ou avec un fond opaque, définir `VIDEOFR_REDUCED_MOTION=1` ou `VIDEOFR_PERFORMANCE=1`. Les deux options sont disponibles pour la session via le menu d’affichage.

La vignette est décodée par FFmpeg en arrière-plan avec une limite de temps. Elle reste en mémoire. La forme d’onde utilise une courte fenêtre audio et réutilise les amplitudes si seule la tête de lecture se déplace.

## Moteurs et stockage

- `videofr/atelier.py` centralise les chemins, les écritures atomiques, les verrous et les commandes multimédias. Les versions et empreintes des dépendances sont dans `locks/`.
- `poids.py` cherche les modèles disponibles. `installation.py` installe les éléments manquants sur demande. `ai_center.py` vérifie le moteur vocal externe.
- `video.py`, `moteurs.py`, `locuteurs.py` et `texte.py` préparent les données de chaque réplique.
- `rythme.py` détecte les plages de parole avec le modèle Silero fourni par faster-whisper. Il traite le PCM mono 16 kHz par blocs de 64 secondes avec contexte aux raccords. Le cache dépend du média, de la piste, de la durée demandée, de la version de l’analyse et, le cas échéant, de la piste isolée. `texte.py` utilise ces repères pour les nouvelles transcriptions et `dialogue.py` les consulte au montage.
- `voix.py` coordonne les prises et le mixage. `synthese.py`, `qualite.py`, `raccord.py`, `dialogue.py` et `separation.py` réalisent les traitements spécialisés.
- `export.py` assemble et vérifie les sorties. `verifier_vf.py` permet un contrôle supplémentaire de la parole encodée.

Un dossier de projet regroupe les paramètres, la traduction, les contrôles, les pistes calculées et les MKV. Les entrées sont vérifiées avant réutilisation. Une modification de code peut invalider les caches qui dépendent de son empreinte. Les autorisations vocales restent en mémoire pendant la session. Le [guide de reprise](reprise.md) précise les fichiers à conserver.
