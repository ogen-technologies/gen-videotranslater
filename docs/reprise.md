# Reprendre et vérifier un doublage

Après une interruption, ouvrez le dossier contenant `projet.json` avec **Reprendre un projet**. Gardez le média original, les corrections et les pistes de travail ensemble jusqu’à la fin du montage. Consultez le [guide de l’atelier](guide.md) pour retrouver la navigation et les profils.

## Assembler les prises existantes

Ouvrir **Export → Assembler les prises**. Cette commande reprend les voix du dernier lot compatible et vérifie leur intégrité, même après fermeture de l’application. Elle conserve les fichiers de travail et n’appelle aucun moteur de synthèse. Le mix reprend l’ambiance du lot ou ajoute celle demandée. Si les prises et le montage sont intacts, le MKV est réutilisé. Le bouton apparaît pour les lots indexés Estelle, Rapide et Fidèle. Une nouvelle comparaison Studio nécessite ses deux variantes et la référence autorisée.

En ligne de commande, reprenez les paramètres de l’analyse initiale. Cet exemple utilise Small sur la première piste en allemand.

```bash
video="/chemin/film.mp4"
dossier="resultats/mon-film"
./traduire "$video" --lang de --modele small --piste 0 --sortie "$dossier" --assembler
.venv/bin/python -m videofr.verifier_vf "$dossier" --repliques
```

## Comprendre les contrôles d’export

Les « points à relire » de `controle.txt` concernent le texte et les silences. Ils ne bloquent pas le montage. Lors d’un doublage, VideoFR vérifie d’abord la VO sous-titrée puis prépare les voix et la VF.

Certains MP4 contiennent des paquets audio avant la première image. Lors de la copie en MKV, FFmpeg peut décaler toutes les pistes ensemble. VideoFR compare les horodatages de la vidéo et de la piste originale choisie avant et après copie. Une variation relative supérieure à 100 ms bloque l’export.

Dans `ffprobe.json` et `ffprobe-double.json`, `variation_av_s` indique cette variation en secondes. Le champ `origine_montage_s` indique où commence le projet dans le MKV. La lecture par réplique et le contrôle de la parole tiennent compte de cette origine.

## Vérifier la parole après export

Le contrôle facultatif **Export → Vérifier la parole** relit chaque réplique **dans le MKV encodé** avec Whisper Small sur CPU. Le bouton de réécoute permet de parcourir les alertes prioritaires dans **Écoute**, de comparer le mix à la VO et de corriger la traduction si nécessaire. Les résultats dans `relecture-vf.json` et `relecture-vf.txt` sont associés à l’empreinte du MKV. Les alertes peuvent provenir du bruit, d’un homophone ou de deux voix superposées. La reconnaissance du français ne suffit pas à valider la traduction.

L’index local `index-voix.json` associe la version du texte et les réglages du lot aux noms de cache. Il ne contient aucun enregistrement, vecteur vocal, chemin de référence externe ou consentement. Une modification du texte invalide le lot pour l’assemblage seul. La purge supprime cet index et les prises.

## Relancer une synthèse incomplète

1. Garder le dossier du projet et son cache audio. Dans **Export**, vérifier les noms des voix et cliquer sur **Reprendre le doublage** ou **Créer le doublage**. En ligne de commande, relancer la même commande avec le même dossier de sortie.
2. Après fermeture du bureau, réattribuer les références autorisées. Le dernier lot indexé permet de restaurer les repères vidéo à la milliseconde, même après une correction de texte. Vérifier la plage ou le WAV, la piste et le profil. Modifier l’extrait, même de quelques millisecondes, peut obliger à recalculer toutes les prises de cet intervenant. L’écran Export signale les changements détectés. Vérifier l’aperçu à nouveau.
3. **Prise calculée** indique le travail en cours dans le lot. Le compteur global **Voix** avance après contrôle des prises distinctes, cache inclus. Un aperçu réutilisé compte comme une prise terminée. Studio peut produire deux prises par réplique. L’estimation commence après trois nouvelles prises et dépend de la longueur des phrases.
4. En profil **Fidèle**, laisser **En cas d’échec, réessayer avec le timbre seul du même extrait** coché pour la reprise automatique. Quand il reste plus de trois prises et qu’au moins trois sont en mode Fidèle avec secours, VideoFR commence par trois de ces répliques et les garde pour le montage. Si les trois restent inutilisables après une seconde passe, il indique les numéros à vérifier avant de lancer le reste du film. Sinon, le traitement continue par lots de vingt prises au maximum.
5. Si une réplique manque, **Vérifier la réplique** ouvre son texte dans **Traduction**. Corriger si nécessaire le champ oral, enregistrer, réécouter et relancer. Le montage précédent reste en place tant que la synthèse est incomplète.

