# ADR 007 : chargement du catalogue dans PostgreSQL/PostGIS (E6)

**Statut :** accepté (semaine 3, étape E6.0) et **implémenté** (E6.1 à E6.5). La base `tourisme`
est migrée en `de869bf5c517` et contient le catalogue de la collecte `20261206T121825Z` depuis le
2026-12-21 (`catalogue_loads` n° 1, 170 lieux actifs) ; voir section 8, « Résultat d'E6.5 ».

Conventions de ce document : **Fait** = vérifié dans le code, la base ou les fichiers publiés
(collecte `20261206T121825Z`) ; **Décision** = choix arrêté par cet ADR, qui suit son cycle de
vie (proposé, puis accepté) : l'ADR étant accepté, ses décisions le sont aussi ;
**Ouvert** = point à trancher, avec une option recommandée ; **Reporté** = sujet explicitement
hors d'E6, confié à une étape ultérieure nommée. Tous les points ouverts de cet ADR sont
désormais tranchés ou reportés.

## 1. Contexte
E5.7 publie trois fichiers dans `data/processed/<run>/enriched/` (ADR 006, « Sorties »). Pour la
collecte `20261206T121825Z`, `catalogue.json` contient les 170 lieux sélectionnés, chacun avec son
enregistrement enrichi complet et son bloc `selection`. E6 doit charger ce catalogue dans
PostgreSQL/PostGIS pour que l'API (B1), puis la recommandation et les itinéraires, l'exploitent.

L'ADR 006 annonçait pour E6 une « migration n° 2 (origines, horaires supposés, provenance,
`source_ref`, pertinence, scores) et un chargement à partir de `catalogue.json` uniquement ». Cet
ADR précise ces annonces à partir du schéma et des données réels.

## 2. Objectifs et non-objectifs
**Objectifs**
- Persister les 170 lieux sélectionnés et les 9 catégories, sans perte d'information.
- Chargement reproductible, transactionnel, réexécutable sans doublon, traçable (quelle
  publication E5.7 est en base).
- Requêtes géographiques (proximité, emprise) et filtres par catégorie indexés.
- Conserver les identifiants SQL des lieux d'un chargement à l'autre (itinéraires).

**Non-objectifs**
- Aucun recalcul : scores, valeurs, horaires, décisions et sélection viennent d'E5.
- Aucun endpoint métier (B1, D10).
- Aucun calcul d'embedding (`pois.embedding` reste `NULL`).
- Aucune modification d'E1 à E5.7, de leurs sorties ou de leur contrat.

## 3. État existant (faits vérifiés)
**Pile** : FastAPI, SQLAlchemy 2.0.58 **synchrone**, psycopg 3, GeoAlchemy2 0.21.0, Alembic 1.20.1
(ADR 004). `app/core/database.py` : `build_engine(url)` (`pool_pre_ping`), `SessionLocal`
(`autoflush=False`, `expire_on_commit=False`), `get_db()` sans commit automatique. Énumérations en
`VARCHAR(20)` + `CHECK` (`str_enum`, `app/models/base.py`), contraintes nommées par
`NAMING_CONVENTION`.

**Base** (lecture seule, `tourisme`) : PostgreSQL 16.4, PostGIS 3.4.3, pg_trgm 1.6 ; une seule
migration, `77e63fbd415c` (schéma initial), appliquée ; `categories`, `pois`, `itineraries`,
`itinerary_stops` vides. `tourisme_test` : extensions présentes, tables absentes hors session de
tests (`tests/conftest.py` migre au début et fait `downgrade base` à la fin).

**`categories`** : `id` SERIAL PK, `code VARCHAR(50)` unique, `name_fr`/`name_en VARCHAR(100)`,
`icon VARCHAR(50)` NULL, `default_duration_min INTEGER` (> 0), `default_cost_mad NUMERIC(8,2)`
(≥ 0), `default_opening_hours JSONB` NULL, `created_at`/`updated_at`. Le commentaire du modèle
annonce le format `{"mo": [["09:00", "18:00"]], …}`, différent du format E4.

**`pois`** : `id` SERIAL PK ; `source` (`osm`|`manual`) ; `osm_type` (`node`|`way`|`relation`) et
`osm_id BIGINT`, uniques ensemble (`uq_pois_osm`), obligatoires si `source = 'osm'`
(`ck_pois_osm_ref_required`) ; `name VARCHAR(255)`, `name_fr`, `name_ar` ; `category_id` FK
`categories` `ON DELETE RESTRICT` ; `description_text TEXT` ; `tags JSONB` ;
`geom geography(Point, 4326)` (index GiST `idx_pois_geom`) ; `address VARCHAR(500)` ;
`opening_hours_raw TEXT`, `opening_hours JSONB`, `hours_status` (`verified`, `osm_parsed`,
`osm_unparsed`, `unknown`) ; `estimated_cost_mad NUMERIC(8,2)`, `visit_duration_min INTEGER` ;
`popularity_score REAL` et `data_quality REAL` (CHECK 0 à 1) ; `embedding REAL[]` (384) ;
`curation_status` (`auto`|`reviewed`) ; `is_active BOOLEAN` (défaut `true`) ; index trigram sur
`name`, index sur `category_id`.

**`itinerary_stops.poi_id`** : FK `pois.id` `ON DELETE RESTRICT` : un lieu utilisé par un
itinéraire ne peut pas être supprimé.

**Contrat `catalogue.json`** (170 lieux) :
- en-tête : `format_version` 1, `run_id`, `inputs {enriched_sha256, curation_sha256,
  decisions_sha256}`, `count`, `places` ;
- `place_id` : `osm:<type>/<id>` (139 node, 26 way, 5 relation), unique ; identifiant OSM maximal
  14 419 694 301 (> 2³¹) ;
- `name` : `display` (60 caractères au plus) toujours présent ; variantes optionnelles
  (`name:fr` 31, `name:ar` 19, `name(ar)` 15, `name:en` 58…) ;
