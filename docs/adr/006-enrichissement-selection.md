# ADR 006 : enrichissement des lieux et sélection du catalogue

**Statut :** accepté (semaine 3, étape E5 ; décisions validées avant E5.4) ; implémenté jusqu'à
E5.7 (commande `python -m etl enrich`)

## Contexte
Les étapes E2 à E4 ont produit, pour la collecte `20261206T121825Z`, 823 lieux nettoyés
(`clean/places.json`), 9 fusions et 19 cas ambigus (`clean/duplicates.json`) et l'interprétation
de leurs horaires (`hours/places_hours.json`). Aucun code ne calcule encore la qualité des données,
la notoriété ou la sélection du catalogue : `curation.yaml` n'est lu que par `etl config`.

L'audit de préparation a montré quatre difficultés :

- **Déséquilibre des données OSM.** Les restaurants sont mieux renseignés (cuisine, site web,
  horaires) que les monuments. Un seuil fondé sur la seule complétude des données garderait
  248 restaurants sur 435 mais 4 jardins sur 23 et aucune place sur 10.
- **Aucune popularité réelle.** Ni avis ni fréquentation ne sont disponibles.
- **Doublons entre catégories.** Jemaa el-Fna existe comme monument (`node/3733264423`), comme
  place (`way/1205420793`) et comme marché (`relation/7487205`). E3 ne compare que des lieux de
  même catégorie ; seul le couple nœud/chemin est signalé comme ambigu.
- **Lieux emblématiques absents** de la collecte : mosquée Koutoubia, medersa Ben Youssef,
  palais El Badi, jardins de la Ménara. Les règles de collecte (`pipeline.yaml`) ne les ont pas
  reconnus.

E5 doit enrichir chaque lieu avec des valeurs dont la provenance est connue, mesurer la qualité des
données sans rien inventer, puis sélectionner un catalogue diversifié d'au plus 170 lieux
(`target_total`, jamais forcé à la hausse ; alerte sous 100) pour le MVP.

## Décisions

### D1. Qualité des données, éligibilité et pertinence touristique

#### Qualité et éligibilité
`qualité = 0,5 × fiabilité + 0,5 × complétude` (valeurs dans [0, 1]).

**Fiabilité** : moyenne de deux composantes.

| Composante | Valeur | Source |
|---|---|---|
| `name` | 1 si le nom est non vide et non générique, **quelle que soit l'écriture** (latine, arabe, tifinagh, hébreu…) ; 0 si E3 l'a marqué `generic_name` | avertissements E3 |
| `position` | 1 pour un nœud OSM ; 0,5 pour un centre calculé (`approx_center`) | coordonnées E3 |

L'avertissement `no_latin_name` n'entre pas dans le score : il reste une information d'affichage.

**Complétude** : somme pondérée de valeurs **présentes dans OSM**. Une valeur estimée, supposée ou
manquante vaut 0.

| Composante | Poids | Valeur |
|---|---|---|
| `hours` | 0,30 | `osm_parsed` = 1 ; `osm_unparsed` = 0,25 ; `unknown` = 0 |
| `description` | 0,20 | tag `description` présent |
| `reference` | 0,15 | `wikidata` ou `wikipedia` présent |
| `contact` | 0,15 | site web ou téléphone valide présent |
| `address` | 0,10 | rue présente |
| `practical` | 0,10 | `fee`, `charge` ou `cuisine` présent |

**Éligibilité** : `eligible = qualité ≥ 0,35` (`min_quality`, inchangé). Ce seuil écarte surtout
les lieux peu fiables, pas les lieux peu renseignés :

| Profil | Fiabilité | Qualité | Éligible si | Lieux (collecte actuelle) |
|---|---|---|---|---|
| nom exploitable, position exacte | 1,00 | 0,500 + 0,5 × C | toujours | 733 |
| nom exploitable, position approximative | 0,75 | 0,375 + 0,5 × C | toujours | 86 |
| nom générique, position exacte | 0,50 | 0,250 + 0,5 × C | C ≥ 0,20 | 4 |
| nom générique, position approximative | 0,25 | 0,125 + 0,5 × C | C ≥ 0,45 | 0 |

(C = complétude.) Chaque composante est conservée dans le fichier de sortie pour expliquer le score.

**Précisions de mise en œuvre (E5.4).**
- Une valeur ne compte que si E3 l'a validée (statut `present`) : un site web ou un téléphone
  `invalid` vaut 0, comme une valeur `missing`. Les horaires viennent du `hours_status` d'E4.
- La position vaut 1 pour `coord_source = node` et 0,5 pour `way_center` ou `relation_center`
  (les lieux marqués `approx_center`).
- Les scores sont calculés en `Decimal`, sans flottant, puis arrondis à **6 décimales**
  (`ROUND_HALF_UP`). Les scores composés (qualité, `rank_score`) sont calculés à partir des valeurs
  arrondies publiées : les formules se vérifient exactement sur le fichier de sortie.
- L'éligibilité compare la qualité arrondie au seuil, bornes comprises (`qualité ≥ 0,35`).

#### Pertinence touristique (`tourism_relevance`)
L'éligibilité ne mesure que la qualité des données. La pertinence touristique dit si le lieu a sa
place dans un catalogue touristique. Elle est calculée **uniquement à partir de la catégorie et de
tags OSM observés**, sans information inventée, et ne dépend pas de `osm_notoriety_proxy`.

| Valeur | Règle (appliquée dans cet ordre) |
|---|---|
| `not_relevant` | tag `access=private` ou `access=no` (lieu fermé au public) |
| `service` | catégorie `restaurant` ou `cafe` : pause pendant l'itinéraire |
| `primary` | autre catégorie avec au moins un signal touristique explicite : `tourism` ∈ {`attraction`, `museum`, `gallery`, `viewpoint`}, un tag `historic`, un tag `heritage*`, `wikidata` ou `wikipedia` |
| `secondary` | autre catégorie sans signal explicite : l'intérêt repose sur la catégorie seule |

`access=customers` n'est **pas** un motif d'exclusion : il désigne les visiteurs payants, par
exemple pour le palais Bahia (`relation/7117612`).

Précisions des signaux : seule la clé `historic` compte (`historic:civilization` ou
`historic:period` seuls ne suffisent pas) ; « un tag `heritage*` » désigne toute clé qui commence
par `heritage` (`heritage`, `heritage:operator`…) ; `wikidata` et `wikipedia` ne comptent que
validés par E3 (statut `present`).