Les nouveaux WAV ont une empreinte de contrôle. Les WAV plus anciens passent un contrôle du format, du nombre d’échantillons et du signal. Le fichier temporaire `reprise-voix.json` conserve le décompte, les profils, les options du montage, l’empreinte de la traduction et les numéros à corriger. Pour une sélection vidéo, le début et la durée sont proposés à la réouverture depuis les nouveaux points de reprise. Les anciens ne contiennent pas ces repères. Ce fichier ne contient ni référence audio, ni transcription de référence, ni accord, ni chemin de WAV externe. Il disparaît après export réussi ou purge.

Les sous-titres, les pistes Demucs, le mix français et le MKV final sont réutilisés si les entrées et les fichiers attendus passent les contrôles d’intégrité. Une modification du texte oral entraîne une nouvelle synthèse des seules prises concernées. Le mix et le MKV sont actualisés quand leurs entrées changent. **Effacer les caches audio** ou `--nettoyer` supprime les prises nécessaires à cette reprise.

## Ajuster le rythme

Les nouvelles analyses repèrent les passages parlés sur la piste sélectionnée. Une pause confirmée entre deux mots peut séparer deux propositions longues avant la traduction. Les projets déjà transcrits gardent leurs répliques, leurs horaires et leurs corrections.

Pour appliquer le calage à un doublage existant, choisissez **Export → Assembler les prises** si le lot est disponible. L’assemblage utilise les WAV du lot et recalcule le montage si nécessaire. Avec l’ambiance, VideoFR utilise les voix isolées par Demucs pour repérer les reprises de parole. Sans séparation, il utilise la piste sélectionnée. L’option `--sans-vad` désactive cette analyse de la source.

Le montage calcule la marge disponible sur les répliques suivantes de la même piste avant de modifier le débit. Une voix peut démarrer jusqu’à 1,1 s avant le repère. La suivante peut être retardée de 900 ms si elle garde toute sa durée naturelle. Dans les passages trop serrés, le logiciel analyse les niveaux et, si nécessaire, la présence de parole avec Silero VAD sur CPU. Il peut raccourcir le milieu des pauses de faible niveau d’au moins 650 ms avec une marge de 180 ms de chaque côté. Les WAV d’origine restent intacts. Les temps, les pauses réduites et les facteurs de vitesse figurent dans `debits.json`. Vérifier les vitesses supérieures à 1,25× et proposer une formulation fidèle plus courte dans le champ oral.

**Quand le français finit trop tôt**, VideoFR recherche les pauses de la VO correspondantes. Il prolonge en priorité les silences déjà présents dans la prise française. Si le décalage reste important, Whisper Small peut identifier d’autres jonctions de mots. Le montage exige alors une reconnaissance fiable et un creux sonore. S’il ne trouve pas de raccord sûr, il conserve la parole. Il peut ralentir la prise jusqu’à 0,81× en préservant la hauteur.

Les repères de la source sont conservés dans `rythme.json` et ceux de la piste vocale isolée dans `rythme-voix.json`. Ces caches contiennent les limites des plages en millisecondes et des empreintes de contrôle. Les repères des prises françaises sont dans `clips/*.pauses.json`. **Effacer les caches audio** supprime ces fichiers.

Le mix atténue le souffle entre les mots et les résidus de la séparation dans les silences. **Traduction → À vérifier** signale les fins de prise qui restent en avance de plus d’une seconde après ajustement. Survoler le point d’exclamation pour voir l’écart. Une pause peut être volontaire. Comparer à l’original avant de modifier le texte oral. `controle-voix.txt` détaille ces cas et `debits.json` indique l’attente initiale, les pauses ajoutées et le temps restant, en secondes.

## Comprendre le traitement des mots isolés

Pour les mots isolés, Rapide et Fidèle avec secours donnent la priorité aux mots de cinq lettres ou moins et aux phrases qui commencent par ces mots. En cas d’échec, VideoFR cherche un raccord dans les prises du même intervenant, de la même référence et du même profil. Les raccords validés en cache sont examinés en premier. En Rapide, Whisper Small vérifie seulement les phrases candidates au raccord et le mot isolé. Le logiciel écarte les sources présentant des écarts et examine jusqu’à trois nouvelles prises par recherche. Seul le début de phrase est admissible. Le mot doit être reconnu, suivi d’une baisse d’énergie permettant la coupe, puis reconnu seul. « On » et « ont » sont acceptés comme homophones pour ce contrôle. Un doute après mixage reste signalé dans la vérification de la VF.

Pendant une synthèse autorisée, si un mot reste impossible à produire seul, le moteur peut le prononcer au début d’une courte phrase d’appui avec le timbre de la même référence. Il ne garde que le mot après vérification de la pause et du résultat isolé. Le mode **Assembler les prises** n’exécute jamais cette synthèse. Les raccords et mots issus d’une phrase d’appui sont signalés dans `rendu.json` et `controle-voix.txt`. Le profil Fidèle strict exclut ces deux procédés. Si les contrôles échouent, la réplique reste à reprendre, les autres prises sont conservées et le MKV précédent reste disponible. Aucune réplique ne devient muette automatiquement.
