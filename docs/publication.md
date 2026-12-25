# Publier une version de VideoFR

Ce guide concerne la maintenance du dépôt. Pour utiliser l’application, consultez [l’installation](installation.md).

## Préparer le commit

1. Mettez à jour `project.version` dans [pyproject.toml](../pyproject.toml), le titre du [README](../README.md) et les [notes de version](../CHANGELOG.md). Conservez les versions des formats de projet et des dépendances tant qu’elles restent compatibles.
2. Exécutez les [vérifications de contribution](../CONTRIBUTING.md). Relisez la liste des fichiers indexés et contrôlez les licences des ressources modifiées. Excluez modèles, environnements, médias de travail, journaux et informations personnelles.
3. Enregistrez le commit de version. Vérifiez la branche, l’identité de publication et le dernier commit avant de créer la balise.

```bash
git status --short --branch
git log -1 --format=fuller
git lfs fsck
bash scripts/distribution.sh
(cd dist && sha256sum --check SHA256SUMS)
```

Le script lit la version et utilise `git archive` pour produire les sources de `HEAD` dans `dist/`. Il refuse les modifications suivies non enregistrées et les balises de version incohérentes. Testez les deux archives dans des dossiers neufs. Une extraction ZIP peut perdre les permissions d’exécution. Dans ce cas, lancez `bash installer.sh --help` puis suivez le [guide d’installation](installation.md).

## Baliser et envoyer

Vérifiez que `origin` désigne le dépôt choisi. Pour créer une nouvelle balise annotée, utilisez les commandes suivantes une seule fois par version.

```bash
tag="v$(python3 -B -c 'from videofr import __version__; print(__version__)')"
git tag -a "$tag" -m "VideoFR $tag"
```

Si la balise existe déjà sur le commit préparé, récupérez son nom et contrôlez la correspondance avant l’envoi.

```bash
tag="$(git describe --exact-match --tags --match 'v[0-9]*' HEAD)"
git show --no-patch "$tag"
git remote -v
git push -u origin main "$tag"
```

## Mettre les téléchargements à disposition

Le [workflow GitHub Actions](../.github/workflows/ci.yml) teste les sources et les archives. Sur une balise de version, il conserve les deux archives et leurs empreintes comme artefact. Pour créer une publication GitHub, sélectionnez cette balise dans **Releases**, reprenez les notes de version et joignez le ZIP, le tar.gz et le fichier `SHA256SUMS` issus de la même génération.

Les téléchargements automatiques de GitHub sont distincts des fichiers joints. Les empreintes fournies s’appliquent aux pièces jointes de la publication.
