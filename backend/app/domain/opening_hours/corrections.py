"""Corrections tolérantes d'expressions `opening_hours` OSM.

Une correction n'est appliquée que si l'intention du contributeur est CLAIRE et que la lecture
stricte de la spécification OSM lui ferait dire autre chose (souvent : « ouvert 24 h/24 »).
Chaque correction est :
- nommée et tracée (nom, valeur avant, valeur après) ;
- idempotente : l'appliquer à son propre résultat ne change plus rien ;
- réversible : la valeur OSM brute est toujours conservée à côté du résultat.

Corrections (validées en revue E4) :
- `weekday_list_spaces`       : `Mo, Tu, Th-Su 12:00-16:00` -> `Mo,Tu,Th-Su 12:00-16:00`.
  Lecture stricte : `, ` sépare des RÈGLES ; `Mo` seul signifierait « lundi 24 h/24 ».
  Seuls les espaces situés ENTRE DEUX NOMS DE JOUR sont retirés.
- `detached_comment`          : `Mo-Su 08:00-20:00; "Ramadan 09:00-17:00"`
  -> `Mo-Su 08:00-20:00 "Ramadan 09:00-17:00"`. Lecture stricte : la règle « commentaire seul »
  s'applique à toute la semaine et rend le lieu « ouvert 24 h/24 ». Le commentaire est rattaché
  à la règle précédente ; les horaires qu'il contient ne sont PAS interprétés.
- `selectorless_rules_joined` : `12:00-15:00;19:30-23:00` -> `12:00-15:00,19:30-23:00`.
  Lecture stricte : la seconde règle remplace la première (service du midi perdu). Appliquée
  seulement si TOUTES les règles sont de simples plages horaires (ni jour, ni mois, ni
  modificateur, ni commentaire), dans l'ordre chronologique et sans chevauchement.
- `open_end_unknown`          : `17:00+` -> `17:00+ unknown`. Lecture de la bibliothèque : ouvert
  jusqu'à minuit puis FERMÉ, soit une heure de fermeture devinée. Avec le modificateur
  `unknown`, l'état est inconnu dès l'heure d'ouverture ; la propagation de l'incertitude
  au-delà de minuit, jusqu'à la prochaine ouverture connue, est faite par `evaluation.Schedule`.
  Une règle à fin ouverte qui porte déjà un autre modificateur n'est pas modifiée : l'analyseur
  la classe « non interprétable ».
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

WEEKDAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
_DAY = "(?:" + "|".join(WEEKDAYS) + ")"
_WEEKDAY_LIST_SPACES = re.compile(rf"(?<=\b{_DAY}),[ \t]+(?={_DAY}\b)")
_TIME = r"(\d{1,2}):(\d{2})"
_TIME_RANGE = re.compile(rf"^{_TIME}\s*-\s*{_TIME}$")
_COMMENT_ONLY = re.compile(r'^"[^"]*"$')
OPEN_END = re.compile(r"(?:\d{2}|sunrise|sunset|dawn|dusk|\))\+")
MODIFIER = re.compile(r"\b(open|closed|off|unknown)\b")


@dataclass(frozen=True)
class Correction:
    name: str
    before: str
    after: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "before": self.before, "after": self.after}


# ---------------------------------------------------------------------------
# Découpage respectant les commentaires entre guillemets
# ---------------------------------------------------------------------------


def split_outside_quotes(expression: str, separator: str) -> list[str]:
    """Découpe sur `separator` en ignorant ceux qui sont dans un commentaire "…"."""
    parts: list[str] = []
    current: list[str] = []
    quoted = False
    for char in expression:
        if char == '"':
            quoted = not quoted
        if char == separator and not quoted:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def split_rules(expression: str) -> list[str]:
    """Règles normales (séparées par `;`), sans espaces autour."""
    return [rule.strip() for rule in split_outside_quotes(expression, ";")]


def unquoted_segments(expression: str) -> list[tuple[str, bool]]:
    """Segments successifs (texte, est_un_commentaire)."""
    segments = []
    for index, text in enumerate(expression.split('"')):
        segments.append((text, index % 2 == 1))
    return segments


def code_part(expression: str) -> str:
    """L'expression privée de ses commentaires."""
    return "".join(text for text, comment in unquoted_segments(expression) if not comment)