- `coordinates` : `lat`/`lon` flottants (jusqu'à 7 décimales), `coord_source`, `source`,
  `precision` (139 `exact`, 31 `approx_center`) ;
- `attributes` : 11 attributs toujours présents (`value` `null` si `missing`) ; `street` est la
  valeur **normalisée par E3** (1 lieu diffère du tag brut : apostrophe typographique) ;
- `tags` : tags OSM bruts ; `addr:street` 86, `addr:housenumber` 53, `addr:postcode` 49,
  `addr:city` 29, `addr:housename` 2, `addr:suburb` 2 ; valeurs non normalisées
  (`"40 000"`, `"marrakech"`, `"Marrakech ⵎⵕⵕⴰⴽⵯⵛ مراكش"`) ;
- `values.cost_mad` / `visit_duration_min` : `{value, status, origin, basis, source,
  observed_at}` ; `present` pour les 170 (coût 0 à 200 : 166 `estimated`, 4 `osm` ; durée 30 à
  90, `estimated`), mais le contrat admet `missing` (`value` et `origin` `null`) ;
- `values.opening_hours.record` : enregistrement E4 (`raw`, `weekly`, `hours_status`…) ;
  86 `osm_parsed`, 84 `unknown` ; `values.assumed_opening_hours` : 84 `present`
  (`{raw, weekly, is_24_7}`, origine `assumed`), 86 `missing` ;
- `scores` : `quality`, `rank_score` et `osm_notoriety_proxy.score` dans [0, 1], au plus
  6 décimales (`ROUND_HALF_UP`, E5.4) ;
- `tourism_relevance.value` (62 primary, 40 secondary, 68 service), `eligibility`, `ambiguity`,
  `decisions`, `excluded_by_decision`, `warnings {clean, values, hours}` ;
- `selection {rank 1 à 170, rank_in_category, phase: minimum|target|fill}`.

**Empreintes publiées** (`categories_sha256`, voir D9) : `places_enriched.json.inputs` contient
`clean_sha256`, `duplicates_sha256`, `hours_sha256`, **`categories_sha256`**, `curation_sha256`,
`decisions_sha256` (code : `places_enriched_document`, `etl/enrich/service.py`) ;
`catalogue.json.inputs` ne contient **pas** `categories_sha256` ; `selection_report.json.inputs`
contient `enriched_sha256`, `catalogue_sha256`, `curation_sha256`, `decisions_sha256`. Sur la
collecte réelle, `categories_sha256` (`8312960e…`) est égal à l'empreinte actuelle de
`etl/config/categories.yaml`.

## 4. Décisions
### D1. Étendre `pois` plutôt que créer une table
**Décision** : la migration n° 2 étend `pois`. `itinerary_stops.poi_id` reste la seule référence
aux lieux ; aucune table parallèle ni duplication. Conséquences : les contraintes existantes sont
conservées (`uq_pois_osm`, RESTRICT) ; les lieux `manual` restent possibles (voir D2) ; la
migration ajoute des colonnes et des contraintes, sans supprimer de table.

### D2. Identifiant métier `place_id`
**Décision** : la clé primaire reste `id` (entier, référencée par `itinerary_stops`). Ajout de
`place_id VARCHAR(40) NOT NULL`, unique : identifiant stable produit par E3 et repris tel quel.
Le rang (`selection.rank`) n'est jamais un identifiant : il change à chaque sélection.

Cohérence avec `osm_type`/`osm_id` : pour `source = 'osm'`, ils sont déduits du `place_id` et une
contrainte `CHECK (source <> 'osm' OR place_id = 'osm:' || osm_type || '/' || osm_id)` les garde
alignés ; `uq_pois_osm` est conservée. 40 caractères couvrent `osm:relation/` suivi de 19
chiffres (BIGINT).

**Décision** : le préfixe `manual:` est **réservé** aux identifiants des lieux de source
`manual` : aucun lieu d'une autre source ne peut avoir un `place_id` commençant par `manual:`.
La réservation ne vaut que dans ce sens : elle ne rend **pas** le préfixe `manual:` obligatoire
pour tous les lieux manuels.

Dans le périmètre actuel, où `source` est limitée à `osm` et `manual` (énumération `poi_source`,
CHECK existant), cette règle est garantie sans contrainte supplémentaire : un lieu qui n'est pas
`manual` est nécessairement `osm`, et le CHECK de cohérence ci-dessus impose à tout lieu `osm` le
format `osm:{osm_type}/{osm_id}`, qui ne peut pas commencer par `manual:`. Si une nouvelle valeur
de `source` est ajoutée, la règle devra être garantie explicitement pour elle.

E5 ne produit que des `osm:` et aucun lieu `manual` n'existe. **Reporté** : la règle de
génération des identifiants des lieux manuels (préfixe éventuel, suffixe, unicité, stabilité)
sera définie avec la future fonctionnalité de saisie manuelle ; E6 n'en crée aucun.

### D3. Enregistrement enrichi complet en `JSONB`
**Décision** : colonne `enriched JSONB NOT NULL` contenant l'enregistrement **complet** du lieu
tel qu'il figure dans `catalogue.json`, **bloc `selection {rank, rank_in_category, phase}`
compris**, à l'identique : noms et variantes, attributs et leur provenance, `sources`, scores et
composantes, signaux, ambiguïté, décisions, avertissements, horaires E4 complets. Il garde la
fidélité à la source E5.7. Environ 7 à 9,5 Ko par lieu (1,3 Mo pour 170).

Le JSONB **ne remplace pas** les colonnes typées : filtres, tris, contraintes et index portent
sur les colonnes, dont `rank`, `rank_in_category` et `phase`, maintenues pour les requêtes et les
tris ; l'API lit les colonnes et ne va chercher dans `enriched` que le détail (provenance,
composantes). Les colonnes sont dérivées du même enregistrement au même chargement : pour un lieu
actif, `rank`, `rank_in_category` et `phase` sont égales à `enriched.selection`.

