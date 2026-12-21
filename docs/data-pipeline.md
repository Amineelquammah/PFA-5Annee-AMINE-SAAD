# Pipeline de données touristiques

> État : **étapes E1 (préparation) à E6 (chargement en base)**. Le catalogue de la collecte `20261206T121825Z` est chargé dans la base `tourisme` depuis le 2026-12-21 (170 lieux).

## Objectif

Construire, de façon reproductible, un catalogue d'**au plus 170 lieux touristiques de qualité à Marrakech** (alerte sous 100)
à partir d'OpenStreetMap, puis le charger dans PostgreSQL/PostGIS.

## Vue d'ensemble

```
Overpass API ──► extract ──► data/raw/        (JSON brut, par lot, reprise possible)      E2
                 transform ─► data/processed/  (nettoyé, catégorisé, sans doublon)          E3
                 hours ─────► data/processed/  (horaires interprétés, fiabilité)            E4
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
├── transform/           E3 : nettoyage, normalisation et dédoublonnage
│   ├── provenance.py      origine, source et dates de chaque valeur
│   ├── names.py           nettoyage des noms, nom affiché, clés de comparaison, similarité
│   ├── classify.py        tags OSM -> catégorie métier (règles d'E1)
│   ├── geo.py             validation des coordonnées, distance, recherche des voisins
│   ├── validate.py        élément -> candidat ou rejet motivé ; attributs facultatifs
│   ├── dedup.py           fusion sûre / ambiguë / distincts, fusion traçable
│   ├── decisions.py       décisions humaines sur les cas ambigus
│   ├── output.py          écriture déterministe des sorties
│   ├── service.py         orchestration (conservation vérifiée)
│   └── command.py         sous-commande transform et rapport affiché
├── hours/               E4 : horaires d'ouverture (logique dans app/domain/opening_hours/)
│   ├── service.py         lecture d'E3, analyse de chaque lieu, rapport, conservation vérifiée
│   └── command.py         sous-commande hours et rapport affiché
├── enrich/              E5 : enrichissement et sélection (ADR 006)
│   ├── inputs.py, schema.py  E5.1 : lecture et rapprochement des sorties E3/E4
│   ├── values.py          E5.2 : coût et durée avec provenance
│   ├── hours.py           E5.3 : horaires supposés, séparés des horaires réels
│   ├── scoring.py         E5.4 : fiabilité, complétude, qualité, osm_notoriety_proxy
│   ├── relevance.py       E5.4 : pertinence touristique
│   ├── decisions.py       E5.5 : décisions humaines et groupes ambigus
│   ├── selection.py       E5.6 : sélection du catalogue (étape pure, sans écriture)
│   ├── service.py         E5.7 : orchestration, construction et contrôle des trois fichiers
│   ├── publish.py         E5.7 : publication groupée et reprise
│   └── command.py         sous-commande enrich et résumé affiché
├── load/                E6 : chargement dans PostgreSQL/PostGIS (ADR 007)
│   ├── reader.py          E6.2 : lecture et contrôle de la publication E5.7, chaîne d'empreintes
│   ├── mapping.py         E6.2 : conversion en valeurs de colonnes (pure, sans base)
│   ├── service.py         E6.3 : transaction unique, verrou, UPSERT, désactivation, catalogue_loads
│   └── command.py         E6.4 : sous-commande load et résumé affiché
└── config/
    ├── pipeline.yaml              paramètres techniques
    ├── categories.yaml            catégories et règles OpenStreetMap
    ├── curation.yaml              règles de sélection du catalogue
    ├── review_decisions.yaml      décisions humaines sur les doublons ambigus (E3)
    └── catalogue_decisions.yaml   décisions humaines de curation du catalogue (E5.5)
```

