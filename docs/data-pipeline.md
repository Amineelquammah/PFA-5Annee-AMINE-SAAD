# Pipeline de données touristiques

> État : **étapes E1 (préparation) et E2 (collecte Overpass)**. Ce document sera complété à chaque étape de la semaine 2.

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
├── extract/             E2 : collecte Overpass
│   ├── query_builder.py   règles OSM -> requête Overpass QL (une par catégorie)
│   ├── overpass_client.py HTTP, nouvelles tentatives, serveur de secours, validation des réponses
│   ├── raw_store.py       dossier de collecte, manifeste, écritures atomiques, reprise
│   ├── elements.py        relecture des fichiers bruts (coordonnées, tags, fusion par identifiant OSM)
│   ├── service.py         orchestration d'une collecte (testable sans réseau)
│   └── command.py         sous-commande extract et rapport affiché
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

## Collecte (E2) : `python -m etl extract`

### Zone de collecte

La collecte porte sur le rectangle défini dans `pipeline.yaml` (`area.bbox`) :

| Sud | Ouest | Nord | Est |
|---|---|---|---|
| 31.54 | -8.09 | 31.72 | -7.88 |

- Il englobe la **commune de Marrakech** (relation OSM 2799538, `admin_level=8`), dont l'emprise
  vérifiée le 2026-12-04 est S 31.5442, O -8.0893, N 31.7104, E -7.8847, arrondie vers l'extérieur.
- C'est une **zone de collecte**, pas la limite administrative : un rectangle contient aussi quelques
  lieux hors commune. Le filtrage éventuel relève des étapes suivantes.
- Zones couvertes : médina, Guéliz, Hivernage, Palmeraie, Menara, Agdal. Zones exclues : Agafay,
  vallée de l'Ourika, Atlas.

### Requêtes

Une requête par catégorie, générée à partir de `osm_rules`. Exemple réel pour `museum` :

```
[out:json][timeout:90][bbox:31.54,-8.09,31.72,-7.88];
(
  nwr["tourism"~"^(museum|gallery)$"];
  nwr["amenity"="arts_centre"];
);
out center tags;
```

- `nwr` : nœuds, voies et relations. Un monument dessiné comme un bâtiment est une voie.
- `out center tags` : les tags et un point central pour les voies et relations, sans la géométrie
  complète. Les réponses restent légères.
- Plusieurs valeurs utilisent une expression régulière **ancrée** (`^(a|b)$`) : `museum` ne capture
  pas `museum_shop`.
- Un lieu qui correspond à plusieurs catégories apparaît dans plusieurs lots. Il est fusionné **sur
  son seul identifiant OSM** (type + id), jamais sur son nom ou sa position. Ce dédoublonnage relève
  de E3.

### Fiabilité des appels

| Situation | Comportement |
|---|---|
| HTTP 429, 502, 503, 504, délai dépassé, erreur réseau | Nouvel essai après `5 s, 10 s, 20 s…` (plafond `backoff_max_s`) ; `Retry-After` respecté s'il est plus long |
| Essais épuisés sur un serveur | Passage au serveur suivant de `overpass.endpoints` |
| HTTP 400 (requête invalide) | Arrêt immédiat : réessayer ne servirait à rien |
| Autre code HTTP | Passage immédiat au serveur suivant |
| Tous les serveurs en échec | Lot marqué `failed`, la collecte continue avec les catégories suivantes |

Une pause (`pause_between_queries_s`) sépare deux requêtes pour respecter les serveurs publics. Le
User-Agent est générique et ne contient aucune donnée personnelle.

### Réponses refusées

Une réponse HTTP 200 n'est **jamais** acceptée sans vérification. Elle est refusée, puis réessayée,
si :
- elle n'est pas du JSON (page d'erreur HTML, JSON tronqué) ;
- elle contient `remark`. Overpass signale ainsi une erreur d'exécution (délai dépassé, mémoire
  insuffisante), et les résultats sont alors **partiels** ;
- `elements` est absent ou n'est pas une liste ;
- la date des données OSM (`osm3s.timestamp_osm_base`) est absente.

