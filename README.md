# Instructions → PDF

Programme local (Windows 10 / 11) qui parcourt le dossier **Instruction**, analyse le
contenu des images de chaque sous-dossier, reconstitue **l'ordre logique des pages**
et génère un PDF par sous-dossier, plus un rapport de traitement.

Tout fonctionne **hors ligne** : aucune image n'est envoyée sur Internet.

## Démarrage rapide

1. Placer le dossier `Instruction` (avec ses sous-dossiers d'images) à côté de ce fichier.
2. Double-cliquer sur **`run_app.bat`**.
3. Vérifier le chemin proposé, cliquer sur **Lancer l'analyse**.
4. Contrôler l'ordre détecté (glisser-déposer si besoin), puis **Générer les PDF**.
5. Les fichiers sont écrits dans `Instruction/PDF_Generated/`.

Pour lancer en console (messages d'erreur visibles) :

```bat
python app\main.py
```

## Installation des dépendances

```bat
python -m pip install -r requirements.txt
```

L'OCR utilisé par défaut est celui **intégré à Windows** (`winocr`) : il ne demande
aucune installation, fonctionne hors connexion et gère le français (`fr-FR`) et
l'arabe (`ar-SA`) si ces langues sont présentes dans Windows
*(Paramètres → Heure et langue → Langue et région)*.

Si **Tesseract OCR** (moteur libre) est installé, il est utilisé en priorité :

```bat
winget install UB-Mannheim.TesseractOCR
```

## Comment l'ordre des pages est déterminé

L'ordre des noms de fichiers n'est utilisé qu'en tout dernier recours. Par ordre de priorité :

1. **Numéros de page imprimés** lus dans le bas des pages : `3`, `Page 3`,
   `Page 3/6`, `page S / 6` (confusions OCR corrigées).
2. **Structure du document** : page de garde (en-tête officiel), `ANNEXE 1`,
   `ANNEXE 2 (suite)`, `FICHE N° 1`, sous-sections `3.1`, `3.2`…
3. **Continuité du texte** : une page dont la dernière phrase reste ouverte
   (« … relatifs à ») est suivie de celle qui commence en minuscule.
4. **Ordre des noms de fichiers** — uniquement si aucun indice n'a été trouvé ;
   le sous-dossier est alors signalé comme incertain.

La fiabilité est indiquée pour chaque sous-dossier :

| Fiabilité | Signification |
|---|---|
| `ordre fiable` | toutes les pages portent un numéro unique (ex. 1→6) |
| `à vérifier` | ordre reconstitué, quelques pages sans numéro |
| `ordre incertain` | aucun indice fort : l'ordre des fichiers a été conservé |

Les images concernées par une incertitude sont listées dans le rapport et
marquées ⚠ dans l'application, où l'ordre peut être corrigé avant génération.

## Garanties sur les fichiers

- Les images d'origine ne sont **jamais** modifiées, déplacées ou supprimées.
- Les sous-dossiers sources ne sont jamais modifiés.
- Seuls des PDF sont écrits dans `Instruction/PDF_Generated/`.
- Les JPEG et PNG sont **embarqués tels quels** (aucun réencodage) ; les autres
  formats (BMP, TIFF, WEBP, GIF) sont convertis **sans perte** via un dossier temporaire.
- Chaque page garde sa résolution et ses proportions ; l'orientation suit l'image.
- Relancer le traitement ne duplique rien : les PDF déjà présents sont conservés,
  sauf si l'option **Régénérer les PDF existants** est cochée.
- Les résultats OCR sont mis en cache dans `cache/` : une relance est beaucoup plus rapide.
  Supprimer ce dossier force une nouvelle analyse complète.

## Résultat produit

```
Instruction/
├── <sous-dossier 1>/
├── <sous-dossier 2>/
└── PDF_Generated/
    ├── <sous-dossier 1>.pdf
    ├── <sous-dossier 2>.pdf
    └── Rapport_Traitement.pdf
```

Le rapport indique le nombre de sous-dossiers traités, le nombre d'images analysées,
le PDF généré pour chacun, les erreurs et les images dont l'ordre reste à vérifier.

## Structure du code

```
app/
├── main.py              point d'entrée
├── core/
│   ├── images.py        découverte des images, doublons
│   ├── ocr.py           moteurs OCR (Windows / Tesseract) + cache
│   ├── analysis.py      numéros de page, annexes, sections, continuité
│   ├── ordering.py      reconstitution de l'ordre
│   ├── pdfgen.py        génération des PDF (img2pdf)
│   ├── report.py        rapport PDF
│   └── pipeline.py      orchestration
└── ui/
    ├── main_window.py   interface
    └── workers.py       threads d'analyse et de génération
tools/                   scripts de diagnostic et de test
```

## Limites connues

- Une page photographiée de travers est lue après rotation automatique, mais
  reste affichée telle quelle dans le PDF (l'image n'est jamais retouchée).
- Les pages sans numéro imprimé et sans structure identifiable (annexe, section)
  restent ambiguës : elles sont signalées et regroupées en fin de document.
- L'OCR arabe dépend de la présence du pack de langue arabe dans Windows ;
  sans lui, les documents arabes restent lisibles en français/anglais uniquement.