**Pertinence touristique et exclusion humaine sont deux informations distinctes.**
`tourism_relevance` (E5.4) décrit ce que disent les données OSM ; elle n'est **jamais modifiée**
par une décision humaine. Une décision `exclude` (D4) est traitée en **E5.5** et enregistrée à part :
dans les `decisions[]` du lieu, avec son motif, et dans `excluded_by_decision` du rapport. Un lieu
exclu garde donc sa pertinence calculée (par exemple `primary`), et le rapport compte séparément
les lieux `not_relevant` et les lieux exclus par décision. Les lieux `secondary` sélectionnés
forment la liste de revue humaine avant E6 : c'est là que se trouvent les lieux douteux qu'aucun
tag ne permet de repérer (exemple : « Palmeraie Hotel Complex », un jardin d'hôtel classé
`garden_park`).

**Candidat à la sélection** = `eligible` et `tourism_relevance ≠ not_relevant` et non écarté par
une décision humaine (E5.5). Ces trois conditions sont évaluées indépendamment et combinées
seulement à la sélection (E5.6). La pertinence ne modifie pas le classement.

### D2. Notoriété : `osm_notoriety_proxy`
Indice indirect calculé à partir de signaux OSM observés (somme plafonnée à 1) :

| Signal | Points |
|---|---|
| `wikidata` présent | 0,35 |
| `wikipedia` présent | 0,25 |
| `tourism=attraction` | 0,15 |
| un tag `heritage*` | 0,15 |
| langues du nom (`name:*`) | 0,025 par langue, au plus 4 |

Une langue du nom est une clé `name:xx` ou `name:xxx` (`name:fr`, `name:ary`) ; les clés
numérotées `name:1` ou `name:ar:1` présentes dans la collecte ne sont pas des langues. Avec ces
points, tous les signaux réunis valent exactement 1 : le plafond est une garde si les points
changent.

**Ce n'est pas une popularité réelle.** Le nom `osm_notoriety_proxy` est utilisé partout
(fichiers, base, API) avec la description « indice indirect de notoriété issu d'OpenStreetMap ».
Le mot « popularité » n'est jamais employé seul.

**Classement** : `rank_score = 0,75 × qualité + 0,25 × osm_notoriety_proxy`.

La qualité domine : la notoriété ne peut faire passer un lieu devant un autre que si leur écart de
qualité est inférieur à 0,25 / 0,75 ≈ 0,33. La validation de la configuration exige un poids de
qualité d'au moins 0,70 et une somme des poids égale à 1, vérifiée exactement : les poids et
`min_quality` sont lus comme des `Decimal` d'au plus 6 décimales. L'ancienne clé `popularity` est
refusée. Sur la collecte actuelle, comparé à un classement par la qualité seule, 17 lieux sur 170
changent, surtout des souks à égalité de qualité.

### D3. Lieux emblématiques absents
1. **Collecte ciblée OSM**, dans une étape séparée **E2.1** qui a besoin d'un accord explicite
   pour l'appel réseau à Overpass. La liste exacte d'identifiants OSM est validée avant la
   collecte, puis ajoutée à `pipeline.yaml` (`targeted_elements` : `ref`, `category`, `reason`).
   Une nouvelle collecte est lancée et E3/E4 sont rejouées. Les valeurs gardent `origin = osm` ;
   la catégorie est marquée `classification = targeted`.
2. **Ajout manuel en dernier recours**, seulement pour un lieu introuvable ou inexploitable dans
   OSM, via `manual_places.yaml` (étape séparée). `source_url`, `verified_by` et `verified_at`
   sont obligatoires et les valeurs ont `origin = manual`. **Sans source vérifiable, rien n'est
   ajouté** : ni coordonnées, ni horaires, ni description.

Lieux visés : Koutoubia (`religious_site`), Ben Youssef (`monument`), El Badi (`monument`),
Ménara (`garden_park`). E5.0 à E5.6 n'en dépendent pas.

### D4. Doublons entre catégories, cas ambigus et décisions humaines
1. **Décisions humaines** dans `etl/config/catalogue_decisions.yaml` (E5.5), distinct de
   `review_decisions.yaml` (E3, fusions de doublons). Chaque décision a un motif `reason`
   obligatoire et non vide ; les identifiants sont des `place_id` (`osm:node/ID`, `osm:way/ID`,
   `osm:relation/ID`) :
   - `same_place` (`keep`, `drop[]`) : plusieurs objets OSM pour un même lieu ; `keep` est
     conservé, chaque lieu de `drop` est exclu par décision ;
   - `exclude` (`place_id`) : lieu écarté du catalogue ; ne modifie pas `tourism_relevance` (voir D1) ;
   - `keep_separate` (`members[]`, au moins 2) : lieux distincts malgré leur ressemblance ; les
     groupes ambigus qui les relient sont résolus et ne les relient plus.
2. **Validation du fichier.** Fichier absent : aucune décision. YAML invalide, champ inconnu,
   motif vide, identifiant mal formé ou contradiction : erreur bloquante. Sont des contradictions :
   un lieu écarté par deux décisions, un lieu à la fois `keep` et écarté, deux lieux déclarés à la
   fois `same_place` et `keep_separate`, une décision `keep_separate` en double. Le fichier est lu
   par un chargeur dédié (`etl/enrich/decisions.py`), pas par `load_etl_config()` : les commandes
   E2 à E4 n'en dépendent pas.
3. **Application.** Une décision dont **au moins un lieu** est absent de la collecte n'est **pas
   appliquée du tout** : elle figure dans `decisions.unmatched`, avec un avertissement. Les
   décisions humaines explicites priment sur toute résolution automatique. Pour la traçabilité,
   chaque décision garde son action, ses identifiants, son motif, sa position dans le fichier et
   son statut (`applied` ou `unmatched`) ; aucun auteur ni aucune date n'est ajouté s'ils ne
   figurent pas dans le fichier. Un lieu exclu par décision garde ses données, ses scores et sa
   pertinence touristique.