Lieu désactivé (D4) : les colonnes de sélection passent à `NULL` (il n'est plus sélectionné),
mais `enriched` reste l'enregistrement du dernier catalogue où il figurait, `selection` compris :
c'est une trace historique, que l'API ne doit pas présenter comme la sélection en cours. Aucune
divergence n'est possible tant que seul le chargeur écrit (voir risques).

### D4. Chargement : UPSERT par `place_id` et désactivation
**Décision**, dans **une seule transaction** :
1. `pg_advisory_xact_lock(<clé constante du chargeur>)` (`LOAD_LOCK_KEY`, amendement E6.3, A ;
   transaction en READ COMMITTED, B), **première instruction de la
   transaction**, avant le contrôle d'idempotence (lecture de `catalogue_loads`) et avant toute
   écriture : un second chargement attend la fin du premier, puis voit son résultat ; le verrou
   est libéré au commit ou au rollback ;
2. contrôle d'idempotence (ci-dessous) ; si le catalogue est déjà chargé, fin sans écriture ;
   - immédiatement après, refus du chargement si un `place_id` du catalogue correspond à un lieu
     existant de source `manual` (amendement E6.3, G) ; ce contrôle intervient **avant toute
     écriture** : catégories (étape 3), `catalogue_loads` (étape 4) et lieux (étape 5) ;
3. upsert des 9 catégories par `code` (jamais de suppression : RESTRICT) ;
4. insertion d'une ligne `catalogue_loads` (empreintes, `run_id`, `places_count`, compteurs à 0)
   et récupération de son `id` (`INSERT … RETURNING id`) ;
5. `INSERT … ON CONFLICT (place_id) DO UPDATE` pour chaque lieu du catalogue, avec
   `catalogue_load_id` = l'`id` obtenu à l'étape 4 : `id` du lieu inchangé, toutes les colonnes et
   `enriched` remplacées, `is_active = true` (réactivation d'un lieu qui réapparaît : même ligne,
   même `id`) ;
6. lieux actifs **de source `osm`** absents du catalogue (amendement E6.3, E :
   `source = 'osm' AND is_active AND place_id <> ALL(:ids)`) : `is_active = false`, `rank`,
   `rank_in_category` et `phase` à `NULL` (ils ne font plus partie de la sélection) ; ils
   **conservent leur ancien `catalogue_load_id`** (dernier chargement où ils figuraient) et leurs
   autres colonnes ; aucune suppression, les itinéraires restent valides. Les lieux de source
   `manual` ne sont **jamais** désactivés par un chargement du catalogue OSM ;
7. mise à jour des compteurs de la ligne `catalogue_loads` (`inserted`, `updated`,
   `reactivated`, `deactivated`, définis ci-dessous) ;
8. commit.

La ligne `catalogue_loads` est créée **dans la même transaction** : toute erreur (contrôle,
contrainte, interruption) annule la transaction, insertion de cette ligne comprise ; la base reste
dans l'état du chargement précédent et `catalogue_loads` ne contient que des chargements réussis.

**Unicité des rangs pendant le chargement** (amendement E6.1) : l'unicité de `rank` est une
contrainte `UNIQUE (rank) DEFERRABLE INITIALLY DEFERRED` (`uq_pois_rank`, section 5), **vérifiée
au COMMIT** (étape 8) et non à chaque ligne. Raison : PostgreSQL vérifie une unicité non différée
immédiatement, ligne par ligne ; or l'étape 5 réécrit les rangs **avant** que l'étape 6 ne
libère ceux des lieux désactivés, et deux lieux actifs peuvent échanger leurs rangs d'un
catalogue à l'autre. Avec une unicité immédiate, ces états intermédiaires feraient échouer un
chargement valide ; l'ordre des huit étapes est donc conservé tel quel. Un doublon de rang qui
subsisterait au COMMIT fait échouer celui-ci : la transaction entière est annulée, ligne
`catalogue_loads` comprise.

L'UPSERT `INSERT … ON CONFLICT (place_id) DO UPDATE` reste compatible : son arbitre est
l'unicité de `place_id` (`uq_pois_place_id`), qui reste une contrainte **non différée** (une
contrainte différée ne peut pas servir d'arbitre à `ON CONFLICT`) ; `uq_pois_rank` n'est jamais
utilisée comme arbitre.

**Catalogue déjà chargé** : si `catalogue_sha256` est celui du **dernier** chargement réussi
(ligne de `catalogue_loads` d'`id` le plus grand, amendement E6.3, C), le
chargeur ne modifie rien, n'ajoute **aucune** ligne à `catalogue_loads` et le signale (« déjà
chargé »). Le verrou étant pris avant ce contrôle, deux chargements simultanés du même catalogue
donnent un chargement et un « déjà chargé », jamais deux lignes. Si c'est celui d'un chargement plus
ancien (retour à un catalogue antérieur), il est rechargé normalement et une nouvelle ligne
`catalogue_loads` est créée.

**Décision** : aucune option `--force` en E6. Le chargeur étant le seul écrivain de `pois` et
`categories`, recharger le catalogue déjà chargé ne changerait rien ; un rechargement forcé ne
sera envisagé que si une écriture hors chargeur apparaît.

**Compteurs de `catalogue_loads`** : chaque lieu est classé **une seule fois**, d'après l'état de
`pois` lu sous le verrou, avant l'étape 5 (sélection des `place_id` du catalogue avec leur
`is_active`) :
- `inserted` : `place_id` absent de `pois` avant le chargement (nouvelle ligne) ;
- `updated` : `place_id` présent **et actif** avant le chargement (ligne réécrite, même si ses
  valeurs n'ont pas changé) ;
- `reactivated` : `place_id` présent **et inactif** avant le chargement (ligne réécrite et
  réactivée) ; il n'est **pas** compté aussi dans `updated` ;
- `deactivated` : lieu **de source `osm`**, actif avant le chargement et absent du catalogue
  (étape 6, amendement E6.3, E) ; un lieu `manual` n'est jamais compté.

Invariant contrôlé avant le commit : `inserted + updated + reactivated = places_count` (nombre
de lieux du catalogue) ; sinon la transaction est annulée.

### D5. `osm_notoriety_proxy` n'est pas une popularité
**Décision** : nouvelle colonne `osm_notoriety_proxy NUMERIC(7,6)`, CHECK 0 à 1. C'est un indice
de **documentation** dans OSM et Wikidata (ADR 006, D2), pas une fréquentation ni un avis.
`popularity_score` n'est ni alimentée ni détournée : elle reste à sa valeur par défaut (0) et
sera réservée à une vraie popularité, si une source en apparaît.

**Décision** : `popularity_score` est **conservée** sans être alimentée en E6 (aucune
migration ne la supprime ni ne la modifie). **Reporté** : son usage ou sa suppression, lorsqu'une
source de popularité réelle existera ou lorsque B1 aura défini ses réponses (aucun code ne la lit
aujourd'hui).

### D6. Scores en `NUMERIC(7,6)`
**Décision** : `data_quality` (actuellement `REAL`) passe en `NUMERIC(7,6)` ; `rank_score` et
`osm_notoriety_proxy` sont créés en `NUMERIC(7,6)`. E5.4 arrondit à 6 décimales ; un `REAL` (environ
7 chiffres significatifs, binaire) ne restitue pas exactement ces valeurs. CHECK
`BETWEEN 0 AND 1` sur les trois (déjà présent pour `data_quality`). Observé : `quality` 0,375 à
0,925, `rank_score` 0,28125 à 0,8375, notoriété 0 à 0,85.

### D7. Adresse : jamais fabriquée
**Décision** : la colonne `address VARCHAR(500)` est remplacée par `address JSONB NULL` qui ne
contient **que** les éléments présents :
`{street, housenumber, postcode, city}`.
- `street` : valeur de l'attribut E3 `street` (normalisée, avec sa provenance dans `enriched`) ;
- `housenumber`, `postcode`, `city` : tags bruts `addr:*`, **non normalisés** (E3 ne les traite
  pas ; aucune normalisation en E6) ;
- élément absent : clé absente ; aucun élément : `NULL` ; aucune adresse « complète » n'est
  composée en base. L'API composera un libellé en indiquant qu'il est partiel.

Raisons du JSONB plutôt que quatre colonnes : aucun filtre prévu sur ces champs, structure
partielle par nature, extension possible (`housename`, `suburb`) sans migration.

**Décision** : `addr:housename` et `addr:suburb` (2 lieux chacun) ne sont **pas** intégrés à
`address` en E6 ; ils restent disponibles, bruts, dans `tags` et dans `enriched`.

### D8. Horaires au format hebdomadaire E4
**Décision** :
- `pois.opening_hours` : `record.weekly` d'E4 (`{mo: [{start, end, state}], …}`) pour un lieu
  `osm_parsed`, `NULL` sinon ; `opening_hours_raw` : `record.raw` ; `hours_status` :
  `record.hours_status` (le `CHECK` existant couvre les valeurs E4) ;
- nouvelle colonne `assumed_opening_hours JSONB NULL` : `{raw, weekly, is_24_7}` d'E5.3, `NULL`
  si `missing` ; elle n'est jamais copiée dans `opening_hours` (un horaire inconnu reste inconnu) ;
- `categories.default_opening_hours` : même structure `{raw, weekly, is_24_7}` ; le commentaire
  du modèle est corrigé. Aucun second format.

**Sémantique** (fait) : le modèle `Category` décrit `default_opening_hours` comme les « valeurs
par défaut appliquées aux lieux dont la donnée est absente » ; c'est exactement le rôle du repli
d'E5.3 (horaires **supposés**, origine `assumed`, appliqués aux seuls lieux `unknown`, jamais
présentés comme confirmés). La colonne contient la valeur `{raw, weekly, is_24_7}` ; l'origine
`assumed` et la source `etl/config/categories.yaml` sont implicites pour toute la colonne, et
l'API devra les afficher comme une hypothèse.

**`fallback_hours()`** (fait, `etl/enrich/hours.py` et `tests/unit/test_enrich_hours.py`) :
- entrées obligatoires : `categories: CategoriesConfig` et `reference: date` ; aucun lieu ;
- pour chaque catégorie, `analyze(raw, reference=reference)` (module `app/domain/opening_hours`,
  celui d'E4) sur `fallback_opening_hours.value` ; refus (`EnrichHoursError`, toutes les
  catégories signalées ensemble) si la valeur n'est pas `parsed` sans correction, si la grille
  n'est pas stable sur les semaines de référence (`weekly_variable`), si elle est toujours fermée
  ou sans heure de fermeture ; résultat : `AssumedHours` (`raw`, `weekly` au format E4,
  `is_24_7`, `basis`, `source`) ;
- dépendance à la date : `analyze` évalue la règle sur 4 semaines à partir du premier lundi
  suivant `reference` ; E5.3 passe `reference_date()` (le plus récent `osm_data_as_of` des lieux
  E3). Une valeur sans sélecteur de date donne la même grille quelle que soit la date ; une
  valeur saisonnière est refusée (test `Jun-Aug Mo-Su 09:00-18:00`) ;
- tests existants : les 9 replis réels sont interprétés, format E4 identique à `analyze`, cas
  24/7 (`square_viewpoint`), replis invalides refusés et signalés ensemble.

**Vérifications sur les données réelles** (lecture seule) : `places_enriched.json` contient des
horaires supposés pour **les 9 catégories** (de 1 lieu pour `religious_site` à 332 pour
`restaurant`), une seule valeur distincte par catégorie ; `fallback_hours()` sur le
`categories.yaml` actuel donne ces 9 valeurs à l'identique, pour les dates de référence
2026-12-06, 2027-03-29 et 2027-07-01. Le catalogue seul ne suffit pas : il n'en contient que pour
8 catégories (aucune pour `restaurant`).

**Décision (validée) : approche hybride**, sans modifier E5.3 ni son code. Pour chaque catégorie
de `categories.yaml`, dans cet ordre de priorité :
1. **Option A, par défaut : valeurs publiées par E5.3.** Le chargeur regroupe par catégorie les
   `values.assumed_opening_hours.value` (`status = present`) des lieux de `places_enriched.json`
   (déjà lu pour D9, chaîne d'empreintes vérifiée). Conditions, sinon **refus du chargement** :
   une seule valeur `{raw, weekly, is_24_7}` distincte pour la catégorie, et `raw` égal à
   `fallback_opening_hours.value` de `categories.yaml`. Aucun calcul : ce sont les horaires
   appliqués par E5.3.
2. **Option B, uniquement en secours** : seulement pour une catégorie **sans aucune** valeur
   publiée (aucun lieu `unknown` de cette catégorie dans la collecte), appel de
   `fallback_hours()` d'E5.3 sous trois conditions :
   - empreinte de `categories.yaml` vérifiée (`categories_sha256`, D9) ;
   - date de référence **strictement identique** à celle d'E5.3 : `reference_date()`
     (`etl/hours/service.py`) appliquée aux lieux de `places_enriched.json`. Vérifié sur la
     collecte réelle : ces 823 lieux sont ceux de `clean/places.json` (mêmes `place_id`) et les
     deux donnent 2026-12-06 ;
   - résultat conforme au format E4 : `weekly` avec les 7 jours et des plages
     `{start, end, state}`, `raw` égal à la valeur de `categories.yaml`.

   Seule la valeur de la catégorie concernée est retenue ; les catégories traitées par A gardent
   leur valeur publiée.
3. **Échec du secours** : si `reference_date()` échoue (aucun `osm_data_as_of`), si
   `fallback_hours()` lève `EnrichHoursError` (elle valide les replis de **toutes** les
   catégories et les signale ensemble) ou si le résultat n'est pas conforme au format E4, le
   chargement est **refusé** avec un message qui nomme la catégorie et la cause. Aucune valeur
   n'est inventée et `default_opening_hours` n'est jamais mis à `NULL` en silence. Ces contrôles
   ont lieu avant l'ouverture de la transaction : rien n'est écrit.

Dans tous les cas, ces horaires restent des **hypothèses** (`assumed`) : ils ne sont jamais copiés
dans `pois.opening_hours`, ni présentés comme des horaires confirmés ; l'API les signalera comme
supposés. Sur la collecte réelle, l'option A couvre les 9 catégories ; l'option B n'est pas
utilisée.

### D9. Catégories depuis `categories.yaml`, empreinte vérifiée
**Décision** : la table `categories` est remplie depuis `etl/config/categories.yaml` (`code`,
`name_fr`, `name_en`, `icon`, `estimated_defaults.visit_duration_min` et `cost_mad`, horaires
D8). Les longueurs maximales de la configuration (`name_*` 100, `icon` 50, `code` 50) sont celles
des colonnes. Une catégorie du catalogue absente du fichier est une erreur ; une catégorie en base
absente du fichier n'est pas supprimée.

**`categories_sha256`** (vérifié) : l'empreinte **existe** dans `places_enriched.json.inputs`, pas
dans `catalogue.json`. Le chargeur :
1. lit `catalogue.json` (source des lieux) ;
2. vérifie la chaîne : SHA-256 de `catalogue.json` = `selection_report.inputs.catalogue_sha256`,
   SHA-256 de `places_enriched.json` = `catalogue.inputs.enriched_sha256` ;
3. lit l'en-tête de `places_enriched.json` pour obtenir `categories_sha256` et le compare à
   l'empreinte du `categories.yaml` lu ; différent → refus (le fichier a changé depuis E5).

`places_enriched.json` n'est lu que pour ces contrôles, jamais comme source de lieux : la règle de
l'ADR 006 (« `catalogue.json`, seule entrée d'E6 ») reste vraie pour les données. Coût : lecture
d'environ 10 Mo à chaque chargement.

**Décision distincte, non retenue pour E6** : ajouter `categories_sha256` à `catalogue.json`. Cela
modifierait le contrat E5.7 (en-tête, empreintes de toute la chaîne, tests, ADR 006) pour éviter
une lecture : non justifié aujourd'hui.

### D10. Endpoints API reportés à B1
**Décision** : E6 ne crée aucun endpoint. Aucune dépendance technique ne l'impose : `get_db` et
la session synchrone suffisent à B1. B1 traitera `GET /api/v1/categories`, `GET /api/v1/pois`
(catégorie, proximité, emprise, pagination) et `GET /api/v1/pois/{id}`, avec les origines (D6 de
l'ADR 006) et l'attribution ODbL. L'application mobile (6 catégories sur 9) sera alignée à ce
moment.

### Décisions complémentaires d'E6.2 (amendement E6.2)
Ces quatre décisions précisent la mise en œuvre du lecteur et de la conversion (E6.2 :
`reader.py`, `mapping.py`) sur des points que les décisions D1 à D10 et la section 6 ne
fixaient pas. Elles n'en modifient aucune.

**D-A. Résolution de `latest`**. **Décision** : `latest` sélectionne la collecte la plus récente
qui dispose d'une publication `enriched/` **complète** (les trois fichiers présents), comme le
prévoit la section 6 (étape 1). Une collecte plus récente dont la publication est incomplète
(par exemple interrompue pendant le remplacement, `enriched/` absent et `.enriched.previous/`
présent) est **ignorée**. Le refus de l'étape 2 (`.enriched.staging/` ou `.enriched.previous/`
présent) porte **uniquement** sur la collecte retenue, explicite ou résolue par `latest` ; il
n'est pas étendu aux autres collectes. La collecte retenue est toujours une publication
complète, dont la chaîne d'empreintes est vérifiée (D9).

**D-B. Lecture et conversion des nombres**. **Décision** :
- le JSON est lu sans conversion des nombres ; `enriched` conserve les nombres tels qu'ils
  figurent dans le JSON source (D3, enregistrement à l'identique) ;
- les colonnes `NUMERIC` sont alimentées par `Decimal(repr(x))` : E5 écrit des scores arrondis
  à 6 décimales (`float` d'un `Decimal`, ou entier si la valeur est entière) et `repr` restitue
  leur écriture décimale exacte ;
- `NaN`, `Infinity` et `-Infinity` sont refusés, où qu'ils apparaissent ;
- aucune valeur n'est arrondie ni tronquée : un nombre qui ne respecte pas la précision attendue
  est un refus ; précision maximale : 6 décimales pour `scores.quality`, `scores.rank_score` et
  `scores.osm_notoriety_proxy.score` (D6, `NUMERIC(7,6)`), 2 décimales pour
  `values.cost_mad.value` (`NUMERIC(8,2)`) ;
- `values.visit_duration_min.value`, `selection.rank` et `selection.rank_in_category` doivent
  être des entiers JSON stricts (un booléen ou un nombre à virgule, même `60.0`, est refusé) ;
- plages et types : ceux de cet ADR et des modèles, contrôlés avant toute écriture : scores
  dans [0, 1] (D6), coût ≥ 0 et représentable en `NUMERIC(8,2)`, durée > 0, rangs > 0 (section
  5) ; une valeur `missing` reste `NULL`, avec son origine `NULL`.

**D-C. Configuration `categories.yaml`**. **Décision**, pour la vérification de D9 :
1. `categories.yaml` est lu **une seule fois**, en octets ;
2. son SHA-256 est calculé sur ces octets et comparé à `categories_sha256` (D9) ;
3. `CategoriesConfig` est revalidée à partir de **ces mêmes octets** ;
4. le résultat est comparé à la configuration reçue par le chargeur (chargée au démarrage de la
   commande) ; s'ils diffèrent, le fichier a changé depuis son chargement et le chargement est
   **refusé**.

Ainsi l'empreinte vérifiée, les catégories écrites en base (D9) et les replis utilisés par D8
proviennent exactement du même contenu. Même principe qu'E5.7 (`snapshot_config`,
`verify_config`, `etl/enrich/service.py`).

**D-D. Coordonnées**. **Décision** : `mapping.py` fournit `lon` et `lat` comme nombres, repris de
`coordinates` ; E6.3 construit la géométrie avec `ST_SetSRID(ST_MakePoint(lon, lat), 4326)`
(section 5). E6.2 n'a aucune dépendance à PostGIS (ni fonction spatiale, ni connexion) et reste
testable sans base (section 9).

### Décisions complémentaires d'E6.3 (amendement E6.3)
Ces décisions précisent la mise en œuvre du service transactionnel (E6.3 : `service.py`). A à D
et F complètent D4 et la section 5 sans les modifier ; **E restreint explicitement D4** (étape 6
et compteur `deactivated`, amendés à leur place) ; **G ajoute un refus à D4** (après l'étape 2,
inséré à sa place).

**A. Verrou consultatif**. **Décision** : la clé de `pg_advisory_xact_lock` (D4, étape 1) est la
constante entière littérale 64 bits `LOAD_LOCK_KEY = 0x5046_4145_3600_0007`, nommée et commentée
dans `service.py`. Elle est **réservée au chargeur du catalogue** : aucun autre verrou de
l'application ne doit l'utiliser (vérifié : aucun autre verrou consultatif n'existe dans le
dépôt). Elle n'est jamais calculée à l'exécution (pas de `hashtext()`, fonction interne de
PostgreSQL).

**B. Isolation**. **Décision** : la transaction du chargeur est configurée **explicitement** en
`READ COMMITTED`. C'est la condition de D4 (« un second chargement attend la fin du premier, puis
voit son résultat ») : en READ COMMITTED, chaque instruction prend un nouvel instantané, si bien
que le contrôle d'idempotence, exécuté après l'obtention du verrou, voit la ligne
`catalogue_loads` validée par le premier chargement. En `REPEATABLE READ`, l'instantané serait
celui de la prise du verrou et le second chargement ne la verrait pas.

**C. Dernier chargement réussi**. **Décision** : il est déterminé par
`ORDER BY id DESC LIMIT 1` sur `catalogue_loads`. Les chargements étant sérialisés par le verrou,
l'ordre des `id` est celui des COMMIT. `loaded_at` (`now()`, heure de **début** de transaction)
n'est pas le critère.

**D. UPSERT**. **Décision** : les UPSERT de `pois` (D4, étape 5) et de `categories` (étape 3)
fixent explicitement `updated_at = now()` (`onupdate` de SQLAlchemy ne s'applique pas à
`ON CONFLICT … DO UPDATE`) ; la désactivation (étape 6) le fixe aussi. Sont **préservés** :
`id`, `created_at`, et pour `pois` `popularity_score`, `embedding` et `curation_status` (non
alimentés en E6, D5). Toutes les autres colonnes produites par la conversion (E6.2) sont
remplacées, conformément à D4.

**E. Portée de la désactivation** (amende D4, étape 6 et compteur `deactivated`).
**Décision** : seuls les lieux actifs **de source `osm`** absents du catalogue sont désactivés,
avec la condition `source = 'osm' AND is_active AND place_id <> ALL(:ids)` ; `deactivated` ne
compte que ces lieux. Les lieux de source `manual` ne sont **jamais** désactivés par un
chargement du catalogue OSM. **Limitation future** : un lieu `manual` actif porte un rang
(`ck_pois_selection_state`), que le chargement ne libère pas ; il peut entrer en conflit avec un
rang du catalogue sur `uq_pois_rank` (échec au COMMIT, transaction annulée). Ces contraintes
seront réexaminées avec la future saisie manuelle (D2, section 5) ; elles ne sont **pas**
modifiées en E6.3. Aucun lieu `manual` n'existe aujourd'hui.

**F. Réinitialisation volontaire d'un chargement**. **Décision** : opération manuelle, hors
chargeur, décrite en section 5 : dans une seule transaction, acquisition du verrou
`LOAD_LOCK_KEY` (A) avant toute suppression, puis suppression des lignes de `pois`, puis de
`catalogue_loads`, puis COMMIT ; elle supprime l'historique des chargements ; elle est refusée
(`ON DELETE RESTRICT`) tant que des itinéraires référencent des lieux, auquel cas toute la
transaction est annulée, et ne supprime jamais d'itinéraire ; aucun paramètre `--force` (D4).

**G. Lieu manuel portant un `place_id` du catalogue** (amende D4, après l'étape 2). La réservation
du préfixe `manual:` ne vaut que dans un sens (D2) : rien n'interdit à un lieu `manual` d'avoir un
`place_id` de la forme `osm:…`. Sans contrôle, l'UPSERT de l'étape 5 écraserait ce lieu, le
passerait en source `osm` et le compterait dans `updated`, alors qu'E soustrait les lieux
`manual` au chargement du catalogue OSM. **Décision** : sous le verrou,
**immédiatement après le contrôle d'idempotence** (D4, étape 2) et **avant toute écriture**
(catégories, `catalogue_loads`, lieux : étapes 3 à 5), le chargeur recherche les lieux de source
`manual` dont le `place_id` figure dans le catalogue ; s'il en existe, le
chargement est **refusé** par une erreur explicite (`LoadError`) qui cite ces `place_id`, et la
transaction est entièrement annulée (aucune catégorie, aucune ligne `catalogue_loads`, aucun lieu
écrit). Aucun lieu `manual` n'existe aujourd'hui ; la règle d'identification des lieux manuels
reste reportée (D2).

### Décisions complémentaires d'E6.4 (amendement E6.4)
Ces décisions précisent la commande `python -m etl load` (E6.4 : `command.py`, `etl/cli.py`).
Elles ne modifient ni D1 à D10, ni les décisions d'E6.2 et d'E6.3, ni le service, le lecteur, la
conversion, les modèles ou les migrations ; **E4-5 ajuste la section 7** (interface de
`command.py`, amendée à sa place).

**E4-1. Catalogue déjà chargé**. **Décision** : code de sortie **0**. Ce n'est pas une erreur
(D4) : le résumé indique « déjà chargé », le numéro du dernier chargement et l'absence
d'écriture. Codes de la commande : 0 chargé ou déjà chargé ; 1 configuration invalide,
publication introuvable ou invalide, conversion impossible, échec du chargement (transaction
annulée) ou erreur de base de données (E4-6) ; 2 commande mal utilisée (argparse).

**E4-2. Base cible dans le résumé**. **Décision** : le résumé affiche la base visée sous la forme
`Base : tourisme_test (db:5432)` : nom de la base, hôte et port tirés de la même URL que celle
du chargement (`Settings.database_url`) ; port omis s'il ne figure pas dans l'URL. L'utilisateur,
le mot de passe et l'URL complète ne sont **jamais** affichés, ni sur stdout ni sur stderr.

**E4-3. Choix de la base**. **Décision** : aucune option `--database-url` ; la base est celle de
`DATABASE_URL` (`Settings.database_url`), comme prévu en section 7. Les tests redirigent cette
valeur vers `tourisme_test` et échouent si elle désigne encore la base de `DATABASE_URL`.

**E4-4. Tests de la commande**. **Décision** : un seul fichier,
`tests/integration/test_etl_cli_load.py` (section 8 : « ou intégration »), car les cas de succès
exigent une base. Base `tourisme_test` exclusivement ; aucun test ne lance la commande dans un
sous-processus, qui hériterait de `DATABASE_URL`.

**E4-5. Import différé**. **Décision** : `etl/cli.py` n'importe **pas** `etl.load.command` au
démarrage. La sous-commande `load` est déclarée dans `etl/cli.py` (aide, `--run RUN_ID|latest`,
`--config-dir` commun) et son handler importe `etl.load.command` au moment de l'appel. Ainsi
`python -m etl config`, `extract`, `transform`, `hours` et `enrich` n'importent ni SQLAlchemy, ni
`app.core.database` (dont l'import crée un moteur à partir de `DATABASE_URL`), et restent
indépendantes de la configuration de la base. Conséquence sur la section 7 : `command.py` expose
`run_load_command` et `format_load_report`, sans `add_load_arguments` (l'argument est déclaré
dans `etl/cli.py`, faute de quoi `command.py` serait importé au démarrage).

**E4-6. Erreurs de base de données hors `LoadError`**. **Décision** : `LoadInputError`,
`LoadMappingError` et `LoadError` sont affichées sur stderr (`Erreur : …`), code 1. Une
`SQLAlchemyError` qui sort de `run_load` sans avoir été convertie en `LoadError` (par exemple une
URL de base mal formée ou un pilote introuvable, à la création du moteur) est aussi interceptée par
la commande : message concis sur stderr (`Erreur : base de données : …`, première ligne de
l'erreur, sans l'URL), **sans trace**, code 1. Toute autre exception n'est **pas** interceptée :
un bogue inattendu reste visible avec sa trace. Le service n'est pas modifié.

*Précision de mise en œuvre (E6.4, constatée en E6.5 ; la décision est inchangée).* Avant
d'appeler le service, la commande analyse `DATABASE_URL` : une URL mal formée donne le message
fixe `Erreur : base de données : DATABASE_URL mal formée`, sans reprendre la valeur. Les messages
de `LoadError` et de `SQLAlchemyError` passent ensuite par un masquage : l'URL complète, le mot de
passe et le nom d'utilisateur (mot entier seulement) sont remplacés avant affichage. Limite
connue : le mot de passe est remplacé partout où il apparaît, y compris à l'intérieur d'un autre
mot, ce qui peut altérer un message sans rien révéler.

**Essai manuel**. **Décision** : aucun chargement réel en E6.4 ; le premier chargement d'une base
autre que `tourisme_test` est celui d'E6.5 (section 8).

## 5. Modèle relationnel cible (migration n° 2)
**`categories`** : inchangée, sauf la structure documentée de `default_opening_hours` (D8).

**`pois`** : colonnes conservées et reprises.

| Colonne | Type | Origine dans le catalogue | Contrainte |
|---|---|---|---|
| `id` | SERIAL PK | — | inchangée |
| `place_id` (nouv.) | VARCHAR(40) | `place_id` | NOT NULL, unique ; CHECK D2 |
| `source` | poi_source | `osm` | inchangée |
| `osm_type`, `osm_id` | existants | déduits de `place_id` | `uq_pois_osm` |
| `name` | VARCHAR(255) | `name.display` | |
| `name_fr` | VARCHAR(255) | `name.variants["name:fr"]` | NULL si absente |
| `name_ar` | VARCHAR(255) | `name.variants["name:ar"]`, sinon `["name(ar)"]` | NULL si absente |
| `category_id` | FK | `category` → `categories.code` | RESTRICT |
| `description_text` | TEXT | `attributes.description.value` (11 lieux) | NULL si `missing` |
| `tags` | JSONB | `tags` | |
| `geom` | geography(Point, 4326) | `ST_SetSRID(ST_MakePoint(lon, lat), 4326)` | index GiST |
| `coord_precision` (nouv.) | VARCHAR(20) enum | `coordinates.precision` | NOT NULL ; `exact`, `approx_center` |
| `address` (modifiée) | JSONB | D7 | NULL |
| `opening_hours_raw`, `opening_hours`, `hours_status` | existants | D8 | |
| `assumed_opening_hours` (nouv.) | JSONB | D8 | NULL |
| `estimated_cost_mad` | NUMERIC(8,2) | `values.cost_mad.value` | NULL si `missing` |
| `cost_origin` (nouv.) | VARCHAR(20) enum | `values.cost_mad.origin` | `osm`, `estimated`, `assumed`, `manual` ; NULL ⇔ coût NULL |
| `visit_duration_min` | INTEGER | `values.visit_duration_min.value` | NULL si `missing` |
| `duration_origin` (nouv.) | VARCHAR(20) enum | `values.visit_duration_min.origin` | idem |
| `data_quality` (modifiée) | NUMERIC(7,6) | `scores.quality` | NOT NULL, défaut 0 (inchangés) ; 0 à 1 |
| `rank_score` (nouv.) | NUMERIC(7,6) | `scores.rank_score` | NULL ; 0 à 1 |
| `osm_notoriety_proxy` (nouv.) | NUMERIC(7,6) | `scores.osm_notoriety_proxy.score` | NULL ; 0 à 1 |
| `tourism_relevance` (nouv.) | VARCHAR(20) enum | `tourism_relevance.value` | NULL ; 4 valeurs E5.4 |
| `rank`, `rank_in_category` (nouv.) | INTEGER NULL | `selection` (aussi dans `enriched`) | > 0 ; CHECK de sélection (ci-dessous) ; `rank` unique, contrainte différée `uq_pois_rank` |
| `phase` (nouv.) | VARCHAR(20) enum NULL | `selection.phase` | `minimum`, `target`, `fill` ; CHECK de sélection |
| `enriched` (nouv.) | JSONB | enregistrement complet, `selection` compris (D3) | NOT NULL ; `selection` = colonnes pour un lieu actif |
| `is_active` | existant | D4 | |
| `catalogue_load_id` (nouv.) | FK `catalogue_loads.id` | chargement en cours (D4, étape 5) ; inchangé à la désactivation | NULL ; RESTRICT |
| `popularity_score`, `embedding`, `curation_status` | existants | non alimentés (D5 ; embeddings plus tard ; `auto` par défaut) | inchangés |

**CHECK de sélection** (`ck_pois_selection_state`) : les trois colonnes sont renseignées
ensemble pour un lieu actif, et toutes à `NULL` pour un lieu désactivé :
`(is_active AND rank IS NOT NULL AND rank_in_category IS NOT NULL AND phase IS NOT NULL)
OR (NOT is_active AND rank IS NULL AND rank_in_category IS NULL AND phase IS NULL)`.
Conséquence : un futur lieu `manual` actif hors sélection (D2, génération reportée) exigera de
revoir cette contrainte. De même, un lieu `manual` actif porte un rang, que le chargement du
catalogue ne libère pas (il ne désactive que les lieux `osm`, amendement E6.3, E) : ce rang peut
entrer en conflit avec un rang du catalogue sur `uq_pois_rank`, et le chargement échouerait au
COMMIT. Ces contraintes seront réexaminées avec la future saisie manuelle ; elles ne sont pas
modifiées en E6.

**Unicité du rang** (`uq_pois_rank`) : contrainte `UNIQUE (rank) DEFERRABLE INITIALLY DEFERRED`,
vérifiée au COMMIT (voir D4). Elle remplace l'index unique partiel `rank WHERE is_active` envisagé
initialement, avec une protection équivalente : le CHECK de sélection impose `rank IS NULL` à tout
lieu inactif et un rang non `NULL` à tout lieu actif, et les valeurs `NULL` ne se heurtent pas dans
une contrainte d'unicité ; seuls les lieux actifs sont donc concernés. Le CHECK de sélection
(`ck_pois_selection_state`) est conservé sans changement. `rank_in_category` n'est pas unique.

Contraintes d'unicité et index ajoutés : unique `place_id` (`uq_pois_place_id`, **non
différée**, arbitre de l'UPSERT) ; unique `rank` (`uq_pois_rank`, différée) ; index
`(category_id, is_active)`. Conservés : GiST `geom`, GIN trigram `name`, `category_id`. Aucun
index sur `enriched` tant qu'aucune requête ne le justifie.

**Nullabilités** (amendement E6.1) : `coord_precision` NOT NULL (tout lieu a des coordonnées
et donc une précision) ; `tourism_relevance`, `rank_score` et `osm_notoriety_proxy` NULL (un
futur lieu `manual` n'aura pas de valeurs E5 ; le chargeur les renseigne toujours pour un lieu du
catalogue) ; `catalogue_load_id` NULL (un lieu manuel n'est issu d'aucun chargement ; le chargeur
le renseigne toujours) ; `data_quality` reste NOT NULL avec le défaut 0, seul son type change.
`place_id` et `enriched` sont NOT NULL (D2, D3) ; `cost_origin`/`duration_origin`,
`assumed_opening_hours`, `address`, `rank`, `rank_in_category` et `phase` sont NULL selon les
règles déjà décrites.

**`catalogue_loads`** (nouvelle) : `id` SERIAL PK ; `run_id VARCHAR(16) NOT NULL` ;
`catalogue_sha256`, `enriched_sha256`, `curation_sha256`, `categories_sha256` en `CHAR(64)` NOT
NULL ; `decisions_sha256 CHAR(64)` NULL (fichier de décisions absent, contrat E5.7) ;
`places_count INTEGER NOT NULL` ; `inserted`, `updated`, `reactivated`, `deactivated` en
`INTEGER NOT NULL DEFAULT 0` (à 0 à l'insertion, étape 4 de D4, renseignés à l'étape 7) ;
`loaded_at TIMESTAMPTZ NOT NULL DEFAULT now()`. `categories_sha256` est retenue car sa provenance est
établie (D9). Pas d'unicité sur `catalogue_sha256` : un catalogue antérieur peut être rechargé
(D4) ; l'idempotence se juge sur le dernier chargement. Seuls les chargements réussis y figurent
(même transaction).

Toutes les énumérations suivent ADR 004 (`str_enum`, VARCHAR + CHECK).

**Garde-fous de la migration n° 2** (amendement E6.1) :
- **montée** : refusée explicitement, avec un message clair, si `pois` contient au moins une
  ligne (ajout de colonnes `NOT NULL` sans défaut, changements de type de `data_quality` et
  `address`) ; sur une table vide, elle s'applique ;
- **descente** : refusée explicitement, avec un message clair, si `pois` contient au moins une
  ligne. Revenir de `address JSONB` à `VARCHAR(500)` détruirait les adresses (aucune conversion
  fidèle), et la descente supprime aussi les colonnes ajoutées (`place_id`, `enriched`, scores,
  sélection…) ; elle n'est donc jamais une perte silencieuse de données chargées. Sur une table
  `pois` vide, la descente est autorisée : `address` repasse en `VARCHAR(500)` sans données à
  convertir, `data_quality` en `REAL`, les colonnes ajoutées et `catalogue_loads` sont
  supprimées. Pour redescendre une base chargée, il faut d'abord vider `pois` volontairement
  (opération hors migration) ; les données restent rechargeables depuis le catalogue.

**Réinitialisation volontaire d'un chargement** (amendement E6.3, F) : opération manuelle, hors
migration et hors chargeur, qui supprime les lignes de `pois` **puis** celles de
`catalogue_loads`, dans **une seule transaction** :
1. `pg_advisory_xact_lock(LOAD_LOCK_KEY)`, le même verrou que le chargeur (amendement E6.3, A),
   **avant toute suppression** : réinitialisations et chargements concurrents sont sérialisés ;
2. suppression des lignes de `pois` ;
3. suppression des lignes de `catalogue_loads` ;
4. COMMIT.

Si `ON DELETE RESTRICT` empêche une suppression à cause d'un itinéraire, **toute** la
transaction est annulée. Les deux tables sont vidées ensemble : vider
`pois` seul laisserait la dernière empreinte dans `catalogue_loads`, et le chargeur répondrait
« déjà chargé » sans rien recharger (D4). Cette procédure **supprime l'historique des
chargements**. Elle est **refusée** tant que des itinéraires référencent des lieux
(`itinerary_stops.poi_id`, `ON DELETE RESTRICT`) : la transaction échoue et rien n'est supprimé ;
les itinéraires ne sont **jamais** supprimés par cette procédure. Aucun paramètre `--force`
n'existe (D4). `categories` n'est pas concernée.

## 6. Stratégie de chargement
1. Résolution de la collecte : `--run RUN_ID|latest`. **Décision** : `latest` désigne la plus
   récente collecte disposant d'une publication `enriched/` complète (les trois fichiers
   présents), et non la plus récente collecte E3 ; une collecte plus récente sans publication
   complète est ignorée.
2. Refus si `.enriched.staging/` ou `.enriched.previous/` existe (publication E5.7 interrompue) :
   le chargeur ne fait pas la reprise d'E5.7 ; il demande de relancer `etl enrich`.
3. Lecture et contrôles, **avant toute connexion en écriture** :
   - `format_version == 1` dans les trois fichiers ;
   - chaîne d'empreintes et `categories_sha256` (D9) ;
   - cohérence des `run_id` : le même dans `catalogue.json`, `places_enriched.json` et
     `selection_report.json`, égal au nom du dossier de la collecte ;
   - compteurs annoncés, lorsqu'ils sont disponibles (tous le sont dans le contrat E5.7
     actuel) : `catalogue.count` = nombre de lieux du catalogue = `selection_report.totals.selected` ;
     `places_enriched.count` = nombre de ses lieux = `selection_report.totals.input` ; pour chaque
     catégorie, `selection_report.by_category[].selected` = nombre de lieux du catalogue de cette
     catégorie. Un compteur absent n'est pas un refus ; un compteur présent et différent l'est ;
   - `place_id` uniques et au bon format, rangs 1 à n uniques, catégories connues, coordonnées
     dans les plages valides, champs obligatoires présents.
4. Conversion pure en lignes (`mapping.py`), déterministe.
5. Transaction D4 ; résumé (insérés, mis à jour, réactivés, désactivés, « déjà chargé »).

Une interruption pendant l'étape 5 n'a aucun effet (rollback). Un chargement ne touche ni
`itineraries` ni `itinerary_stops`.

## 7. Architecture logicielle
```
backend/etl/load/
├── reader.py    lecture des trois fichiers, chaîne d'empreintes, validation du contrat
├── mapping.py   enregistrement du catalogue -> valeurs de colonnes (pur, sans base)
├── service.py   run_load(config, *, run="latest", processed_dir=None, database_url=None)
│                transaction, verrou, upsert, désactivation, catalogue_loads
└── command.py   run_load_command, format_load_report ; codes 0, 1, 2
                 (importé par etl/cli.py à l'appel seulement, amendement E6.4, E4-5)
```
Commande : `python -m etl load [--run RUN_ID|latest] [--config-dir DOSSIER]`, enregistrée dans
`etl/cli.py`. Le chargeur réutilise `app.models` (une seule définition du schéma, sous Alembic) et
`app.core.database.build_engine` avec `Settings.database_url`, comme `etl/hours` réutilise déjà
`app/domain`. Il ne recalcule rien ; seule exception, encadrée : le secours de D8 (option B)
pour une catégorie sans horaires supposés publiés.

## 8. Stratégie de tests
Les tests n'utilisent jamais `backend/data/` (ignoré par Git) : catalogues de test générés par
un utilitaire qui écrit trois fichiers cohérents (empreintes chaînées).

**Périmètre des bases** (amendement E6.1) : E6.1 à E6.4 appliquent et testent les migrations
**exclusivement** sur `tourisme_test` (`TEST_DATABASE_URL`, via `tests/conftest.py`). La base
`tourisme` n'est **pas** migrée avant E6.5 : aucune commande `alembic upgrade` ni aucun
chargement n'y est lancé avant cette étape ; elle reste en `77e63fbd415c`. Le garde-fou existant
de `conftest.py` (arrêt si `TEST_DATABASE_URL` = `DATABASE_URL`) est conservé.

**Nettoyage** (amendement E6.1) : `pois` doit être vide avant le `downgrade base` final de
`conftest.py`, sinon le garde-fou de descente le refuse (section 5).
- Les tests qui passent par `db_session` (transaction externe annulée) ne laissent aucune ligne
  et n'ont rien à nettoyer.
- Les tests qui valident réellement des transactions (connexions séparées, `COMMIT`, verrou,
  chargements concurrents) utilisent une fixture de nettoyage dont la partie après `yield`
  s'exécute **toujours**, que le test réussisse ou échoue : suppression, dans l'ordre des clés
  étrangères, des lignes de `itinerary_stops`, `itineraries`, `pois`, `catalogue_loads` et
  `categories`. Le nettoyage n'attrape aucune exception du test : un échec du test reste un échec,
  et une erreur de nettoyage est signalée à part (erreur de fixture), jamais ignorée.
- Avant le `downgrade base`, `conftest.py` vérifie que `pois` est vide ; sinon la session échoue
  avec un message qui indique le nombre de lignes restantes. Aucun vidage automatique en fin de
  session ne vient masquer un test qui aurait oublié son nettoyage.

- **Unitaires** (`tests/unit/test_load_reader.py`, `test_load_mapping.py`) : `format_version`,
  chaîne d'empreintes, `categories_sha256`, `run_id` différent entre les trois fichiers ou du
  dossier, compteurs annoncés incohérents (`count`, `totals`, `by_category`), `place_id` dupliqué
  ou mal formé, catégorie inconnue, publication interrompue ; conversion d'un lieu (noms,
  `osm_type`/`osm_id`, adresse partielle, valeurs `missing`, origines, horaires
  `osm_parsed`/`unknown`) ; `enriched` égal à l'enregistrement source complet, `selection`
  compris ; `rank`, `rank_in_category` et `phase` égaux à `enriched.selection` ; horaires par
  défaut des catégories (D8) : valeurs publiées reprises (option A), plusieurs valeurs distinctes
  refusées, `raw` différent de `categories.yaml` refusé, catégorie sans valeur publiée servie par
  `fallback_hours()` avec la date de référence d'E5.3 (option B), échec du secours (repli invalide,
  date introuvable) refusé sans écriture.