La logique des horaires est dans `backend/app/domain/opening_hours/` pour être réutilisée par l'API :
`corrections.py` (corrections tracées), `analyzer.py` (classement, grille hebdomadaire),
`evaluation.py` (ouvert / fermé / inconnu à une date), `schema.py` (structure produite).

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
similarité minimale des noms inférieure à 0,5. Les seuils `review_*` délimitent la zone **ambiguë**
(voir E3) : elle doit être plus large que la zone de fusion, ce que la validation vérifie.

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
- `catalogue.target_total` (170) est le **plafond effectif** de la sélection, jamais forcé à la hausse ;
  `catalogue.min_total` (100) un seuil d'alerte ; `catalogue.max_total` (300) une borne de validation
  de la configuration, sans effet direct sur la sélection.
- `per_category.min` et `target` sont des **objectifs indicatifs**. La sélection complète ensuite chaque
  catégorie jusqu'à son maximum, dans la limite de `target_total`.
- `per_category.max` et `max_share_per_category` sont des **plafonds** qui garantissent la diversité.
- `ranking` donne les poids du score de classement : `quality` (au moins 0,70) et `osm_notoriety_proxy`,
  indice indirect de notoriété issu d'OpenStreetMap ; leur somme vaut 1.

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

Ces volumes sont **bruts** : la sélection d'au plus 170 lieux a lieu en E5.

## Nettoyage et dédoublonnage (E3) : `python -m etl transform`

### Principes

- **Les données brutes sont seulement lues.** Les empreintes SHA-256 sont vérifiées à la lecture.
  Une collecte incomplète est refusée.
- **Rien ne disparaît en silence.** Chaque élément OSM d'entrée apparaît exactement une fois en
  sortie, comme source d'un lieu ou comme rejet motivé. Sinon le traitement s'arrête avant
  d'écrire quoi que ce soit.
- **Rien n'est inventé.** Aucune description, aucun tarif, aucune durée, aucun horaire supposé.
  Les valeurs estimées d'E1 ne sont pas appliquées en E3. `opening_hours` est transmis **brut**
  à E4.
- **Le traitement est reproductible.** Mêmes données brutes et même configuration donnent les mêmes
  octets en sortie : aucune date d'exécution dans les fichiers, tri stable.

### Étapes

1. **Lecture** de tous les lots, y compris les éléments sans coordonnées. Un élément présent dans
   plusieurs lots est réuni sur son identifiant OSM et garde **les dates de chaque lot**.
2. **Validation**. Le premier motif rencontré est retenu (voir le tableau ci-dessous).
3. **Classification** recalculée à partir des tags avec les règles d'E1. La plus petite priorité
   l'emporte, les autres catégories restent comme catégories secondaires.
4. **Noms** nettoyés et normalisés.
5. **Dédoublonnage**, puis fusion traçable des doublons certains.

### Motifs de rejet : données manquantes, invalides ou exclusions

| Motif | Nature | Exemple |
|---|---|---|
| `malformed` | invalide | type OSM inconnu, identifiant absent |
| `coord_missing` | **manquante** | voie sans `center` |
| `coord_invalid` | invalide | NaN, hors limites, (0, 0) |
| `outside_area` | invalide | centre d'une voie hors de la zone de la collecte |
| `not_classifiable` | exclusion | aucune règle de `categories.yaml` ne correspond |
| `lifecycle` | exclusion | `disused:*`, `abandoned:*`, `demolished:*`, `was:*`, `construction:*`… |
| `not_accessible` | exclusion | `access=private` ou `access=no` |
| `name_missing` | **manquante** | aucun tag `name`, `name:fr`, `name:en`, `name:ar` |
| `name_invalid` | invalide | le nom existe mais se réduit à un seul mot générique (« Café », « Musée »), à la ville (« مراكش »), à une voie (« شارع بمراكش ») ou à moins de deux lettres |

Chaque rejet est écrit dans `rejected.json`, avec ses tags d'origine et ses lots.

### Noms

- **Nettoyage** : Unicode NFC, caractères invisibles et de contrôle supprimés, espaces regroupés,
  apostrophes et guillemets uniformisés.