4. **Groupes ambigus non résolus.** Les groupes d'E3 qu'aucune décision ne résout sont réunis en
   **composantes connexes** : des groupes qui partagent un lieu forment une seule composante
   (Azalai : trois groupes deux à deux, une composante de 3 lieux ; Falafil : chaîne de deux
   groupes, une composante de 3 lieux). E5.5 ne fusionne, ne supprime et n'écarte aucun lieu : les
   composantes sont transmises à E5.6, avec les paires déclarées distinctes (`separated`) qui
   restent dans une composante par un autre lien.
5. **Représentant d'une composante (E5.6).** Un seul lieu par composante entre dans le catalogue,
   choisi **avant** l'application des quotas de catégories :
   - seuls les **candidats** de la composante sont considérés (éligibles, pertinents, non exclus
     par décision) ; une composante sans candidat n'a aucun représentant ;
   - les candidats sont triés par `rank_score` décroissant, puis par `place_id` croissant
     (comparaison de chaînes : `osm:node/10` précède `osm:node/9`) ; le premier est retenu ;
   - un candidat suivant n'est retenu aussi que s'il est déclaré distinct, par une décision
     `keep_separate`, de **chacun** des représentants déjà retenus dans la composante ;
   - les autres candidats sont bloqués (`ambiguous_blocked`), avec les représentants qui les
     bloquent (`kept`) ;
   - **aucun remplacement** : un représentant que les quotas ou les plafonds empêchent ensuite
     d'entrer n'est pas remplacé par un autre membre, qui reste bloqué.
   Une décision `keep_separate` qui couvre un groupe entier le résout dès E5.5 : ses lieux ne
   sont alors reliés par aucune composante.
6. Première décision : Jemaa el-Fna `same_place`, `keep = osm:way/1205420793` (la place),
   `drop = [osm:node/3733264423, osm:relation/7487205]`. Le musée Jemaa el-Fna
   (`way/476368906`) est un lieu distinct et reste candidat. Sur la collecte actuelle, la
   décision est appliquée en entier : 2 lieux exclus par décision (1 monument, 1 souk_craft), le
   groupe ambigu node/way résolu, 18 groupes non résolus en 15 composantes, **818 candidats**.

### D5. Sélection et diversité
**Paramètres** (`curation.yaml`, modifié en E5.4 et E5.6) :