- **Intégration** (`tests/integration/`, base `tourisme_test`) : migration montante et descendante
  et synchronisation modèles/migrations (tests existants étendus) ; garde-fous de la migration
  n° 2 : montée et descente refusées si `pois` contient une ligne (message explicite, schéma
  inchangé), autorisées sur une table vide ; contraintes nouvelles ;
  chargement complet et comptes par catégorie ; coordonnées relues (`ST_X`, `ST_Y`) égales au
  JSON ; idempotence (second chargement : aucune écriture) ; rollback après panne simulée au milieu,
  y compris l'annulation de la ligne `catalogue_loads` ; `catalogue_load_id` des lieux chargés égal
  au nouveau chargement, ancien `catalogue_load_id` conservé pour les lieux désactivés ; compteurs
  de `catalogue_loads` exacts ; CHECK de sélection (actif sans rang refusé, inactif avec rang
  refusé) ; unicité différée de `rank` : deux lieux actifs qui **échangent leurs rangs** dans une
  même transaction sont acceptés au COMMIT, deux lieux actifs laissés au même rang sont refusés au
  COMMIT (et non à l'instruction), plusieurs lieux inactifs sans rang acceptés ; UPSERT
  `ON CONFLICT (place_id)` fonctionnel avec la contrainte différée présente ;
  désactivation puis réactivation, avec conservation du même `id` SQL ; lieu référencé par un
  itinéraire conservé et désactivé, `enriched` gardant sa dernière `selection` ; rechargement
  d'un catalogue antérieur (nouvelle ligne `catalogue_loads`, lieux réactivés avec leurs `id`) ;
  répétition sans modification : aucune nouvelle ligne dans `catalogue_loads` ; deux chargements
  concurrents du même catalogue (deux connexions) : un seul chargement, l'autre « déjà chargé »,
  une seule ligne `catalogue_loads`, aucun doublon dans `pois` ; `ST_DWithin` et filtre par
  catégorie avec les index.
- **CLI** (`tests/unit/test_etl_cli_load.py` ou intégration) : aide, succès, erreurs, codes de
  sortie, sortie d'erreur sans trace.
- **Manuel (E6.5)** : chargement réel, 170 lieux actifs, comptes par catégorie égaux au
  rapport, second chargement « déjà chargé ».

**Résultat d'E6.5** (2026-12-21, base `tourisme`). Chaque étape a été autorisée séparément :
1. contrôles en lecture seule : publication `20261206T121825Z` acceptée sans connexion
   (empreintes `dc5a759b…`, `0360579d…`, `8312960e…`), base en `77e63fbd415c` et vide ;
   `pytest -q` (1 431 réussis) sans aucune écriture dans `tourisme` ;
2. sauvegarde `pg_dump -Fc` hors du dépôt, vérifiée avec `pg_restore --list` ;
3. `alembic upgrade de869bf5c517` (révision explicite) : schéma de la section 5 vérifié
   (`catalogue_loads`, `place_id`, `enriched`, `address` en `JSONB`, `data_quality` en
   `NUMERIC(7,6)`, `uq_pois_rank` différée, index), tables vides, extensions inchangées ;
4. `python -m etl load --run 20261206T121825Z` : `catalogue_loads` n° 1, 170 insérés, 0 mis à
   jour, 0 réactivé, 0 désactivé ; 9 catégories ; comptes par catégorie et phases (75 / 80 / 15)
   égaux au rapport de sélection ; rangs 1 à 170 ; coordonnées des 170 lieux égales au JSON ;
5. second chargement : « déjà chargé », code 0, contenu des tables identique (empreinte de
   toutes les lignes) et aucun compteur d'écriture modifié ;
6. `ST_DWithin`, emprise et filtre par catégorie : plans d'exécution sur `idx_pois_geom` et
   `ix_pois_category_id`.

## 9. Découpage E6
| # | Objectif | Fichiers | Dépend de | Critères d'acceptation |
|---|---|---|---|---|
| E6.0 | Cet ADR, décisions validées | `docs/adr/007-chargement-catalogue-postgis.md` | — | D1 à D10 décidées (D8 : approche hybride) ; aucun point ouvert ; tranchés : préfixe `manual:` réservé, pas de `--force`, `popularity_score` conservée non alimentée, `housename`/`suburb` hors `address`, définition de `latest`, compteurs sans double comptage ; reportés : définition des conventions d'identification des lieux manuels (saisie manuelle ; `manual:` réservé, non obligatoire), usage ou suppression de `popularity_score` (B1 ou source réelle), endpoints (B1, D10) |
| E6.1 | Migration n° 2 et modèles | `alembic/versions/…`, `app/models/poi.py`, `category.py`, `enums.py`, nouveau `catalogue_load.py`, `tests/conftest.py`, `tests/integration/test_migrations.py`, `test_models.py` | E6.0 | Montée/descente propres, refusées si `pois` n'est pas vide ; migrations appliquées sur `tourisme_test` uniquement (`tourisme` reste en `77e63fbd415c`) ; `pois` vérifié vide avant le `downgrade base` final ; modèles synchronisés ; contraintes testées, dont `uq_pois_rank` différée (échange de rangs accepté au COMMIT) ; tests existants verts |
| E6.2 | Lecteur et conversion | `etl/load/reader.py`, `mapping.py`, utilitaire de catalogue de test, tests unitaires | E6.0 | Contrôles et conversion testés sans base |
| E6.3 | Service transactionnel | `etl/load/service.py`, tests d'intégration | E6.1, E6.2 | Idempotence sans doublon dans `catalogue_loads`, rollback, désactivation/réactivation avec `id` conservés, catalogue antérieur avec rangs réattribués, chargements concurrents, itinéraires préservés |
| E6.4 | Commande `etl load` | `etl/load/command.py`, `etl/cli.py`, tests CLI | E6.3 | Codes 0/1/2, résumé, erreurs sur stderr |
| E6.5 | Chargement réel et documentation | `docs/data-pipeline.md`, ADR 007 (statut), `README.md` | E6.4 | 170 lieux actifs, second chargement sans écriture, requêtes spatiales vérifiées (atteints le 2026-12-21, section 8) |

Validation commune : `pytest -q`, `ruff check .`, `ruff format --check .` dans le conteneur `api`.

## 10. Risques et compromis
- **Double représentation** (colonnes + `enriched`) : divergence possible si une écriture hors
  chargeur modifie l'une sans l'autre. Le chargeur est le seul écrivain en E6.
- **`data_quality` change de type** : sans risque aujourd'hui (table vide) ; à faire avant tout
  chargement.
- **`address` change de type** : idem ; la descente est refusée tant que `pois` n'est pas vide
  (section 5), pour ne jamais détruire d'adresses en silence.
- **Lecture de `places_enriched.json`** (10 Mo) à chaque chargement pour D9.
- **Unicité différée de `rank`** : un doublon n'est détecté qu'au COMMIT, et non à l'instruction
  fautive ; le message d'erreur est donc moins localisé. Les contrôles de lecture (rangs 1 à n
  uniques, section 6) l'écartent en amont ; la contrainte reste la garantie finale.
