#!/usr/bin/env bash
# L’installation se fait dans le dossier décompressé, sans privilège administrateur.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
export HF_HUB_DISABLE_TELEMETRY=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
export PYTHONDONTWRITEBYTECODE=1

fail() { printf '%s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'HELP'
Usage : bash installer.sh [--check] [OPTIONS...]

  bash installer.sh                     Sous-titres en ligne de commande
  bash installer.sh complet             Bureau, Estelle, ambiance et intervenants
  bash installer.sh --check complet     Diagnostic local sans installation ni téléchargement

Le socle comprend Whisper Small et NLLB. Options cumulables :
  bureau       Interface PyQt6
  voix         Doublage français avec Estelle
  ambiance     Séparation des voix et de la musique avec Demucs
  locuteurs    Regroupement des intervenants
  medium, turbo, large-v3   Modèles de transcription supplémentaires
  gpu          Bibliothèques CUDA pour matériel NVIDIA compatible
  reference    Vérification du moteur vocal installé dans AI-Center
  --version    Version de VideoFR
  -h, --help   Cette aide

PYTHON sélectionne l’exécutable Python 3.13 à la création de .venv.
VIDEOFR_AI_CENTER indique le dossier des modèles partagés, si disponible.
HELP
}

case "${1:-}" in
    --help|-h) usage; exit 0 ;;
    --version) exec python3 -B run.py --version ;;
esac
check=false
if [[ "${1:-}" == --check ]]; then check=true; shift; fi
options=()
for option in "$@"; do
    case "$option" in
        complet) options+=(bureau voix ambiance locuteurs) ;;
        small|nllb|nllb-int8|medium|turbo|large-v3|bureau|gpu|voix|ambiance|locuteurs|reference)
            options+=("$option") ;;
        *) printf 'Option inconnue « %s ». Voir bash installer.sh --help.\n' "$option" >&2; exit 2 ;;
    esac
done

[[ "$(uname -s)" == Linux ]] || fail "VideoFR nécessite Linux."
command -v python3 >/dev/null || fail "Installer Python 3.11 ou plus récent."
python3 -B -c 'import sys; sys.exit(sys.version_info < (3, 11))' || fail "Python système 3.11 ou plus récent requis."
if [[ "$#" == 1 && "$1" == reference ]]; then exec python3 -B -m videofr.ai_center; fi
if $check; then exec python3 -B -m videofr.diagnostic "${options[@]}"; fi

python3 -B run.py --version
for tool in ffmpeg ffprobe; do
    command -v "$tool" >/dev/null || fail "Outil absent — $tool. Installer FFmpeg."
done
python3 -B -c 'from videofr.horsligne import offline; offline()' || fail "Vérifier libseccomp2 et les autorisations du système."
# Certaines extractions ZIP ne conservent pas le droit d’exécution.
for file in bureau traduire voir-vf installer.sh; do
    if [[ ! -x "$file" ]]; then chmod u+x "$file"; fi
done

python_base=.venv/bin/python
if [[ ! -x "$python_base" ]]; then
    py="${PYTHON:-}"
    if [[ -z "$py" ]]; then
        if command -v python3.13 >/dev/null; then
            py=python3.13
        elif python3 -B -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))'; then
            py=python3
        elif command -v uv >/dev/null; then
            py="$(uv --no-cache python find --no-project --system --no-python-downloads 3.13 2>/dev/null || true)"
        fi
    fi
    [[ -n "$py" ]] && command -v "$py" >/dev/null || fail "Installer Python 3.13 avec venv (ou uv python install 3.13), puis relancer. Voir docs/installation.md."
    "$py" -B -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))' || fail "La variable PYTHON doit désigner Python 3.13."
    "$py" -m venv .venv || fail "Création de .venv impossible. Vérifier le module venv de Python 3.13."
fi
"$python_base" -B -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))' || fail "L’environnement .venv nécessite Python 3.13. Voir docs/installation.md."

installer_env() {
    local env="$1"
    shift
    if [[ ! -x "$env/bin/python" ]]; then "$python_base" -m venv --without-pip "$env"; fi
    local -a pip=("$python_base" -m pip --python "$env/bin/python")
    "${pip[@]}" install --no-compile --extra-index-url https://download.pytorch.org/whl/cpu "$@"
    "${pip[@]}" check
}

packages=(-r locks/socle.lock)
models=(small nllb nllb-int8)
desktop=false
reference=false
for option in "${options[@]}"; do
    case "$option" in
        medium|turbo|large-v3) models+=("$option") ;;
        bureau) desktop=true ;;
        gpu) packages+=('nvidia-cublas-cu12>=12,<13' 'nvidia-cudnn-cu12>=9,<10') ;;
        voix|ambiance|locuteurs)
            packages+=(-r "locks/$option.lock")
            models+=("$option") ;;
        reference) reference=true ;;
    esac
done

if $desktop; then
    for tool in ffplay xdg-open; do
        command -v "$tool" >/dev/null || fail "Outil absent — $tool. Voir docs/installation.md."
    done
    qt=/usr/bin/python3
    if [[ -x .bureau/bin/python ]]; then qt=.bureau/bin/python; fi
    if ! "$qt" -B -c 'from videofr.desktop import qt_available; raise SystemExit(not qt_available())' 2>/dev/null; then
        installer_env .bureau 'PyQt6==6.10.2'
    fi
fi
printf 'Installation des bibliothèques de traitement…\n'
installer_env .venv "${packages[@]}"
printf 'Vérification des modèles partagés et installation des modèles manquants…\n'
"$python_base" -m videofr.installation "${models[@]}"
if $reference; then python3 -B -m videofr.ai_center; fi
if $desktop; then
    echo "Installation terminée. Lancer ./bureau"
else
    echo "Installation terminée. Consulter ./traduire --help"
fi
