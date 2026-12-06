# Pipeline de données touristiques

> État : **étape E1 (préparation)**. Ce document sera complété à chaque étape de la semaine 2.

## Objectif

Construire, de façon reproductible, un catalogue de **100 à 300 lieux touristiques de qualité à Marrakech**
à partir d'OpenStreetMap, puis le charger dans PostgreSQL/PostGIS.

## Vue d'ensemble

```
Overpass API ──► extract ──► data/raw/        (JSON brut, par lot, reprise possible)      E2
                 transform ─► data/processed/  (nettoyé, catégorisé, sans doublon)          E3
                 horaires  ─► statut de fiabilité des horaires (app/domain)                 E4
                 enrich ────► data/processed/  (valeurs par défaut, scores, sélection)      E5
                 load ──────► PostgreSQL/PostGIS (idempotent)                               E6
```

Chaque étape lit un fichier et en écrit un autre : on peut relancer une étape seule, inspecter les
données intermédiaires et tester chaque étape isolément. Seules la collecte (réseau) et le chargement
(base de données) ont des effets de bord.

## Organisation du code

```
backend/etl/
├── __main__.py          point d'entrée : python -m etl
├── cli.py               sous-commandes (une par étape, ajoutée avec l'étape)
├── settings.py          modèles de configuration (Pydantic, immuables) et chargement des YAML
└── config/
    ├── pipeline.yaml    paramètres techniques
    ├── categories.yaml  catégories et règles OpenStreetMap
    └── curation.yaml    règles de sélection du catalogue
```

## Configuration

Les trois fichiers YAML sont **validés au démarrage**. Toute erreur est signalée sous la forme
`fichier : champ : cause`, et tous les problèmes sont listés en une seule fois. Les champs inconnus sont
refusés, ce qui permet de détecter les fautes de frappe.

La configuration chargée est **immuable à tous les niveaux** :
- modèles gelés ;
- tuples à la place des listes ;
- vues en lecture seule à la place des dictionnaires.

Aucune étape ne peut donc la modifier par erreur.

### `pipeline.yaml` : paramètres techniques

| Section | Rôle |
|---|---|
| `area` | Nom et rectangle géographique (`bbox`) de la zone couverte |
| `overpass` | Serveurs, essayés dans l'ordre, User-Agent, délais, nouvelles tentatives avec délai croissant, pause entre requêtes |
| `collection` | Une requête par catégorie ; sauvegarde par lot pour reprendre une collecte interrompue |
| `dedup` | Seuils de dédoublonnage (voir la règle ci-dessous) |
| `paths` | Dossiers de données, relatifs à `backend/` et ignorés par Git |

**Règle de dédoublonnage :** deux lieux ne sont **jamais** fusionnés sur la seule proximité. Il faut à la
fois une distance faible, des noms similaires et la même catégorie. La configuration refuse une
similarité minimale des noms inférieure à 0,5.

### `categories.yaml` : catégories et règles OSM

Chaque catégorie définit :
- `code` (unique, `snake_case`) et `priority` (unique ; la plus petite valeur l'emporte si un lieu
  correspond à plusieurs catégories) ;
- `name_fr`, `name_en`, `icon` ;
- `estimated_defaults` : durée de visite et coût **estimés** ;
- `fallback_opening_hours` : horaires **supposés** ;
- `osm_rules` : règles de correspondance avec les tags OpenStreetMap.

**Format des règles :**

```yaml
osm_rules:
  - all: {tourism: [museum, gallery]}                 # tourism vaut museum OU gallery
  - all: {amenity: [place_of_worship], historic: "*"}  # les DEUX conditions ; "*" = valeur quelconque
```

Le lieu appartient à la catégorie si **au moins une** règle correspond. Une règle `all` exige
**toutes** ses conditions. Le format objet (`all: …`) permettra d'ajouter d'autres opérateurs sans
modifier les règles existantes. Chaque fichier porte un numéro de `version` pour faire évoluer le
format proprement.

**Ajouter une catégorie :**
1. Copier un bloc dans `categories.yaml`.
2. Choisir un code et une priorité uniques.
3. Ajouter son objectif dans `curation.yaml`, sous `diversity.per_category`. Cet ajout est obligatoire :
   la configuration est refusée si une catégorie n'a pas d'objectif.
4. Vérifier avec `python -m etl config`.

### Valeurs estimées et horaires supposés

| Bloc | Statut obligatoire | Signification |
|---|---|---|
| `estimated_defaults` | `status: estimated` | Durée et coût **estimés**, utilisés uniquement si la donnée réelle manque. Ils ne sont jamais présentés comme vérifiés. |
| `fallback_opening_hours` | `status: assumed` | Horaires **supposés**, appliqués uniquement si les horaires réels sont inconnus, comme contrainte souple avec avertissement. |

- Tout autre statut est refusé par la validation.
- La commande `config` affiche « (estimé) » et « (hypothèse) » à côté de chaque valeur.
- **Un horaire inconnu n'est jamais interprété comme « fermé ».**

### `curation.yaml` : sélection du catalogue

La qualité et la diversité priment sur le respect strict des objectifs :
- `min_quality` est un **seuil strict**. Un lieu en dessous n'est jamais retenu, même si sa catégorie
  manque de lieux ; le manque est signalé dans le rapport.
- `per_category.min` et `target` sont des **objectifs indicatifs**.
- `per_category.max` et `max_share_per_category` sont des **plafonds** qui garantissent la diversité.
- `ranking` donne les poids du score de classement : qualité et popularité, de somme 1.

## Commandes

Elles s'exécutent dans le conteneur `api` :

```powershell
docker compose run --rm api python -m etl --help
docker compose run --rm api python -m etl config
docker compose run --rm api python -m etl config --config-dir chemin/vers/autre/config
```

Le dossier de configuration peut aussi être fourni par la variable d'environnement `ETL_CONFIG_DIR`.

| Code de sortie | Signification |
|---|---|
| 0 | Succès |
| 1 | Configuration invalide (détail sur la sortie d'erreur) |
| 2 | Commande mal utilisée |

## Tests

```powershell
docker compose run --rm api pytest tests/unit
```

Les tests unitaires du pipeline n'utilisent ni le réseau ni la base de données.

## Données et licence

Les données proviennent d'OpenStreetMap (© OpenStreetMap contributors, licence ODbL). Les données brutes
et intermédiaires (`backend/data/`) ne sont pas versionnées. L'attribution sera reprise dans le README
avec la première publication de données dérivées.
