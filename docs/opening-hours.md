# Horaires d'ouverture (étape E4)

Ce document décrit comment les valeurs OSM `opening_hours` sont interprétées : formats pris en
charge, corrections, sémantique ouvert / fermé / inconnu, structure produite et limites.
Code : `backend/app/domain/opening_hours/` (logique réutilisable par l'API) et
`backend/etl/hours/` (étape du pipeline). Choix de la bibliothèque : [ADR 005](adr/005-interpretation-horaires.md).

## Principes

1. **Rien n'est inventé.** Un horaire absent reste `unknown`, un horaire non interprétable reste
   `osm_unparsed`. Les horaires de repli de `categories.yaml` ne sont **pas** appliqués en E4.
2. **Inconnu ne veut jamais dire fermé.** L'évaluation renvoie `CLOSED` seulement si l'expression
   OSM l'établit. En cas de doute, elle renvoie `UNKNOWN`.
3. **La valeur OSM brute est toujours conservée** (`raw`). Toute correction est nommée et tracée
   (nom, avant, après), et elle est idempotente.
4. **`osm_parsed` signifie « interprété », pas « vérifié ».** `verified` est réservé à une
   vérification manuelle future.
5. **Reproductibilité.** La grille hebdomadaire est calculée à partir d'une date tirée des données
   (`osm_data_as_of`), jamais de l'horloge. Même entrée, mêmes octets en sortie.

## Statuts

| `parse_status` | Sens | `hours_status` |
|---|---|---|
| `parsed` | expression valide, comprise telle quelle | `osm_parsed` |
| `parsed_with_corrections` | comprise après une ou plusieurs corrections tracées | `osm_parsed` |
| `uninterpretable` | syntaxe acceptée, mais son sens littéral inventerait des horaires | `osm_unparsed` |
| `invalid_syntax` | refusée par la bibliothèque (ou valeur vide) | `osm_unparsed` |
| `missing` | aucun tag `opening_hours` | `unknown` |

Seuls `osm_parsed` (et plus tard `verified`) sont évalués. Pour les autres, l'évaluation renvoie
toujours `UNKNOWN` (raison `not_interpreted`).

## Formats pris en charge

Interprétation par `opening-hours-py` 2.1.6, qui suit la
[spécification OSM](https://wiki.openstreetmap.org/wiki/Key:opening_hours/specification).
Exemples tirés des données réelles :

| Format | Exemple réel | Remarque |
|---|---|---|
| Jours et plage | `Tu-Su 10:00-17:30` | |
| Sans jours (tous les jours) | `08:00-22:00` | |
| Plages de jours qui font le tour de la semaine | `Th-Tu 10:00-18:00`, `Su-Sa 08:00-22:00` | |
| Listes de jours | `Mo-Th,Sa-Su 11:30-01:30` | |
| Jour fermé | `Th-Tu 10:00-18:00; We off` | |
| Plusieurs plages (pauses) | `Mo-Su 12:00-16:30, 18:30-21:00` | `split_shift` dans le rapport |
| Pause de la prière du vendredi | `Fr 11:30-12:10,13:05-01:30` | |
| Passage de minuit | `Mo-Su 11:00-02:00`, `Mo-Su 10:00-06:00` | avertissement `overnight` |
| Fin à minuit | `Mo-Su 10:00-00:00`, `Mo-Su 12:00-24:00` | fermé à minuit, pas de passage au lendemain |
| Heure étendue | `11:00-26:00` | ouvert jusqu'à 02:00 le lendemain |
| Espaces autour du tiret | `17:00 - 02:00` | accepté tel quel, sans correction |
| 24 h/24 | `24/7` | `is_24_7` |
| Toujours fermé | `24/7 closed` | `always_closed` ; E5 décidera quoi en faire |
| Saisons (mois) | `Oct-Apr: 08:00-17:30; May-Sep: 08:00-18:00` | `seasonal`, `weekly` vaut None |
| Lever et coucher du soleil | `sunrise-sunset` | `sun_events`, calculé avec les coordonnées du lieu |
| Commentaire | `Mo-Su 08:00-20:00 "Ramadan 09:00-17:00"` | conservé, **non interprété** |

Les jours fériés (`PH`) sont pris en charge par la bibliothèque (calendrier `MA`), mais aucune
valeur réelle ne les utilise.

## Corrections (validées en revue E4)

Une correction n'est appliquée que si l'intention du contributeur est claire **et** que la lecture
stricte de la spécification lui ferait dire autre chose.

| Correction | Avant, puis après | Lecture stricte évitée | Valeurs réelles |
|---|---|---|---|
| `weekday_list_spaces` | `Mo, Tu, Th-Su 12:00-16:00` → `Mo,Tu,Th-Su 12:00-16:00` | `, ` sépare des **règles** : `Mo` seul signifie « lundi 24 h/24 » | 3 |
| `detached_comment` | `Mo-Su 08:00-20:00; "Ramadan 09:00-17:00"` → `Mo-Su 08:00-20:00 "Ramadan 09:00-17:00"` | la règle « commentaire seul » rend le lieu ouvert 24 h/24 | 1 |
| `selectorless_rules_joined` | `12:00-15:00;19:30-23:00` → `12:00-15:00,19:30-23:00` | la seconde règle remplace la première : le service du midi est perdu | 3 |
| `open_end_unknown` | `17:00+` → `17:00+ unknown` | la bibliothèque fermerait à minuit, une heure de fermeture inventée | 3 |

Conditions d'application :
- `weekday_list_spaces` : seulement les espaces situés **entre deux noms de jour**. Les virgules
  entre plages horaires et les commentaires ne sont pas touchés.
- `detached_comment` : seulement un commentaire seul qui suit une règle sans commentaire. Un
  commentaire en tête ou isolé rend l'expression `uninterpretable`.
- `selectorless_rules_joined` : seulement si **toutes** les règles sont de simples plages horaires
  (sans jour, mois, modificateur, commentaire, `+` ni soleil), dans l'ordre chronologique et sans
  chevauchement.
- `open_end_unknown` : seulement si la règle n'a pas déjà un modificateur. Une fin ouverte avec
  `off`, `closed` ou `open` rend l'expression `uninterpretable`.

## Sémantique ouvert / fermé / inconnu

### Fin ouverte (`17:00+`)

- Avant l'heure d'ouverture : `CLOSED` si la séance précédente s'est terminée à une heure connue.
- À partir de l'heure d'ouverture : `UNKNOWN`.
- L'incertitude **se propage au-delà de minuit** jusqu'à la prochaine ouverture **connue**
  (raison `open_end`). Une fermeture inconnue n'est jamais transformée en fermeture à minuit.

| Expression | Instant | État |
|---|---|---|
| `17:00+` (tous les jours) | tout instant après la première ouverture | `UNKNOWN` |
| `Sa 20:00+` | dimanche 04:00 | `UNKNOWN` |
| `Mo-Fr 10:00-18:00; Sa 20:00+` | lundi 09:59 | `UNKNOWN` (séance de samedi à l'heure de fin inconnue) |
| `Mo-Fr 10:00-18:00; Sa 20:00+` | lundi 18:00, samedi 19:00 | `CLOSED` (après une fermeture connue) |
| `Fr 20:00+; Sa 10:00-14:00` | samedi 09:00, puis 15:00 | `UNKNOWN`, puis `CLOSED` |

### Plage qui passe minuit, coupée par une autre règle

Constat sur la bibliothèque : dès qu'une **autre** règle désigne le lendemain, la partie après
minuit de la séance de la veille est supprimée, quel que soit l'ordre des règles. La spécification
est ambiguë sur ce point, et l'intention du contributeur est très probablement « ouvert ».
Cette fenêtre est donc `UNKNOWN` (raison `overnight_override`, avertissement
`overnight_uncertain`).

| Valeur réelle | Fenêtre `UNKNOWN` (la bibliothèque disait `CLOSED`) |
|---|---|
| `Su-Fr 09:00-03:00; Sa 09:00-03:30` | samedi 00:00-03:00, dimanche 00:00-03:30 |
| `Mo-Sa 20:00-03:00; Su 20:00-00:00` | dimanche 00:00-03:00 |
| `Mo-Th,Sa-Su 11:30-01:30; Fr 11:30-12:10,13:05-01:30` | vendredi 00:00-01:30, samedi 00:00-01:30 |

### Visite d'une durée donnée (optimiseur)

`Schedule.open_throughout(début, fin)` renvoie :
- `OPEN` si le lieu est ouvert sur toute la fenêtre ;
- `CLOSED` s'il est **certainement** fermé à un moment de la fenêtre ;
- `UNKNOWN` sinon.

### Fuseau horaire

Les heures sont locales, dans le fuseau `Africa/Casablanca`, qui gère le passage de UTC+1 à UTC+0
pendant le Ramadan. Une date sans fuseau est lue comme une heure locale de Marrakech.

## Structure produite (`places_hours.json`)

Un enregistrement par lieu, indexé par `place_id`. Le champ `opening_hours` contient :

| Champ | Contenu |
|---|---|
| `raw` | valeur OSM d'origine (None si absente) |
| `evaluated` | expression réellement évaluée (après corrections) |
| `normalized` | forme normalisée par la bibliothèque |
| `parse_status`, `hours_status`, `reasons` | classement et motifs |
| `corrections` | `[{name, before, after}]` |
| `warnings` | `open_end`, `always_closed`, `comment`, `sun_events`, `seasonal`, `overnight`, `overnight_uncertain` |
| `comments` | commentaires OSM, non interprétés |
| `library_warnings` | avertissements de la bibliothèque |
| `weekly` | plages par jour (`mo` … `su`), `{start, end, state}` en heure locale ; None si l'horaire varie dans l'année |
| `weekly_variable`, `is_24_7`, `always_closed`, `open_end`, `split_shift`, `timezone` | indicateurs |

Une séance qui passe minuit apparaît en deux morceaux dans `weekly` : `11:30-24:00` le jour même,
`00:00-01:30` le lendemain. `state` vaut `open` ou `unknown`. Les plages fermées ne sont pas listées.

La grille hebdomadaire est calculée sur 4 semaines de référence, une par saison, à partir de la
date des données. Une semaine qui contient un changement d'heure est remplacée par la suivante.
Si les 4 semaines diffèrent, `weekly` vaut None : l'évaluation à une date précise reste exacte.

`source_attribute` recopie l'attribut E3 tel quel : tag, statut, provenance, valeurs alternatives.

Utilisation prévue par l'API :

```python
from app.domain.opening_hours import Schedule, opening_state

state = opening_state(record["opening_hours"], moment, coords=(lat, lon))
```

## Limites connues

- **Ramadan** : les horaires du Ramadan sont seulement dans un commentaire, qui n'est pas
  interprété. Le changement d'heure, lui, est géré.
- **Jours fériés** : la bibliothèque utilise le calendrier `MA`, que nous n'avons pas vérifié pour
  les fêtes religieuses (dates lunaires). Aucune valeur réelle n'utilise `PH`.
- **Fin ouverte** : l'heure de fermeture reste inconnue. Un `17:00+` quotidien n'est jamais
  `CLOSED` après sa première ouverture, ce qui est volontairement prudent. La recherche d'une
  ouverture à fin ouverte antérieure se limite à 366 jours en arrière.
- **Suite de la veille d'un jour `off`** : `Mo-Su 20:00-02:00; Fr off` donne samedi 00:00-02:00
  `OPEN` (suite d'une séance du vendredi qui n'a pas lieu). Ce `OPEN` optimiste n'est pas corrigé :
  il est absent des données réelles et la règle validée ne porte que sur les `CLOSED` incertains.
- **Fraîcheur** : un horaire OSM peut être périmé ; `osm_parsed` ne garantit pas son exactitude.
- **Couverture** : 674 lieux sur 823 n'ont pas d'horaires (`unknown`). Les horaires de repli des
  catégories ne seront utilisés qu'en aval, comme contrainte souple et toujours signalés comme
  supposés.
- **Séparateur `,` entre règles** (règle additionnelle) : la détection des suites de la veille
  coupées ne porte que sur les règles séparées par `;`. Aucun cas dans les données réelles.
