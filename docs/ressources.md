# Ressources de l’interface

Le code de VideoFR est distribué sous [GPL-3.0-only](../LICENSE). Le bureau utilise la [version libre de PyQt6 sous GPL v3](https://www.riverbankcomputing.com/software/pyqt/intro), installée séparément. Les fichiers tiers ci-dessous conservent leurs licences et mentions d’origine.

Le bureau charge les ressources depuis `videofr/desktop/assets/`. Toutes les ressources nécessaires à son apparence sont locales.

| Ressource | Provenance et mentions |
| --- | --- |
| DM Sans, latin, graisses 400, 500 et 700 | [The DM Sans Project Authors](https://github.com/googlefonts/dm-fonts) · [SIL Open Font License](../videofr/desktop/assets/fonts/dm-sans/LICENSE) |
| Manrope, latin, graisse 600 | [The Manrope Project Authors](https://github.com/sharanda/manrope) · [SIL Open Font License](../videofr/desktop/assets/fonts/manrope/LICENSE) |
| Pictogrammes SVG Lucide | [Lucide Icons and Contributors](https://lucide.dev/) · [ISC et MIT pour les icônes dérivées de Feather](../videofr/desktop/assets/icons/LICENSE) |

Les polices sont des instances WOFF2 statiques obtenues avec FontTools à partir des sous-ensembles variables latins. Ce choix assure un rendu des graisses cohérent avec les versions de Qt qui ne sélectionnent pas correctement les axes variables. Pour les autres alphabets, Qt utilise les polices de substitution du système.

Le signe VideoFR et le visuel d’import sont dessinés par le bureau. Les captures du guide utilisent des phrases de démonstration et des voix de synthèse. Le paquet privé gen-uix n’est pas requis pour lancer l’application.

Les modèles sont installés séparément. Leurs sources et indications de licence figurent dans [Modèles, moteurs et sorties](modeles.md).