def is_comment_only(rule: str) -> bool:
    return bool(_COMMENT_ONLY.match(rule.strip()))


# ---------------------------------------------------------------------------
# Corrections : chacune renvoie la nouvelle expression, ou None si elle ne s'applique pas
# ---------------------------------------------------------------------------


def weekday_list_spaces(expression: str) -> str | None:
    rebuilt = []
    for text, comment in unquoted_segments(expression):
        rebuilt.append(text if comment else _WEEKDAY_LIST_SPACES.sub(",", text))
    result = '"'.join(rebuilt)
    return result if result != expression else None


def detached_comment(expression: str) -> str | None:
    rules = split_rules(expression)
    if len(rules) < 2:
        return None
    merged: list[str] = []
    changed = False
    for rule in rules:
        previous = merged[-1] if merged else None
        if (
            is_comment_only(rule)
            and previous is not None
            and previous  # règle précédente non vide
            and '"' not in previous  # elle n'a pas déjà son propre commentaire
        ):
            merged[-1] = f"{previous} {rule}"
            changed = True
        else:
            merged.append(rule)
    return "; ".join(merged) if changed else None


def _minutes(hours: str, minutes: str) -> int:
    return int(hours) * 60 + int(minutes)


def selectorless_rules_joined(expression: str) -> str | None:
    rules = split_rules(expression)
    if len(rules) < 2:
        return None
    ranges: list[tuple[int, int]] = []
    texts: list[str] = []
    for rule in rules:
        for item in rule.split(","):
            match = _TIME_RANGE.match(item.strip())
            if match is None:
                return None  # sélecteur, modificateur, commentaire, `+`, soleil… : on s'abstient
            start = _minutes(match[1], match[2])
            end = _minutes(match[3], match[4])
            if end <= start:
                end += 24 * 60  # plage qui passe minuit
            ranges.append((start, end))
            texts.append(item.strip())
    for (_, previous_end), (start, _) in zip(ranges, ranges[1:], strict=False):
        if start < previous_end:
            return None  # désordre ou chevauchement : intention incertaine
    if ranges[-1][1] > 24 * 60 and len(ranges) > 1 and ranges[0][0] < ranges[-1][1] - 24 * 60:
        return None  # la dernière plage déborde sur la première du lendemain
    return ",".join(texts)


def open_end_unknown(expression: str) -> str | None:
    rules = split_rules(expression)
    changed = False
    for index, rule in enumerate(rules):
        code = code_part(rule)
        if OPEN_END.search(code) is None or MODIFIER.search(code) is not None:
            continue  # pas de fin ouverte, ou modificateur déjà présent (dont `unknown`)
        quote = rule.find('"')
        if quote == -1:
            rules[index] = f"{rule} unknown"
        else:
            rules[index] = f"{rule[:quote].rstrip()} unknown {rule[quote:]}"
        changed = True
    return "; ".join(rules) if changed else None


CORRECTIONS: tuple[tuple[str, Callable[[str], str | None]], ...] = (
    ("weekday_list_spaces", weekday_list_spaces),
    ("detached_comment", detached_comment),
    ("selectorless_rules_joined", selectorless_rules_joined),
    ("open_end_unknown", open_end_unknown),
)
CORRECTION_NAMES = tuple(name for name, _ in CORRECTIONS)


def apply_corrections(expression: str) -> tuple[str, tuple[Correction, ...]]:
    """Applique les corrections dans l'ordre ; renvoie l'expression et la trace."""
    applied: list[Correction] = []
    for name, correct in CORRECTIONS:
        result = correct(expression)
        if result is not None and result != expression:
            applied.append(Correction(name, expression, result))
            expression = result
    return expression, tuple(applied)