- **Noms bilingues** : un `name` qui contient les deux écritures (« Bab Agnaou باب أكناو ») est
  séparé. La partie arabe sert de nom arabe si `name:ar` est absent. La partie latine n'est
  **pas** supposée française.
- **Nom affiché**, dans l'ordre : `name:fr`, partie latine de `name`, `name:en`, `name`, `name:ar`.
- **Casse** : seulement pour un nom écrit entièrement en majuscules (« CAFE INWA » → « Cafe
  Inwa »). Les sigles sont conservés (« KFC »).
- **Traçabilité** : la valeur brute, la source et les transformations appliquées (`changes`)
  sont toujours conservées.
- **Nom fait de plusieurs mots génériques** (« Bazaar Cafe ») : il peut s'agir d'un vrai
  établissement. Le lieu est conservé, avec l'avertissement `generic_name`.
- **Comparaison** : clé sans accents ni ponctuation. Pour l'arabe : diacritiques supprimés,
  `أإآ` → `ا`, `ة` → `ه`, `ى` → `ي`. La similarité est calculée avec `difflib`, avec et sans
  ordre des mots, et **uniquement entre variantes de même écriture**.

### Attributs et provenance

Chaque lieu porte 11 attributs suivis : `opening_hours`, `website`, `phone`, `email`, `wikidata`,
`wikipedia`, `description`, `fee`, `charge`, `cuisine` et `street`. Pour chacun :

- `status` : `present`, `missing` (aucun tag) ou `invalid` (tag présent mais inexploitable,
  par exemple `wikidata=foo`). Un attribut manquant ou invalide ne provoque **jamais** de rejet ;
- `raw` : la valeur OSM d'origine, toujours conservée ;
- `provenance` : `origin` (`osm` en E3 ; `manual`, `external`, `estimated` et `assumed` sont
  réservés aux étapes suivantes), `source` (`osm:node/123`) et `collections` (lot,
  `retrieved_at`, `osm_data_as_of`) ;
- `alternatives` : les valeurs non retenues, avec leur propre provenance.

### Dédoublonnage : trois issues

Seules les paires proches (≤ `review_max_distance_m`) ou partageant le même `wikidata` sont
comparées, grâce à un index en grille.

| Issue | Conditions |
|---|---|
| **Fusion sûre** | même catégorie **et** distance ≤ 50 m **et** noms similaires (≥ 0,85) **et** aucun conflit d'identifiant. Un même `wikidata` **remplace le critère du nom**, mais jamais la distance ni la catégorie |
| **Ambiguë** | rien n'est fusionné, la paire est listée pour revue. Cas : critères de fusion réunis mais conflit (`wikidata`, domaine du site web ou téléphone différents) ; noms similaires mais catégories différentes ; même `wikidata` au-delà de 50 m ou dans une autre catégorie ; noms similaires entre 50 et 150 m ; noms proches (0,70 à 0,85) ; noms identiques une fois retirés les mots génériques |
| **Distincts** | tous les autres cas, **y compris deux lieux à 0 m portant des noms différents** |

**Garde-fou anti-chaîne** : si A ressemble à B et B à C mais pas A à C, le groupe entier devient
ambigu (`decided_by: chain`).

**Fusion traçable** :
- le lieu principal est choisi de façon déterministe : `wikidata`, puis le plus d'attributs
  présents, le plus de tags, relation > voie > nœud, puis le plus petit identifiant ;
- coordonnées du lieu principal, sans moyenne ;
- un attribut absent du lieu principal est pris dans une autre source, **avec sa provenance** ;
- les valeurs divergentes restent dans `alternatives` (avertissement `conflict_<attribut>`) ;
- les tags complétés sont tracés dans `tag_origins`, les tags divergents dans `tag_conflicts` ;
- les **tags d'origine de chaque source** sont conservés intégralement dans `sources`.

