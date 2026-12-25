# Guide de VideoFR

[Installation](installation.md) · [Raccourcis](#raccourcis-et-session) · [Voix autorisées](#voix-autorisées-avec-ai-center) · [Ligne de commande](#ligne-de-commande) · [Reprise du doublage](reprise.md)

## Les cinq étapes

Relire les phrases à partir de la piste originale. Lors des essais sur de la parole synthétique en russe, en arabe et en hébreu, certaines phrases ont changé de sens après transcription ou traduction. Les contrôles du MKV vérifient les pistes et leur durée. Ils ne peuvent pas garantir la fidélité de la traduction.

1. **Vidéo** — Déposer un fichier dans l’atelier ou le choisir avec Ctrl+O. Régler la piste audio, la langue, le modèle et la durée. Pour une vidéo multilingue, saisir par exemple `en:31:165` dans **Autres langues**. Séparer plusieurs plages par des espaces. Les changements de paramètres d’analyse ouvrent un projet distinct pour protéger les corrections.
2. **Traduction** — Filtrer par mot, langue ou intervenant. Survoler les heures marquées d’un ! ou cocher **À vérifier**. Modifier la transcription, le sous-titre français, l’identifiant anonyme ou le texte à prononcer. Si ce dernier reste vide, le moteur reprend le sous-titre et lit les nombres en lettres. Vider le français pour retraduire une ligne. Pour faire entendre une correction d’un passage indistinct, décocher **Sans voix**. Enregistrer avec Ctrl+S.
3. **Voix** — Choisir un intervenant. Pour garder la voix standard, cliquer sur **Continuer avec Estelle**. Avec une référence autorisée, sélectionner l’extrait et la qualité, confirmer l’accord puis cliquer sur **Cloner et écouter**. Le profil s’applique à toutes les répliques de cet intervenant. Si plusieurs personnes partagent P1 par erreur, corriger les identifiants dans Traduction avant d’attribuer les voix.
4. **Écoute** — Choisir une réplique dans la liste. Écouter l’original, la référence et la VF à vitesse naturelle. Sélectionner le profil à garder et cliquer sur **Valider cette voix**. Le changement de profil annule la validation de cet intervenant. Une modification du texte ou de l’ambiance demande une nouvelle validation. Si la réplique est trop longue, raccourcir fidèlement le champ oral et réécouter.
5. **Export** — Relire les voix et profils prévus. Si une validation manque, le bouton **Écouter et valider** ouvre la réplique concernée. Choisir le doublage ou la VO sous-titrée seule. **Contrôles** ouvre les points à vérifier. Le rendu remplace les exports de même nom du projet. **Lire la VF** force la piste française du dernier fichier.

## Raccourcis et session

La barre supérieure permet de déplacer la fenêtre. Un double-clic dans une zone libre alterne entre la taille normale et le plein espace de travail. Le menu d’affichage propose les surfaces opaques du mode performance et la réduction des mouvements. Dans une fenêtre étroite, le menu **Actions du projet** donne accès à la lecture, au dossier et au journal.

| Raccourci | Action |
| --- | --- |
| Ctrl+O | Choisir une vidéo |
| Ctrl+S | Enregistrer les corrections |
| Alt+1 à Alt+5 | Ouvrir une étape disponible |
| Alt+← ou Alt+→ | Passer à la réplique précédente ou suivante dans Écoute |
| Alt+V ou Alt+F | Lire la VO ou la VF dans Écoute |
| Échap | Arrêter la lecture |

**Annuler** interrompt le calcul. Revenir à la même étape pour reprendre. **Reprendre un projet** attend un dossier contenant `projet.json` et le média correspondant. L’application conserve localement les chemins du dernier projet et la réplique sélectionnée. Supprimer `resultats/session.json` pour oublier cette sélection.

## Fichiers et journal

| Fichier du projet | Contenu |
| --- | --- |
| `projet.json` et `traduction.json` | Paramètres du projet, répliques et corrections |
| `source.srt`, `fr.srt` et `fr.txt` | Sous-titres dans les deux langues et texte français |
| `sous-titre.mkv` et `double.mkv` | VO sous-titrée et version doublée selon les exports demandés |
| `controle.txt` et `controle-voix.txt` | Points à relire après traduction et doublage |

Pour continuer un travail interrompu ou réutiliser les prises, consultez le [guide de reprise](reprise.md).

**Journal local** permet de choisir une exécution par date et par étape. **Copier le journal** copie le journal affiché. Une fois le projet créé, l’interface écrit chaque exécution dans un fichier distinct du sous-dossier `journaux`. Les fichiers restent disponibles après fermeture ou purge du cache audio. Ils peuvent contenir des chemins locaux et des extraits de répliques en erreur. Pour les effacer, supprimer les fichiers `.log` concernés. Les anciennes sorties qui n’ont jamais été enregistrées ne sont pas récupérables.

## Voix autorisées avec AI-Center

Pour chaque personne dont la voix sera reproduite, vérifier qu’elle a donné un consentement explicite et licite. Le choix du fichier n’établit pas cet accord. Les groupes P1, P2, etc. servent au montage et ne donnent aucune identité.

1. Sélectionner la réplique française à tester, puis l’intervenant dans **Voix**. Choisir 3 à 20 secondes de parole seule, de préférence sans écho ni musique. **Suggérer un extrait** recherche des répliques entières proches de huit secondes, sans intervenant concurrent connu, passage incertain ou longue pause. Cette aide dépend des horaires et des identifiants saisis.
2. Déplacer la zone bleue ou ses repères et utiliser **Zoom +** pour préciser les limites. Les indicateurs de niveau faible ou de saturation reposent sur le signal réduit affiché. Vérifier la présence d’une seule voix avec **Écouter**. Pour un WAV, choisir **Fichier WAV** ou déposer le fichier sur l’étape Voix. Les 20 premières secondes au maximum servent de référence.
3. **Séparer le fond** prépare les voix et l’ambiance avec Demucs sur la période traitée. Ce calcul est facultatif. Pour un aperçu immédiat, la prise directe lit la piste vidéo choisie à 24 kHz. La transcription de la vidéo conserve son entrée distincte à 16 kHz. La source choisie pour la référence reste la même à l’export, même si le mix final crée ensuite des pistes isolées.
4. Vérifier que le moteur Qwen3-TTS est prêt sur CPU. Avec l’accord de la personne, cliquer sur **Cloner et écouter**, puis valider chaque voix à l’écoute. Les intervenants sans référence utilisent Estelle. Si le moteur demandé échoue, l’export s’arrête sans remplacer la voix par une autre.

VideoFR détecte le dossier frère `../AI-Center`. Il utilise en lecture seule `.local/speech/venv/bin/python`, les deux GGUF dans `.local/speech/qwen` et le découpage de phrases de `orchestration/speech/utterances.py`. Il ne lance aucun serveur et n’ouvre pas la bibliothèque des voix personnelles. Aucun téléchargement supplémentaire. Pour vérifier l’installation ou indiquer un autre emplacement, utiliser au besoin les commandes suivantes.

```bash
python3 -m videofr.ai_center
VIDEOFR_AI_CENTER="/chemin/AI-Center" ./bureau
```

La commande `bash installer.sh reference` lance le même diagnostic local que `python3 -m videofr.ai_center`. Les versions, les tailles et les empreintes des fichiers validés figurent dans `locks/ai-center.lock.json`. En cas de modèle absent ou modifié, le journal indique le fichier concerné. Le bouton **Revérifier** relance le contrôle de disponibilité.

Les affectations personnelles de l’interface ne durent que pendant la session. À la réouverture, les nouvelles voix reviennent à Estelle. Le dernier MKV garde son propre son. Aucun vecteur vocal n’est sauvegardé par le programme. Des clips sonores et des pistes de travail restent dans le dossier pour accélérer une reprise. Utiliser **Effacer les caches audio** pour retirer ces éléments, les aperçus, l’extrait WAV de comparaison et les éventuelles références temporaires. Cette opération conserve les MKV, les corrections, les modèles et les références originales externes. Le son reste audible dans les MKV exportés.

## Qualité du clonage par intervenant

Pour une première comparaison, choisir **Studio** sur une réplique représentative. Il prépare les deux prises. Le bouton **Rapide puis Fidèle** permet de les écouter à la suite sans changer le profil. Pour imposer une méthode à tout l’intervenant, cliquer sur **Rapide** ou **Fidèle**, puis valider. Pour laisser le moteur choisir à chaque réplique, sélectionner **Studio** et valider. Les prises déjà disponibles se lisent sans relancer la synthèse.

| Profil | Traitement local | Quand le choisir |
|---|---|---|
| Rapide | Une prise guidée par le timbre uniquement. Le contrôle des mots en échec nécessite Small pour les raccords et le secours en contexte. | Tester un passage ou limiter le temps de calcul. |
| Fidèle | Whisper Small transcrit la plage sélectionnée. Qwen reçoit le timbre, les codes acoustiques et cette transcription automatique en plus du texte français. Les prises obtenues sont retranscrites en français pour vérifier les mots. | Retrouver l’intonation d’une référence propre. En cas d’échec, le secours peut modifier l’intonation. |
| Studio | Produit les prises Rapide et Fidèle. Whisper Small retranscrit chacune en français. Le classement privilégie la correspondance des mots, puis la proximité acoustique avec la référence mesurée par WeSpeaker à égalité. | Comparer les méthodes sur le même texte ou choisir automatiquement par réplique. Le calcul et le cache sont plus importants. |

Quand une prise Fidèle atteint son plafond de jetons ou produit un son anormalement long, VideoFR écarte cette sortie. Par défaut, il réessaie le même texte avec le vecteur de timbre de la même référence autorisée, sans les codes acoustiques ni la transcription de référence. L’intonation et la ressemblance peuvent varier. Aucune autre voix n’est affectée. Pour exiger le guidage acoustique sur chaque prise, décocher l’option dans **Voix** ou ajouter `--fidele-strict` à la commande. Ce choix vaut pour les intervenants en profil Fidèle. Les prises de secours ont leur propre cache et ne servent jamais de prises strictes ou de variantes Fidèle de Studio.

Le modèle de synthèse reste Qwen3-TTS 0,6B sur CPU. Les méthodes sont décrites par [Qwen](https://github.com/QwenLM/Qwen3-TTS#voice-clone) et par [le moteur natif](https://github.com/andimarafioti/qwentts-cpp-python#cached-voice-references). Fidèle et Studio nécessitent les poids locaux de Small. Studio utilise aussi le module `locuteurs`. En Fidèle, les divergences importantes avec le texte français entraînent un refus de la prise. Les autres écarts et les prises de secours apparaissent dans **À vérifier**, `controle-voix.txt` et les listes `ecarts_texte` et `secours_timbre` de `rendu.json`. Le contrôle automatique peut se tromper sur un nom, un nombre ou une négation. Écouter les passages importants. La ressemblance vocale et la fidélité de la traduction ne sont pas garanties.

![Sélection et qualité du clonage sur une vidéo de test synthétique](voix.png)

![Écoute d’une réplique synthétique et comparaison des prises](ecoute.png)

## Ligne de commande

Commencer par un essai de 90 secondes avec Small. Les trois appels suivants à `./traduire` traitent le fichier complet après `bash installer.sh complet turbo`.

```bash
film="/chemin/vers/ma vidéo.mp4"
./traduire "$film" --lang de --piste 0 --essai 90 --modele small --device auto
./traduire "$film" --lang de --modele turbo --device cpu --sortie resultats/mon-film
./traduire "$film" --lang de --modele turbo --device cpu --sortie resultats/mon-film --isoler
./traduire "$film" --lang de --modele turbo --device cpu --sortie resultats/mon-film --doubler --ambiance
./traduire --help
```

- Sans `--essai`, le traitement couvre toute la durée. `--sans-vad` désactive la détection de parole. `auto` détermine une langue dominante, avec possibilité d’imposer des plages.
- `--intervenants 2` à `12` active un regroupement approximatif à la phrase. Relire les groupes et corriger les identifiants avant de donner une référence. Les superpositions déclarées dans le JSON peuvent utiliser des pistes distinctes. Le système ne démêle pas automatiquement deux personnes qui parlent ensemble.
- Pour un enregistrement personnel autorisé à une seule voix, ajouter `--extrait 12 --duree-extrait 8 --accord` ou `--reference "/chemin/autorise.wav" --accord`. Pour plusieurs, donner une référence par personne autorisée, par exemple `--voix 'P1=@12,8' --voix 'P2=/chemin/autorise.wav' --accord`. Les autres intervenants utilisent Estelle. Pour les extraits vidéo, `--source-reference originale` utilise le son sélectionné et `--source-reference isolee` utilise Demucs. En mode `auto`, l’option `--ambiance` entraîne la séparation. Une référence demandée et indisponible provoque un échec explicite.
- `--qualite-voix rapide|fidele|studio` choisit le traitement par défaut des références autorisées. Avec plusieurs intervenants, `--profil-voix P1=studio --profil-voix P2=fidele` personnalise les méthodes pour les deux références fournies par `--voix`. Le profil ne modifie ni les paramètres de transcription de la vidéo ni les corrections. L’option `--accord` reste indispensable. Les variantes sont mises en cache séparément et Studio peut réutiliser les deux.
- `--nettoyer` retire les pistes temporaires après succès. Pour les effacer séparément, utiliser `./traduire "$film" --sortie resultats/mon-film --purger`. Garder la piste appropriée si elle diffère de 0.
- Sans `--sortie`, la CLI choisit un sous-dossier distinct près de la vidéo si le répertoire est inscriptible, sinon dans `resultats`. Le bureau crée ses nouveaux projets dans `resultats`. Un verrou exclusif protège chaque projet. Les paramètres de transcription, le SHA-256 du média, les fichiers de modèles et le verrou de versions sont contrôlés à la reprise. Un changement incompatible exige un autre dossier.