- **Horaires des catégories** (D8) : l'option A dépend de la présence d'un lieu `unknown` par
  catégorie ; le secours B réutilise une fonction d'E5.3 et dépend de sa date de référence ; un
  échec refuse le chargement plutôt que de laisser une catégorie sans horaires.
- **Base de développement** : E6.5 est la première écriture du projet dans `tourisme`, y compris
  sa migration (E6.1 à E6.4 n'utilisent que `tourisme_test`, section 8).
- **Base de test** : vidée à chaque session (`downgrade base`), ce qui teste la descente à chaque
  exécution. Avec le garde-fou de descente, `pois` doit être vide à la fin de la session : les
  tests qui valident réellement des transactions (chargements concurrents, E6.3) nettoient leurs
  lignes par une fixture exécutée même en cas d'échec, et `conftest.py` vérifie que `pois` est
  vide avant le `downgrade base` final (section 8).

## 11. Conséquences
**Positives** : catalogue interrogeable (spatial, catégorie, rang) sans perte ; identifiants
stables pour les itinéraires ; traçabilité jusqu'à la publication E5.7 et à la configuration ;
réexécution sûre.

**Négatives** : `pois` gagne une quinzaine de colonnes ; deux colonnes changent de type ;
`popularity_score` reste inutilisée ; le chargeur dépend de `app.models` et de la base ; environ
1,3 Mo de JSONB en base (négligeable).

## 12. Références
- ADR 001 : embeddings en `REAL[]` (colonne `embedding` inchangée).
- ADR 004 : Docker, SQLAlchemy synchrone, énumérations VARCHAR + CHECK, base `tourisme_test`.
- ADR 005 : interprétation des horaires (format hebdomadaire E4).
- ADR 006 : enrichissement, sélection, contrat de sortie E5.7 ; cet ADR précise ses annonces
  pour E6 : `popularity_source = osm_notoriety_proxy` devient la colonne `osm_notoriety_proxy`
  (D5) ; `source_ref` est le `place_id` (D2) ; la provenance est conservée dans `enriched` et
  par les colonnes `cost_origin`/`duration_origin` (D3) ; `Category.default_opening_hours` passe au
  format E4 (D8).