### Décisions humaines (`review_decisions.yaml`)

```yaml
version: 1
decisions:
  - members: [node/3498493255, node/3498492938]
    action: merge            # ou keep_separate
    reason: "même établissement, vérifié sur place"
```

- Une décision l'emporte sur la décision automatique et est tracée (`decided_by: manual`).
- Un fichier mal formé arrête la commande (code 1).
- Une décision qui cite un élément absent ou rejeté n'est pas appliquée et produit un
  **avertissement** : une nouvelle collecte peut légitimement ne plus contenir un élément
  supprimé d'OSM.

### Sorties

```
backend/data/processed/<collecte>/clean/   (ignoré par Git)
├── places.json       lieux nettoyés : nom, coordonnées, attributs avec provenance, sources
├── rejected.json     rejets : motif, nature (missing/invalid/excluded), détail, tags, lots
├── duplicates.json   groupes fusionnés et ambigus, avec critères mesurés et raisons
└── report.json       empreintes des entrées, compteurs, rejets par motif et par catégorie,
                      complétude des attributs, conflits, décisions, vérification de conservation
```

### Résultat sur la collecte réelle `20261206T121825Z`

- 1 707 éléments uniques : 833 valides, 874 rejetés, **823 lieux** ;
- **11 fusions automatiques** proposées, vérifiées une à une sur la carte : **9 conservées**,
  **2 annulées** par des décisions `keep_separate` (« Fish Restaurant », nom descriptif sans autre
  preuve ; « Pensee », deux nœuds créés à la suite à 40 m). Il reste **9 fusions** (10 éléments
  absorbés) et **19 cas ambigus** à revoir ;
- rejets : 847 `name_missing` (dont 674 jardins et parcs sans nom), 17 `not_accessible`,
  7 `name_invalid`, 3 `outside_area` ;
- deux exécutions produisent des fichiers identiques ; les données brutes sont inchangées.

**Limite connue** : quand `name:fr` n'est pas la traduction de `name` (par exemple `name` =
« Safra de Gueliz », `name:fr` = « Casa José », probablement un ancien nom), la règle d'ordre
affiche `name:fr`. Les deux noms et leur provenance sont conservés (`variants`,
`name_alternatives`, `sources`). La règle générale n'est pas modifiée à ce stade.

Ces volumes restent **avant sélection** : le catalogue final d'au plus 170 lieux est construit en E5.

## Horaires d'ouverture (E4) : `python -m etl hours`

Formats pris en charge, corrections, sémantique et limites : voir
[opening-hours.md](opening-hours.md). Choix de la bibliothèque : [ADR 005](adr/005-interpretation-horaires.md).

### Principes

- l'entrée `clean/places.json` est **lue seulement** ; son empreinte SHA-256 est enregistrée et
  vérifiée après l'écriture ;
- **conservation** : chaque lieu d'entrée a exactement un enregistrement en sortie ;
- la valeur OSM brute est conservée ; chaque correction est tracée (nom, avant, après) ;
- **inconnu ne veut jamais dire fermé** ; aucun horaire de repli n'est appliqué ;
- sorties déterministes : la grille hebdomadaire dépend de la date des données
  (`osm_data_as_of`), pas de l'horloge.

### Sorties

```
backend/data/processed/<collecte>/hours/   (ignoré par Git)
├── places_hours.json   un enregistrement par lieu : analyse des horaires + attribut E3 d'origine
└── hours_report.json   entrées et empreintes, statuts, catégories, corrections, avertissements,
                        valeurs non interprétées, vérification de conservation
```

### Résultat sur la collecte réelle `20261206T121825Z`

- 823 lieux, dont 149 avec un tag `opening_hours` (107 valeurs distinctes) ;
- `parsed` 138, `parsed_with_corrections` 10, `uninterpretable` 1 (`We-Mo`), `invalid_syntax` 0,
  `missing` 674 ;
