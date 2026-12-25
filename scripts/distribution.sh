#!/usr/bin/env bash
# Produire les sources du commit courant, sans reprendre les fichiers locaux.
set -euo pipefail
cd "$(dirname "$0")/.."
export TZ=UTC
git diff --quiet HEAD -- || { echo "Des modifications suivies ne sont pas dans HEAD." >&2; exit 1; }
version="$(python3 -B -c 'from videofr import __version__; print(__version__)')"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Version inattendue." >&2; exit 1; }
tag="v$version"
if [[ "${GITHUB_REF_TYPE:-}" == tag && "${GITHUB_REF_NAME:-}" != "$tag" ]]; then
    echo "La balise doit correspondre à $tag." >&2
    exit 1
fi
if git show-ref --verify --quiet "refs/tags/$tag"; then
    [[ "$(git rev-parse "$tag^{commit}")" == "$(git rev-parse HEAD)" ]] || {
        echo "$tag existe déjà pour un autre commit." >&2
        exit 1
    }
fi
base="gen-translater-$tag"
mkdir -p dist
for type in tar.gz zip; do
    git -c tar.umask=0022 archive --format="$type" --prefix="$base/" --output="dist/$base.$type" HEAD
done
(
    cd dist
    sha256sum "$base.tar.gz" "$base.zip" > SHA256SUMS
    sha256sum --check SHA256SUMS
)
echo "Archives de VideoFR $tag disponibles dans dist/"