| Paramètre | Valeur | Nature |
|---|---|---|
| `catalogue.min_total` | 100 | seuil d'alerte (signalé s'il n'est pas atteint, jamais forcé) |
| `catalogue.target_total` | 170 | **plafond effectif de la sélection**, jamais forcé à la hausse |
| `catalogue.max_total` | 300 | borne de validation de la configuration (`target_total ≤ max_total`), sans effet direct sur la sélection |
| `diversity.max_share_per_category` | 0,30 (de l'objectif : 51 lieux) | limite stricte |
| `diversity.group_caps.food` | 0,40, restaurants et cafés réunis | **limite maximale, jamais une cible** |
| `min_quality` | 0,35 | seuil strict |
| `ranking` | `quality: 0.75`, `osm_notoriety_proxy: 0.25` | pondérations |

| Catégorie | Min | Objectif | Max |
|---|---|---|---|
| museum | 8 | 18 | 28 |
| religious_site | 3 | 3 | 10 |
| hammam_spa | 3 | 8 | 10 |
| monument | 15 | 25 | 33 |
| garden_park | 5 | 12 | 18 |
| square_viewpoint | 5 | 8 | 10 |
| souk_craft | 8 | 18 | 25 |
| restaurant | 20 | 42 | 50 |
| cafe | 10 | 23 | 30 |
| **Total** | 77 | 157 | 214 |

**Cohérence vérifiée par la validation de la configuration** : somme des minimums ≤ `min_total`
(77 ≤ 100) ; somme des objectifs ≤ `target_total` (157 ≤ 170) ; objectifs alimentaires ≤ plafond
alimentaire (65 ≤ 68) ; chaque minimum ≤ objectif ≤ maximum ; maximum de catégorie ≤ part
maximale (restaurant : 50 ≤ 51) ; `min_total` ≤ `target_total` ≤ `max_total`.

Mise en œuvre (`etl/settings.py`, E5.6) : les parts (`max_share_per_category`,
`group_caps.food.max_share`) sont des `Decimal` d'au plus 6 décimales, et les plafonds en nombre
de lieux sont arrondis à l'entier inférieur : `floor(0,30 × 170) = 51`, `floor(0,40 × 170) = 68`.
Les catégories du groupe sont listées dans le YAML (`group_caps.food.categories:
[restaurant, cafe]`), sans doublon et toutes présentes dans `per_category` ; `food` est le seul
groupe accepté.

**Règle d'admission.** Un candidat est ajouté seulement si toutes ces conditions sont vraies :

1. sa catégorie est sous son maximum et sous la part maximale (`floor(0,30 × target_total)`) ;
2. le total est inférieur à `target_total` (et donc à `max_total`) : `target_total` est le
   plafond effectif, dans toutes les phases ;
3. s'il s'agit d'un restaurant ou d'un café, ce groupe compte moins de
   `floor(0,40 × target_total)` lieux (68) ;
4. il est le représentant de sa composante ambiguë (D4.5), ou n'appartient à aucune composante.

**Trois phases**, chacune ajoutant à chaque fois le meilleur candidat admissible toutes catégories
confondues (tri par `rank_score` décroissant, puis par `place_id`) : (1) jusqu'au minimum de
chaque catégorie (`minimum`), (2) jusqu'à son objectif (`target`), (3) jusqu'au maximum de
chaque catégorie, dans la limite de `target_total` (`fill`). La phase `fill` ne fait donc pas
croître le total vers `max_total` : elle répartit les places restantes jusqu'à 170 entre les
catégories qui ont atteint leur objectif. La sélection s'arrête quand aucun candidat n'est plus
admissible ou que `target_total` est atteint. Les candidats bloqués par ambiguïté (D4.5) n'entrent
dans aucune phase.

**Garanties.** Les conditions 1, 2 et 4 sont vérifiées à chaque ajout. Si le total atteint 170, la
condition 3 garantit au plus 40 % de restauration. Un minimum n'est manqué que si la catégorie
manque de candidats éligibles, pertinents et non bloqués : il est alors signalé dans
`impossible_quotas`.

**Total inférieur à l'objectif.** Le catalogue peut compter moins de 170 lieux. Aucun lieu non
éligible ou non pertinent n'est jamais ajouté pour combler un manque. Le rapport indique
`target_reached = false` et, sous 100 lieux, l'alerte `below_min_total`.

**Contrôle final du plafond alimentaire.** Si le total final est inférieur à l'objectif, la
restauration peut dépasser 40 % du total réel. On retire alors le lieu de restauration le moins
bien classé, puis on recommence jusqu'à respecter `restauration ≤ 0,40 × total`. Il n'y a pas de
nouveau complément : l'arrêt de la sélection prouve qu'aucun lieu touristique n'est admissible, et
ajouter de la restauration recréerait le dépassement. Chaque retrait réduit la part alimentaire, ce
qui garantit l'arrêt. Le lieu retiré est le dernier dans l'ordre de classement (plus petit
`rank_score`, puis plus grand `place_id`), quelle que soit sa catégorie : **le plafond alimentaire
prime sur les minimums**. Une catégorie alimentaire qui passe ainsi sous son minimum est signalée
dans `impossible_quotas` (motif `food_cap`) et lève l'alerte `food_cap_below_min`.

**Motifs de non-sélection (E5.6).** Chaque lieu non retenu reçoit **tous** ses motifs applicables
(`reasons`) et un motif principal (`reason`) : le premier dans cet ordre de priorité.

| Priorité | Motif | Signification |
|---|---|---|
| 1 | `decision_excluded` | exclu par une décision humaine (`exclude` ou `drop` de `same_place`, D4) |
| 2 | `not_eligible` | qualité inférieure à `min_quality` (D1) |
| 3 | `not_relevant` | `tourism_relevance = not_relevant` (D1) |
| 4 | `ambiguous_blocked` | candidat bloqué par le représentant de sa composante (D4.5) |
| 5 | `removed_by_food_cap` | retiré par le contrôle final du plafond alimentaire |
| 6 | `category_full` | sa catégorie a atteint son maximum ou la part maximale |
| 7 | `food_cap` | le groupe food a atteint son plafond, ou un lieu food de plus dépasserait 40 % du total final |
| 8 | `target_reached` | le total a atteint `target_total` |

La décision humaine passe en premier parce qu'elle prime sur toute règle automatique ; viennent
ensuite les conditions de candidature, l'ambiguïté (tranchée avant les quotas), le retrait final,
puis les limites de sélection, de la plus spécifique à la plus générale. Les motifs 1 à 3 peuvent
se cumuler ; un candidat bloqué ou retiré n'a pas de motif de quota ; les motifs 6 à 8 peuvent se
cumuler (exemple : `category_full` et `target_reached`).

**Statuts et alertes.** Le statut d'une catégorie est le plus grave qui s'applique, dans cet
ordre : `below_min` (sous son minimum), `below_target` (sous son objectif), `capped` (à son
maximum ou à la part maximale), sinon `ok`. Un minimum manqué figure dans `impossible_quotas` et
un objectif manqué (minimum atteint) dans `unmet_targets`, avec le nombre de candidats disponibles
et un motif : `not_enough_candidates`, `category_full` (objectif supérieur à la part maximale,
exclu par la validation), `food_cap` ou `target_reached`. Alertes : `below_min_total` (total sous
`min_total`) et `food_cap_below_min` (le plafond alimentaire a fait passer une catégorie sous son
minimum). Un objectif total non atteint n'est pas une alerte : `target_reached` vaut `false`.

**E5.6 et E5.7.** E5.6 est une étape **pure** (`etl/enrich/selection.py`,
`select_catalogue()`) : elle reçoit les entrées E5.1, les scores et la pertinence E5.4, les
décisions E5.5 et `curation.yaml`, et renvoie un résultat immuable (lieux sélectionnés avec
`rank`, `rank_in_category` et `phase` ; lieux non retenus avec leurs motifs ; composantes ;
statistiques ; quotas manqués ; alertes ; liste de revue ; paramètres appliqués). Elle n'écrit
aucun fichier, ne modifie aucune donnée et ne fusionne aucun lieu. Le prédicat de candidature est
recompté avec les compteurs d'E5.5 : une divergence est une erreur. L'écriture de
`catalogue.json` et `selection_report.json`, et la commande `enrich`, appartiennent à E5.7.

### D6. Provenance des valeurs
Chaque valeur enrichie est un objet :

```json
{ "value": 50, "status": "present", "origin": "estimated",
  "basis": "défaut de la catégorie museum", "source": "etl/config/categories.yaml",
  "observed_at": null }
```

`status` vaut `present` ou `missing`. `origin` vaut `osm`, `estimated`, `assumed` ou `manual`
quand la valeur est présente, et `null` quand elle manque.

| Origine | Utilisation | Règle d'affichage (API, Flutter) |
|---|---|---|
| `osm` | valeur lue dans un tag OSM (`source` = `osm:<type>/<id>`, `observed_at` = date des données OSM) | valeur affichée, source OSM mentionnée |
| `estimated` | coût et durée par défaut de la catégorie, **seulement si OSM ne fournit rien** | « ≈ 50 MAD (estimation) » ; **jamais présenté comme un prix officiel** |
| `assumed` | horaires de repli de la catégorie, dans le champ séparé `assumed_opening_hours` | « Horaires inconnus — hypothèse : 9 h–18 h » ; **jamais présenté comme un horaire confirmé** |
| `manual` | ajout humain avec `source_url`, `verified_by`, `verified_at` | « vérifié manuellement le … » |

Règles :

- Coût : `fee=no` → 0 MAD (`osm`) ; `charge=Dh 100` → 100 MAD (`osm`) ; `fee=yes` sans montant ou
  aucun tag → défaut de la catégorie (`estimated`, `basis` explicite).
- Durée de visite : toujours `estimated`, aucun tag OSM ne la fournit.
- Horaires : `opening_hours` reprend l'enregistrement E4 tel quel. Un horaire `unknown` n'est
  **jamais** remplacé : les horaires de repli vont dans `assumed_opening_hours`, interprétés par
  le même module (`app/domain/opening_hours`) et au même format hebdomadaire E4. Un lieu
  `osm_parsed` n'a pas d'horaires supposés.
- Description, adresse, site web, téléphone, wikidata, wikipedia, cuisine : valeur OSM ou
  `missing`. Aucune estimation n'est possible pour ces champs.
- Une valeur `estimated` ou `assumed` ne compte jamais dans la complétude (D1).

Le schéma de base (E6, migration n° 2) suivra ce modèle : `cost_origin`, `duration_origin`,
`assumed_opening_hours`, `provenance` JSONB, `popularity_source = osm_notoriety_proxy`.
`Category.default_opening_hours` passe au format hebdomadaire E4.

## Sorties
E5 ne lit que les sorties E3/E4 et la configuration ; elle écrit dans
`data/processed/<run>/enriched/` (ignoré par Git). Les fichiers ne contiennent aucune date
d'exécution : deux exécutions sur les mêmes entrées donnent les mêmes octets. Sérialisation du
projet (`etl/transform/output.py`) : UTF-8 sans échappement, indentation de 2, saut de ligne
final ; ordre des lieux par `place_id` (catalogue : par rang) et ordre des clés fixé par le code.

### Contrat retenu pour E5.7
Le contrat initial (`name.scripts[]`, `values` étendu à l'adresse et aux contacts, `warnings[]`
et `provenance` globaux) supposait des structures absentes des sorties E3. Il a été revu avant
l'implémentation pour **reprendre les données telles qu'elles existent, sans rien inventer** :

- **Nom** : structure E3 conservée (`display`, `display_source`, `original`, `variants`,
  `match_keys`, `changes`, `source`) ; aucun champ `scripts[]`.
- **Coordonnées** : `precision` ajoutée selon `coord_source` : `node` → `exact`,
  `way_center` et `relation_center` → `approx_center` ; une autre valeur est une erreur.
- **Attributs** : `attributes`, `tags`, `tag_origins`, `tag_conflicts`, `sources` sont copiés
  d'E3 sans modification ; un champ facultatif absent d'E3 reste absent.
- **Valeurs calculées** : seuls `cost_mad`, `visit_duration_min`, `opening_hours` et
  `assumed_opening_hours` sont dans `values`, chacun avec sa provenance (D6) ; les autres champs
  gardent la provenance E3 de leur attribut.
- **Avertissements** : par lieu dans `warnings` (`clean` d'E3, `values` d'E5.2, `hours` d'E5.3) ;
  comptés par code dans le rapport, qui sépare les avertissements globaux (décisions).
- **Distributions** : comptages par valeur pour les variables catégorielles,
  `{count, min, max, median}` pour les scores ; médiane d'un nombre pair de valeurs arrondie à
  6 décimales (`ROUND_HALF_UP`).
- **Catalogue** : enregistrement enrichi complet de chaque lieu retenu, plus `selection`.
- Pas d'option `--dry-run`.

### `places_enriched.json` : tous les lieux d'E3

```text
{ format_version: 1, run_id,
  inputs: {clean_sha256, duplicates_sha256, hours_sha256, categories_sha256, curation_sha256, decisions_sha256},
  scoring: {version, decimal_places, rounding, reliability, completeness, quality_formula, min_quality,
            osm_notoriety_proxy_signals, ranking_weights, tourism_relevance_rules},
  count,
  places: [ {
    place_id, category, other_categories, name, name_alternatives,        ← copiés d'E3
    coordinates: {lat, lon, coord_source, source, precision: "exact" | "approx_center"},
    attributes, tags, tag_origins, tag_conflicts, sources,               ← copiés d'E3
    merged_group_id,
    values: {cost_mad, visit_duration_min: {value, status, origin, basis, source, observed_at},
             opening_hours: {record (E4), origin, basis, source, observed_at},
             assumed_opening_hours: {value: {raw, weekly, is_24_7} | null, status, origin, basis, source, observed_at}},
    scores: {reliability: {score, components: {name, position}},
             completeness: {score, components: {hours, description, reference, contact, address, practical}},
             quality, osm_notoriety_proxy: {score, signals}, rank_score},
    eligibility: {eligible, reasons[]},
    tourism_relevance: {value: "primary" | "secondary" | "service" | "not_relevant", signals[]},
    ambiguity: {group_ids[], component_id, resolution: "none" | "resolved_by_decision" | "unresolved"},
    decisions: [ {decision_index, action, role: "keep" | "drop" | "exclude" | "keep_separate", reason} ],
    excluded_by_decision,
    warnings: {clean: [code], values: [{code, message}], hours: [{code, message}]} } ] }
```

`decisions_sha256` vaut `null` si `catalogue_decisions.yaml` est absent (aucune décision).

### `catalogue.json` : les lieux sélectionnés, seule entrée d'E6

```text
{ format_version: 1, run_id, inputs: {enriched_sha256, curation_sha256, decisions_sha256}, count,
  places: [ { …enregistrement enrichi…, selection: {rank, rank_in_category, phase: "minimum" | "target" | "fill"} } ] }
```

Chaque lieu, sans son bloc `selection`, est identique à son enregistrement dans
`places_enriched.json`.

### `selection_report.json`

```text
{ format_version: 1, run_id,
  inputs: {enriched_sha256, catalogue_sha256, curation_sha256, decisions_sha256},
  parameters: {bounds, target_total, quotas, max_share_per_category, category_share_cap, group_caps,
               min_quality, ranking_weights, order, phases, reason_priority},
  totals: {input, eligible, ineligible, excluded_by_decision, not_relevant, candidates,
           ambiguous_blocked, removed_by_food_cap, selected, target_reached},
  by_category: [ {category, input, eligible, not_relevant, excluded_by_decision, candidates,
                  ambiguous_blocked, available, selected, removed_by_food_cap, min, target, max,
                  status: "ok" | "below_min" | "below_target" | "capped"} ],
  groups: {food: {categories, selected, share, cap, max_share}},
  tourism_relevance: {primary, secondary, service, not_relevant},
  impossible_quotas: [ {category, min, selected, candidates_available, reason} ],
  unmet_targets: [ {category, target, selected, candidates_available, reason} ],
  alerts: ["below_min_total" | "food_cap_below_min"],
  components: [ {component_id, members, candidates, representatives, blocked: [ {place_id, kept} ], separated} ],
  exclusions: {ineligible, by_decision, not_relevant, removed_by_food_cap: [ {place_id, category, reason, reasons[], component_id} ],
               ambiguous_blocked: [ {place_id, component_id, kept} ]},
  rejected: [ {place_id, category, reason, reasons[], component_id} ],
  review_list: [ {place_id, category, name, reason: "secondary_relevance"} ],
  decisions: {applied: [ … ], unmatched: [ … ]},
  distributions: {all | selected: {quality, rank_score, osm_notoriety_proxy: {count, min, max, median},
                                   hours_status, cost_origin, duration_origin: {valeur: nombre}}},
  warnings: {places: {clean, values, hours: {code: nombre}},
             global: {decisions: {by_code, items: [ {code, message} ]}}} }
```

Une valeur absente compte sous `missing` dans `cost_origin` et `duration_origin`.

### Chaîne d'empreintes
Les trois fichiers sont construits dans cet ordre, chacun avec les empreintes SHA-256 des octets
exacts des précédents :

- `places_enriched.json` enregistre les empreintes des entrées E3/E4 et de la configuration ;
- `catalogue.json` enregistre celle de `places_enriched.json` ;
- `selection_report.json` enregistre celles de `places_enriched.json` et de `catalogue.json`.

Le rapport ne contient pas sa propre empreinte (un fichier ne peut pas s'inclure) : elle figure
seulement dans le résumé affiché par la commande.

Les empreintes de configuration sont calculées sur les octets lus **une seule fois** au début de
l'exécution. La configuration est rechargée depuis ces octets (copie privée) : `categories.yaml`
et `curation.yaml` doivent donner exactement la configuration utilisée par les calculs, sinon
l'exécution s'arrête ; les décisions appliquées sont celles de ces octets. Un changement sans effet
sur la configuration chargée (commentaire) est accepté et actualise l'empreinte.

### Contrôles avant publication
Rien n'est publié si l'un de ces contrôles échoue :

- identifiants de `places_enriched.json` = lieux d'entrée ; identifiants du catalogue =
  `selected_ids()`, dans l'ordre, avec rangs et phases de `SelectionResult` ;
- comptes concordants (`count`, longueur des listes, `totals.input`, `totals.selected`),
  empreintes chaînées et `run_id` identiques ;
- empreintes des entrées E3/E4 et des trois fichiers de configuration recalculées : un fichier
  modifié pendant l'exécution fait refuser la publication.

### Publication groupée
Les trois fichiers sont remplacés ensemble (`etl/enrich/publish.py`) :

1. reprise d'une publication interrompue (voir ci-dessous) ;
2. écriture des trois fichiers dans `.enriched.staging/` (écriture atomique de chaque fichier :
   fichier temporaire, `fsync`, `os.replace`), puis relecture et contrôle de leurs SHA-256 ;
3. si `enriched/` existe : renommage en `.enriched.previous/` (sauvegarde) ;
4. renommage de `.enriched.staging/` en `enriched/` ; en cas d'échec, la sauvegarde est
   restaurée ;
5. relecture des fichiers publiés ; en cas d'écart, retour à l'ancienne publication ;
6. suppression de la sauvegarde ; un échec n'est qu'un avertissement, la sauvegarde est
   supprimée à l'exécution suivante.

Ce n'est **pas une transaction atomique du système de fichiers** : chaque renommage de dossier
l'est, mais le remplacement en demande deux. `enriched/` contient l'ancien jeu complet ou le
nouveau jeu complet, jamais un mélange ; entre les étapes 3 et 4, il n'existe pas. Une seule
publication à la fois par collecte est supposée (aucun verrou).

**Reprise** (au début de chaque exécution, avant tout calcul) : sauvegarde présente sans
`enriched/` → la sauvegarde est restaurée ; sauvegarde et `enriched/` présents → la sauvegarde
n'est supprimée que si `enriched/` contient les trois fichiers, sinon arrêt ; staging restant →
supprimé. Les actions effectuées sont affichées en avertissement. Si la restauration échoue, la
sauvegarde n'est **jamais supprimée** et l'erreur donne son chemin pour une récupération manuelle.

**Montage Windows (9p/drvfs) du conteneur**, testé sur le volume réel : un dossier ne peut pas en
remplacer un autre non vide (`ENOTEMPTY`), d'où la sauvegarde intermédiaire, et un renommage est
refusé (`EACCES`) si un fichier du dossier est ouvert par un programme (éditeur, visionneuse) ;
l'erreur le signale. Les dossiers ne sont pas synchronisés (`fsync`) : après une coupure de
courant, le dernier renommage peut être perdu, et la reprise ramène à un état cohérent.

### Contenu du rapport
`by_category` liste toujours les 9 catégories, même avec 0 lieu sélectionné. Dans `parameters`,
`category_share_cap` vaut 51 et le plafond du groupe food 68 ; `order`, `phases` et
`reason_priority` décrivent l'ordre de tri, les phases et la priorité des motifs. E5.6 produit ce contenu (`SelectionResult.report_dict()`) ; E5.7 y ajoute
`format_version`, `inputs`, `tourism_relevance`, `distributions` et `warnings`.

Les compteurs `ineligible`, `not_relevant` et `excluded_by_decision` sont **distincts et peuvent se
chevaucher** : un lieu peut être à la fois non éligible, `not_relevant` et exclu par décision.
`candidates` est compté lieu par lieu (éligible, pertinent et non exclu), jamais en soustrayant
les exclusions. `decisions.applied` et `decisions.unmatched` reprennent la trace de chaque
décision : `{index, action, place_ids, reason, status, missing}`.

## Résultats de simulation
Simulation en mémoire, sans écriture, sur la collecte `20261206T121825Z`, avec exactement les
règles ci-dessus. Elle a été refaite avec l'implémentation E5.6 (`select_catalogue()`, décision
Jemaa el-Fna d'E5.5) : les chiffres ci-dessous sont ceux qu'elle produit, déterministes et sans
modification des entrées. La publication réelle d'E5.7 produit exactement ces chiffres (résultats
et validation dans `docs/data-pipeline.md`).

| Étape | Lieux |
|---|---|
| Lieux d'entrée | 823 |
| Éligibles (qualité ≥ 0,35) | **820** |
| Après décisions humaines (Jemaa el-Fna : 2 écartés) | **818** |
| Non pertinents (`access=private/no`) | 0 |
| Candidats | 818 |
| **Sélectionnés** | **170** |

Les 3 lieux non éligibles ont un nom générique et peu d'informations : `osm:node/6418186885`
« Snack La Place » (qualité 0,30), `osm:node/10005343135` « Cafe de la Place » (0,25),
`osm:node/4377968598` « Bazaar Cafe » (0,25). « Cafe Jardin » (`osm:node/12343736655`), lui aussi
générique, est éligible grâce à sa complétude (0,45 ; qualité 0,475). Les deux lieux sans nom en
alphabet latin (`osm:node/6475678439`, `osm:way/1223984851`) sont éligibles.

| Catégorie | Total | Éligibles | Candidats | Sélectionnés | Statut |
|---|---|---|---|---|---|
| museum | 28 | 28 | 28 | 24 | ok |
| religious_site | 1 | 1 | 1 | 1 | **below_min** (min 3, 1 candidat) |
| hammam_spa | 10 | 10 | 10 | 8 | ok |
| monument | 33 | 33 | 32 | 25 | ok |
| garden_park | 23 | 23 | 23 | 12 | ok |
| square_viewpoint | 10 | 10 | 10 | 8 | ok |
| souk_craft | 45 | 45 | 44 | 24 | ok |
| restaurant | 435 | 434 | 434 | 45 | ok |
| cafe | 238 | 236 | 236 | 23 | ok |
| **Total** | **823** | **820** | **818** | **170** | |

- Ajouts par phase : 75 (minimums), 80 (objectifs), 15 (complément) ; aucun retrait final.
- Restauration : 68 / 170 = 40,0 %, égal au plafond (la restauration est mieux documentée et
  remonte dans le classement). Plus grande catégorie : 45 (limite 51).
- Pertinence des lieux sélectionnés : 62 `primary`, 40 `secondary` (liste de revue), 68 `service`.
- Horaires des lieux sélectionnés : 86 `osm_parsed`, 84 `unknown`.
- Ambiguïtés : 18 groupes non résolus forment **15 composantes** ; 15 représentants (aucune
  composante sans candidat) et **17 lieux bloqués** (`ambiguous_blocked` : tous les
  non-représentants, 9 restaurants et 8 cafés). Une première simulation, par groupe et au moment
  de la sélection, en comptait 5 ; la règle validée (D4.5) les compte tous, avant les quotas.
- Motif principal des 653 lieux non retenus : `food_cap` 585, `target_reached` 46,
  `ambiguous_blocked` 17, `not_eligible` 3, `decision_excluded` 2.
- `impossible_quotas` : religious_site (1 sélectionné pour un minimum de 3, 1 candidat,
  `not_enough_candidates`) ; `unmet_targets` et `alerts` vides.
- Jemaa el-Fna apparaît une seule fois (place `way/1205420793`), avec le musée Jemaa el-Fna.
- Contrôles vérifiés : minimums réalisables atteints, maximums et part de 30 % respectés,
  plafond alimentaire respecté, au plus un représentant par composante ambiguë, tous les lieux
  sélectionnés éligibles et pertinents.

**Scénario de rareté** (vérifie que l'objectif n'est pas forcé) : seuls les lieux `primary` et
`service` sont candidats.

| Étape | Total | Touristiques | Restauration (restaurants + cafés) | Part alimentaire |
|---|---|---|---|---|
| Fin des trois phases, avant contrôle final | 139 | 71 | 68 (45 + 23) | 68 / 139 = 48,9 % |
| Retraits du contrôle final | −21 | 0 | −21 (2 restaurants, 19 cafés) | |
| Catalogue final | 118 | 71 | 47 (43 + 4) | 47 / 118 = 39,8 % |

La sélection s'arrête à 139 lieux, faute de lieux touristiques admissibles. La restauration a
atteint son plafond de 68, calculé sur l'objectif de 170. Le contrôle final retire les lieux de
restauration les moins bien classés tant que la part dépasse 40 % du total réel. Il s'arrête à
47 / 118 (47 ≤ 0,40 × 118 = 47,2), alors qu'un retrait de moins donnerait 48 / 119 = 40,3 %.
Les cafés, moins bien classés, sont retirés les premiers : cafe passe à 4 lieux, sous son minimum
de 10, ce que signale `impossible_quotas` (motif `food_cap`) avec l'alerte `food_cap_below_min`
(le plafond prime sur les minimums). `impossible_quotas` signale aussi religious_site (1/3),
hammam_spa (0/3), garden_park (4/5) et souk_craft (1/8), faute de candidats, et `target_reached`
vaut `false`. La première version de cet ADR indiquait 8 restaurants et 13 cafés retirés
(37 + 10) ; ces chiffres ne correspondent pas à la règle de retrait ci-dessus, appliquée par
l'implémentation : les totaux (139, −21, 118, 47) sont inchangés.

## Limites connues
- `osm_notoriety_proxy` mesure la documentation d'un lieu dans OSM et Wikidata, pas sa
  fréquentation. Les lieux récents ou peu cartographiés sont sous-estimés.
- Presque tous les coûts et toutes les durées sont `estimated` : OSM ne contient que 18 tags `fee`
  (`yes`/`no`) et un seul `charge` chiffré.
- 84 lieux sélectionnés sur 170 ont des horaires `unknown`. Seules les hypothèses de catégorie
  (`assumed`) sont disponibles pour eux.
- `religious_site` ne compte qu'un lieu, sous son minimum, tant que E2.1 n'est pas réalisée.
- La pertinence `secondary` repose sur la catégorie seule : un lieu mal classé dans OSM (jardin
  d'hôtel, boutique ordinaire) n'est détecté que par la revue humaine.
- Le plafond alimentaire est atteint : la part de restauration dépend de ce plafond, pas d'un
  choix éditorial.
- La complétude pénalise les lieux exacts mais peu renseignés ; c'est voulu pour le classement,
  sans effet sur l'éligibilité des lieux au nom exploitable.

## Alternatives écartées
- **Seuil fondé sur la complétude seule** : élimine le cœur touristique (0 place sur 10).
- **Pénaliser les noms non latins** : écarte des lieux valides ; l'écriture n'est pas un critère
  de fiabilité.
- **Poids de notoriété de 0,4** (configuration initiale) : la notoriété pouvait compenser un écart
  de qualité de 0,67.
- **Fusion entre catégories dans E3** : modifie une étape validée et risque de fausses fusions
  (musée Jemaa el-Fna).
- **Élargir les règles de collecte** (tout `place_of_worship`) : des centaines de mosquées de
  quartier non visitables.
- **Objectif de 220 lieux sans plafond alimentaire** : 48 % de restauration (106/220).
- **Objectif contraignant** : obligerait à retenir des lieux non éligibles ou non pertinents.
- **`access=customers` comme exclusion** : aurait écarté le palais Bahia.

## Conséquences
- Nouveau paquet `backend/etl/enrich/` et commande
  `python -m etl enrich [--run RUN_ID|latest] [--config-dir DOSSIER]`.
- `curation.yaml` est modifié (objectif 170, quotas, `group_caps.food`, poids et nom de
  `osm_notoriety_proxy`), et sa validation est renforcée.
- Nouveau fichier `etl/config/catalogue_decisions.yaml`.
- E6 : migration n° 2 (origines, horaires supposés, provenance, `source_ref`, pertinence, scores)
  et chargement à partir de `catalogue.json` uniquement.
- B1 : l'API expose les origines et ne présente jamais une estimation ou une hypothèse comme
  confirmée ; elle affiche l'attribution « © contributeurs OpenStreetMap, ODbL ».
- E2.1 (collecte ciblée) reste une étape séparée, soumise à accord.

## Critères d'acceptation
1. Les données E2, E3 et E4 sont inchangées (SHA-256 identiques avant et après).
2. `places_enriched.json` contient exactement les `place_id` d'E3 (823 sur la collecte actuelle).
3. Chaque valeur présente a une origine `osm`, `estimated`, `assumed` ou `manual` ; chaque valeur
   `missing` a une origine `null`.
4. Rien n'est inventé : aucune description, adresse, contact ou référence sans tag OSM ou ajout
   manuel sourcé ; aucun horaire `unknown` remplacé.
5. Les scores et leurs composantes sont dans [0, 1] ; qualité = 0,5 × fiabilité + 0,5 × complétude ;
   `rank_score` = 0,75 × qualité + 0,25 × `osm_notoriety_proxy`.
6. Aucun lieu n'est pénalisé pour un nom non latin.
7. `eligible` et `tourism_relevance` sont deux champs distincts, calculés selon D1 ; une décision
   humaine ne modifie pas `tourism_relevance` (l'exclusion est enregistrée à part en E5.5).
8. Sélection : total ≤ `target_total` (170, donc ≤ `max_total`) ; maximums et part de 30 %
   respectés ; restauration ≤ 40 % du total final ; uniquement des candidats ; au plus un membre
   par composante ambiguë, sauf lieux déclarés distincts par `keep_separate`.
9. L'objectif n'est jamais forcé : un total inférieur donne `target_reached = false` ; chaque
   minimum impossible figure dans `impossible_quotas` (religious_site sur la collecte actuelle) ;
   sous 100 lieux, l'alerte `below_min_total` est levée.
10. Le rapport distingue `eligible`, `excluded_by_decision`, `not_relevant` et `candidates` ; la
    somme par catégorie égale chaque total ; les 9 catégories sont présentes.
11. Chaque décision est appliquée ou listée dans `decisions.unmatched` ; Jemaa el-Fna est
    sélectionnée une seule fois.
12. Deux exécutions donnent des fichiers identiques (SHA-256).
13. `pytest` (tests existants et nouveaux), `ruff check` et `ruff format --check` passent.
14. `docs/data-pipeline.md` contient une section E5 avec les résultats réels, conformes à cet ADR.

## Découpage
Branche `feature/s3-e5-enrichissement-selection`, un commit local par sous-étape. Chemins relatifs
à `backend/`, sauf `docs/`. Validation commune : `pytest -q`, `ruff check .`,
`ruff format --check .` (dans le conteneur `api`).

| # | Objectif | Fichiers créés | Fichiers modifiés |
|---|---|---|---|
| E5.0 | Cet ADR | `docs/adr/006-enrichissement-selection.md` | — |
| E5.1 | Lire et rapprocher les sorties E3/E4 (même collecte, mêmes identifiants, erreurs claires) | `etl/enrich/__init__.py`, `etl/enrich/inputs.py`, `etl/enrich/schema.py`, `tests/unit/enrich_helpers.py`, `tests/unit/test_enrich_inputs.py` | — |
| E5.2 | Coût et durée avec provenance (D6) | `etl/enrich/values.py`, `tests/unit/test_enrich_values.py` | — |
| E5.3 | Horaires supposés au format E4, séparés des horaires réels | `etl/enrich/hours.py`, `tests/unit/test_enrich_hours.py` | — |
| E5.4 | Fiabilité, complétude, qualité, `osm_notoriety_proxy`, `tourism_relevance` | `etl/enrich/scoring.py`, `etl/enrich/relevance.py`, `tests/unit/test_enrich_scoring.py`, `tests/unit/test_enrich_relevance.py` | `etl/config/curation.yaml` (pondérations), `etl/settings.py`, `etl/cli.py` (résumé `config`), `tests/unit/test_etl_settings.py`, `tests/unit/test_etl_cli.py`, `docs/data-pipeline.md` (nom des pondérations), `docs/adr/006-enrichissement-selection.md` (statut et précisions) |
| E5.5 | Décisions humaines et groupes ambigus | `etl/config/catalogue_decisions.yaml`, `etl/enrich/decisions.py`, `tests/unit/test_enrich_decisions.py` | `docs/adr/006-enrichissement-selection.md` (D4 précisée) ; `etl/settings.py` inchangé (chargeur dédié) |
| E5.6 | Sélection (représentants, règle d'admission, phases, contrôle final, motifs, objectif plafond jamais forcé) ; étape pure, sans écriture | `etl/enrich/selection.py`, `tests/unit/test_enrich_selection.py` | `etl/config/curation.yaml` (objectif, quotas, `group_caps`), `etl/settings.py`, `tests/unit/test_etl_settings.py`, `docs/adr/006-enrichissement-selection.md` (précisions E5.6) |
| E5.7 | Construction, contrôle et publication groupée des trois fichiers, commande `enrich`, documentation | `etl/enrich/publish.py`, `etl/enrich/service.py`, `etl/enrich/command.py`, `tests/unit/test_enrich_publish.py`, `tests/unit/test_enrich_service.py`, `tests/unit/test_etl_cli_enrich.py` | `etl/cli.py` (sous-commande `enrich`, libellé de sélection de `config`), `tests/unit/test_etl_cli.py`, `docs/data-pipeline.md`, `docs/adr/006-enrichissement-selection.md` (contrat de sortie, publication) |

Aucune sous-étape ne touche `app/`, `alembic/`, `mobile/`, les données E2 à E4 ni PostgreSQL.