- `hours_status` : `osm_parsed` 148, `osm_unparsed` 1, `unknown` 674 ;
- corrections : `weekday_list_spaces` 3, `detached_comment` 1, `selectorless_rules_joined` 3,
  `open_end_unknown` 3 ;
- 9 lieux 24 h/24, 1 toujours fermé, 20 passages de minuit (dont 3 `overnight_uncertain`),
  12 lieux avec au moins une pause dans la journée, 2 horaires variables dans l'année (saisons, soleil) ;
- deux exécutions produisent des fichiers identiques ; les sorties E3 et les données brutes sont
  inchangées.

## Enrichissement et sélection (E5) : `python -m etl enrich`

Règles, contrat des fichiers et publication : voir [ADR 006](adr/006-enrichissement-selection.md).

### Principes

- les sorties E3/E4 et la configuration sont **lues seulement** ; leurs empreintes SHA-256 sont
  enregistrées puis vérifiées avant publication : un fichier modifié pendant l'exécution fait
  refuser la publication ;
- rien n'est inventé : les données E3 et E4 sont copiées telles quelles, chaque valeur calculée
  indique son origine (`osm`, `estimated`, `assumed`, `manual`) ;
- l'objectif de 170 lieux est un plafond, jamais forcé : les manques sont signalés dans le rapport ;
- sorties déterministes, sans date d'exécution ;
- les trois fichiers sont publiés ensemble ou pas du tout.

### Étapes

Chaque étape est appelée une seule fois, dans cet ordre :

1. résolution de la collecte (`--run`, `latest` par défaut) et reprise d'une publication
   interrompue ;
2. lecture unique des octets de configuration, contrôle de leur cohérence avec la configuration
   chargée, décisions de `catalogue_decisions.yaml` ;
3. E5.1 lecture et rapprochement des entrées ; E5.2 coût et durée ; E5.3 horaires supposés ;
   E5.4 scores et pertinence ; E5.5 décisions humaines ; E5.6 sélection ;