Une réponse refusée n'est jamais écrite sur le disque.

### Stockage brut et reprise

```
backend/data/raw/20261206T121825Z/
├── manifest.json     zone, empreinte de la configuration, état de chaque lot
├── museum.json       réponse Overpass : octets EXACTS reçus
└── ...
```

- **Conservation intégrale** : les octets reçus sont écrits tels quels, sans réécriture du JSON.
  Les métadonnées (`version`, `generator`, `osm3s`), les éléments et tous les tags sont conservés.
- **Écritures atomiques** : fichier temporaire, `fsync`, puis renommage. Une coupure ne laisse jamais
  de fichier à moitié écrit.
- **Manifeste** : pour chaque lot, son statut (`pending`, `done` ou `failed`), le serveur utilisé,
  l'empreinte SHA-256 de la requête et celle du fichier, le nombre d'éléments, la date des données OSM
  et l'erreur éventuelle.
- **Reprise** (`--resume latest` ou `--resume <identifiant>`) : seuls les lots non terminés sont
  collectés, ainsi que ceux dont la requête a changé ou dont le fichier est absent ou corrompu
  (empreinte différente). La reprise est refusée si la zone de collecte a changé, car mélanger deux
  zones fausserait le catalogue.
- **Persistance** : `./backend` est monté dans le conteneur (`./backend:/app`). Les fichiers
  écrits dans `/app/data/raw` sont donc sur la machine hôte et survivent à `docker compose down`.
  Le dossier est ignoré par Git (`.gitignore` : `backend/data/raw/`).

### Exemple réel (2026-12-06)

Collecte interrompue après le premier lot, puis reprise avec `--resume latest` :
- `museum` n'a pas été recollecté ;
- `monument` a été obtenu sur le serveur de secours après 5 réponses HTTP 502 du serveur principal ;
- 9 lots sur 9 terminés, 1 710 éléments lus, dont 1 707 uniques ;
- 0 élément sans coordonnées.

Ces volumes sont **bruts** : la sélection de 100 à 300 lieux a lieu en E5.

## Commandes

Elles s'exécutent dans le conteneur `api` :

```powershell
docker compose run --rm api python -m etl --help
docker compose run --rm api python -m etl config
docker compose run --rm api python -m etl config --config-dir chemin/vers/autre/config
docker compose run --rm api python -m etl extract                  # nouvelle collecte
docker compose run --rm api python -m etl extract --resume latest  # reprendre la dernière
```

Une collecte en cours s'interrompt proprement avec `Ctrl+C`. La commande affiche alors la ligne à
utiliser pour la reprendre.

Le dossier de configuration peut aussi être fourni par la variable d'environnement `ETL_CONFIG_DIR`.

| Code de sortie | Signification |
|---|---|
| 0 | Succès |
| 1 | Configuration invalide, ou collecte à reprendre introuvable ou incohérente |
| 2 | Commande mal utilisée |
| 3 | Collecte incomplète : au moins un lot en échec, à relancer avec `--resume` |
| 130 | Collecte interrompue par l'utilisateur (`Ctrl+C`) |

## Tests

```powershell
docker compose run --rm api pytest tests/unit
```

Les tests unitaires du pipeline n'utilisent ni le réseau ni la base de données. Les réponses
d'Overpass sont simulées avec `respx`, à partir de fichiers dans `tests/fixtures/overpass/`.

Un test sur un vrai serveur Overpass, avec une seule petite requête, est exclu par défaut. Il se
lance manuellement :

```powershell
docker compose run --rm api pytest -m live
```

`httpx` (0.29.0) est une dépendance d'exécution, dans `requirements.txt`. L'image Docker et les tests
utilisent donc la même version. Un test vérifie que les versions figées correspondent aux versions
installées.

## Données et licence

Les données proviennent d'OpenStreetMap (© OpenStreetMap contributors, licence ODbL). Les données brutes
et intermédiaires (`backend/data/`) ne sont pas versionnées. L'attribution sera reprise dans le README
avec la première publication de données dérivées.