4. E5.7 construction des trois documents, contrôles (identifiants, rangs et phases, comptes,
   chaîne d'empreintes, entrées et configuration inchangées), publication.

### Sorties

```
backend/data/processed/<collecte>/enriched/   (ignoré par Git)
├── places_enriched.json    tous les lieux : données E3/E4, valeurs calculées, scores, pertinence,
│                           décisions, avertissements ; empreintes des entrées et de la configuration
├── catalogue.json          lieux sélectionnés : enregistrement enrichi complet + rang et phase ;
│                           empreinte de places_enriched.json
└── selection_report.json   paramètres, totaux, catégories, quotas, exclusions, motifs, liste de
                            revue, distributions, avertissements ; empreintes des deux autres fichiers
```

Le rapport ne contient pas sa propre empreinte ; la commande affiche celles des trois fichiers.

Pendant la publication apparaissent, à côté de `enriched/`, `.enriched.staging/` (nouveau jeu en
préparation) et `.enriched.previous/` (sauvegarde de l'ancien jeu le temps du remplacement). Ils
disparaissent à la fin ; s'ils restent après une interruption, l'exécution suivante les traite
avant tout calcul. Si la restauration d'une sauvegarde échoue, celle-ci est conservée et l'erreur
indique son chemin (`Récupération manuelle : …`). Sur le volume Windows monté dans le conteneur,
un fichier de `enriched/` ouvert dans un éditeur peut faire échouer le remplacement (`EACCES`) :
le fermer puis relancer.

### Résultat sur la collecte réelle `20261206T121825Z`

- 823 lieux enrichis, 820 éligibles, 2 exclus par décision (Jemaa el-Fna), **818 candidats** ;
- **170 lieux sélectionnés** : 75 en phase `minimum`, 80 en `target`, 15 en `fill` ;
- restaurants et cafés : 68 / 170 = 40 %, égal au plafond ; aucun lieu retiré par le contrôle final
  du plafond (`removed_by_food_cap` 0) ;
- 17 candidats bloqués par ambiguïté (15 composantes, un représentant chacune) ;
- minimum impossible : `religious_site`, 1 candidat pour un minimum de 3 (`not_enough_candidates`).
  Aucun autre objectif non atteint ni aucune alerte globale ; le minimum impossible de
  `religious_site` est signalé séparément ;
- fichiers : `places_enriched.json` 10 197 253 octets, `catalogue.json` 2 208 296 octets,
  `selection_report.json` 166 813 octets ;
- deux exécutions successives produisent les mêmes SHA-256 pour les trois fichiers ; les sorties
  E3/E4 et la configuration sont inchangées ;
- audit en lecture seule des trois fichiers : 10 vérifications sur 10 réussies (JSON valides,
  nombres de lieux, identifiants, rangs, phases, plafond restauration, quota impossible, empreintes,
  cohérence des statistiques, distributions et avertissements avec les données).

Détail par catégorie, motifs de non-sélection et limites : [ADR 006](adr/006-enrichissement-selection.md),
« Résultats de simulation » (chiffres identiques à la publication réelle).

## Chargement en base (E6) : `python -m etl load`

Décisions, schéma et transaction : voir [ADR 007](adr/007-chargement-catalogue-postgis.md).

### Principes

- seule entrée : la publication E5.7 `enriched/` d'une collecte, **lue seulement**. `catalogue.json`
  fournit les lieux ; `places_enriched.json` et `selection_report.json` servent aux contrôles
  (chaîne d'empreintes, compteurs) et aux horaires par défaut des catégories ;
- **rien n'est recalculé** : scores, valeurs, horaires et sélection viennent d'E5. L'enregistrement
  complet de chaque lieu est conservé dans `pois.enriched` ;
- tous les contrôles ont lieu **avant toute connexion** : collecte (`--run`, `latest` par défaut),
  publication interrompue (`.enriched.staging/` ou `.enriched.previous/`), `format_version`,
  empreintes, `run_id`, compteurs, identifiants, rangs, catégories, empreinte de
  `categories.yaml`, valeurs (types, précisions, plages). Tous les problèmes sont signalés ensemble ;
- **une seule transaction**, ouverte par un verrou consultatif : un second chargement attend la fin
  du premier. Toute erreur annule tout ; la base reste dans l'état du chargement précédent ;
- **idempotent** : un catalogue identique au dernier chargement n'est pas rechargé (« déjà
  chargé », aucune écriture). Aucune option `--force` ;
- les lieux sont rapprochés par `place_id` : leur identifiant SQL ne change jamais. Un lieu retiré
  du catalogue est **désactivé**, jamais supprimé (les itinéraires restent valides) ; il est
  réactivé, avec le même identifiant, s'il réapparaît ;
- chaque chargement réussi est tracé dans `catalogue_loads` (collecte, empreintes, compteurs) ;
- les itinéraires ne sont jamais lus ni modifiés.

### Base cible

La base est celle de `DATABASE_URL` (dans le conteneur `api` : `tourisme`). Elle doit être migrée
avec la révision `de869bf5c517` (migration n° 2, E6.1) avant le premier chargement. Le résumé
affiche le nom, l'hôte et le port de la base ; l'utilisateur, le mot de passe et l'URL ne sont
jamais affichés, ni dans le résumé ni dans les messages d'erreur.

```
Chargement du catalogue de la collecte 20261206T121825Z
  Base : tourisme (db:5432)
  Chargé : catalogue_loads n° 1, 170 lieux
    insérés 170, mis à jour 0, réactivés 0 ; désactivés 0
```

Un catalogue déjà chargé affiche `Catalogue déjà chargé (catalogue_loads n° 1) : aucune écriture`
(code 0). Une erreur est affichée sur la sortie d'erreur, préfixée par `Erreur :` et, pour un échec
du chargement, par le nom de l'étape (`connexion`, `lieux manuels`, `validation`…).

### Sauvegarde et retour arrière

Avant une migration ou un chargement sur une base qui contient des données utiles, la sauvegarder
au format PostgreSQL custom, hors du dépôt :

```powershell
docker compose exec db pg_dump -U tourisme -d tourisme -Fc -f /tmp/tourisme.dump
docker compose cp db:/tmp/tourisme.dump C:\Dev\Backups\PFA_Tourisme\tourisme.dump
docker compose exec db pg_restore --list /tmp/tourisme.dump
docker compose exec db rm /tmp/tourisme.dump
```

`docker compose cp` copie le fichier octet pour octet (pas de redirection de la sortie standard,
qui pourrait altérer un fichier binaire sous PowerShell).

Retour arrière : tant que `pois` est vide, `alembic downgrade 77e63fbd415c` est possible. Une fois
des lieux chargés, la descente est refusée (garde-fou de la migration n° 2) : restaurer la
sauvegarde, ou appliquer la réinitialisation volontaire décrite dans l'ADR 007 (section 5), qui
vide `pois` puis `catalogue_loads` et est refusée tant que des itinéraires existent.

### Résultat sur la base `tourisme` (2026-12-21)

1. Contrôles préalables : publication `20261206T121825Z` acceptée par le lecteur et la conversion,
   sans connexion ; base en `77e63fbd415c`, tables vides.
2. Sauvegarde `pg_dump -Fc` hors du dépôt, vérifiée avec `pg_restore --list`.
3. Migration : `alembic upgrade de869bf5c517` (révision explicite, jamais `head`).
4. Premier chargement, `python -m etl load --run 20261206T121825Z` :
   - 170 lieux insérés (0 mis à jour, 0 réactivé, 0 désactivé) et 9 catégories ;
   - `catalogue_loads` n° 1 : empreintes du catalogue (`dc5a759b…`), de `places_enriched.json`
     (`0360579d…`) et de `categories.yaml` (`8312960e…`) ;
   - par catégorie : restaurant 45, monument 25, museum 24, souk_craft 24, cafe 23,
     garden_park 12, hammam_spa 8, square_viewpoint 8, religious_site 1, égaux au rapport de
     sélection ; phases `minimum` 75, `target` 80, `fill` 15 ; rangs 1 à 170 ;
   - coordonnées relues (`ST_X`, `ST_Y`) identiques au JSON pour les 170 lieux, SRID 4326.
5. Second chargement : « déjà chargé », code 0, contenu des tables identique.
6. Requêtes : `ST_DWithin` (40 lieux à moins de 500 m de la place Jemaa el-Fna), emprise et filtre
   par catégorie ; les plans d'exécution utilisent `idx_pois_geom` et `ix_pois_category_id`.

## Commandes

Elles s'exécutent dans le conteneur `api` :

```powershell
docker compose run --rm api python -m etl --help
docker compose run --rm api python -m etl config
docker compose run --rm api python -m etl config --config-dir chemin/vers/autre/config
docker compose run --rm api python -m etl extract                  # nouvelle collecte
docker compose run --rm api python -m etl extract --resume latest  # reprendre la dernière
docker compose run --rm api python -m etl transform                # nettoyer la dernière collecte
docker compose run --rm api python -m etl transform --run 20261206T121825Z
docker compose run --rm api python -m etl hours                    # horaires de la dernière sortie E3
docker compose run --rm api python -m etl hours --run 20261206T121825Z
docker compose run --rm api python -m etl enrich                   # enrichir la dernière collecte
docker compose run --rm api python -m etl enrich --run 20261206T121825Z
docker compose run --rm api python -m etl load                     # charger la dernière collecte
docker compose run --rm api python -m etl load --run 20261206T121825Z
```

`load` écrit dans la base de `DATABASE_URL` (`tourisme` dans le conteneur `api`). Avant un premier
chargement, ou sur une base qui contient des données utiles, voir « Sauvegarde et retour arrière ».

Une collecte en cours s'interrompt proprement avec `Ctrl+C`. La commande affiche alors la ligne à
utiliser pour la reprendre.

Le dossier de configuration peut aussi être fourni par la variable d'environnement `ETL_CONFIG_DIR`.

| Code de sortie | Signification |
|---|---|
| 0 | Succès (pour `load` : catalogue chargé, ou déjà chargé) |
| 1 | Configuration invalide ; collecte introuvable, incomplète ou corrompue ; `review_decisions.yaml` mal formé ; sortie E3 introuvable ou incohérente (`hours`) ; entrées E3/E4 introuvables ou incohérentes, `catalogue_decisions.yaml` mal formé, échec d'une étape, d'un contrôle ou de la publication (`enrich`) ; publication E5.7 introuvable, interrompue ou incohérente, base injoignable ou non migrée, échec du chargement (`load`) |
| 2 | Commande mal utilisée |
| 3 | `extract` uniquement : collecte incomplète, au moins un lot en échec, à relancer avec `--resume` |
| 130 | `extract` uniquement : collecte interrompue par l'utilisateur (`Ctrl+C`) |

## Tests

```powershell
docker compose run --rm api pytest tests/unit
```

Les tests unitaires du pipeline n'utilisent ni le réseau ni la base de données. Les réponses
d'Overpass sont simulées avec `respx`, à partir de fichiers dans `tests/fixtures/overpass/`.

Les 107 valeurs `opening_hours` réelles et leur classement attendu, relu en revue, sont versionnés
dans `tests/fixtures/hours/real_values.yaml`. Une mise à jour de la bibliothèque, ou une correction
qui changerait le sens d'une de ces valeurs, fait échouer les tests.

Les tests d'E5.7 travaillent dans des dossiers temporaires, sur des jeux contrôlés traités par les
vraies fonctions E5.1 à E5.6 :

| Fichier | Tests | Contenu |
|---|---|---|
| `test_enrich_publish.py` | 24 | publication, remplacement, échecs à chaque étape, restauration, reprise, sauvegarde conservée si la restauration échoue, aucun fichier ouvert pendant les renommages |
| `test_enrich_service.py` | 73 | construction des documents (40), orchestration de `run_enrich` (24), empreintes de configuration (9) |
| `test_etl_cli_enrich.py` | 19 | sous-commande `enrich` : aide, résumé, chemins, avertissements, erreurs et codes de sortie |

Validation d'E5.7, dans le conteneur `api` : `pytest -q` (1 183 tests réussis, 1 test `live`
désélectionné), `ruff check .` et `ruff format --check .` sans erreur.

Les tests d'E6 n'utilisent jamais les données réelles de `backend/data/`. Ceux qui ont besoin d'une
base utilisent uniquement `tourisme_test` (`TEST_DATABASE_URL`, qui doit différer de
`DATABASE_URL`) : elle est migrée au début de la session, puis ramenée à `base` à la fin.

| Fichier | Tests | Contenu |
|---|---|---|
| `unit/test_load_reader.py` | 77 | lecture de la publication, chaîne d'empreintes, contrôles avant connexion |
| `unit/test_load_mapping.py` | 72 | conversion en valeurs de colonnes, types, précisions, plages |
| `integration/test_migrations.py` | 9 | montée et descente des deux migrations, schéma égal aux modèles, contrainte différée, index, garde-fous sur `pois` |
| `integration/test_load_service.py` | 23 | transaction réelle sur PostGIS : idempotence, UPSERT, désactivation, réactivation, verrou, annulation |
| `integration/test_etl_cli_load.py` | 32 | sous-commande `load` : résumé, codes de sortie, masquage des identifiants, import différé |

Validation d'E6.5, dans le conteneur `api` : `pytest -q` (1 431 tests réussis, 1 test `live`
désélectionné), `ruff check .` et `ruff format --check .` sans erreur.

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
