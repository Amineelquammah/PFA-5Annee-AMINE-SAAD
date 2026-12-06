"""Noms des lieux : nettoyage, nom affiché, clés de comparaison et similarité.

Règles (documentées dans docs/data-pipeline.md) :
- nettoyage : Unicode NFC, caractères invisibles et de contrôle supprimés, espaces regroupés,
  apostrophes et guillemets uniformisés ;
- un `name` bilingue (« Bab Agnaou باب أكناو ») est séparé en partie latine et partie arabe ;
  la partie arabe sert de nom arabe si `name:ar` est absent (l'écriture est sans ambiguïté) ;
  la partie latine n'est PAS supposée française : elle reste « partie latine de name » ;
- nom affiché, dans l'ordre : name:fr, partie latine de name, name:en, name, name:ar ;
- casse : seulement pour un nom écrit entièrement en majuscules ; sigles conservés (KFC) ;
- un nom est MANQUANT s'il n'existe aucun tag de nom, INVALIDE s'il existe mais se réduit
  à UN mot générique (« Café », « مراكش », « شارع بمراكش ») ou à moins de deux lettres ;
  un nom fait de PLUSIEURS mots génériques (« Bazaar Cafe ») est conservé avec un avertissement.
La valeur brute est toujours conservée : rien n'est inventé, seulement transformé et tracé.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher
from types import MappingProxyType
from typing import Any

from etl.transform.provenance import FieldStatus

NAME_TAGS = ("name", "name:fr", "name:en", "name:ar")
LATIN_PART = "name(latin)"
ARABIC_PART = "name(ar)"

_QUOTES = str.maketrans(
    {
        "’": "'",
        "‘": "'",
        "‛": "'",
        "ʼ": "'",
        "`": "'",
        "´": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "«": '"',
        "»": '"',
    }  # fmt: skip
)
_SEPARATORS = " -–—|/\\,:;·•()[]{}"
_WORD = re.compile(r"[^\W\d_]+")
_ARABIC_DIACRITICS = re.compile(r"[ً-ٰٟـ]")  # tashkeel, alef suscrit, tatweel
_ARABIC_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي",
                                 "ؤ": "و", "ئ": "ي"})  # fmt: skip
_VOWELS = set("aeiouyàâäéèêëîïôöùûüÿ")


# ---------------------------------------------------------------------------
# Écritures
# ---------------------------------------------------------------------------


def _is_arabic_char(ch: str) -> bool:
    return ch.isalpha() and unicodedata.name(ch, "").startswith("ARABIC")


def _is_latin_char(ch: str) -> bool:
    return ch.isalpha() and unicodedata.name(ch, "").startswith("LATIN")


def has_arabic(text: str) -> bool:
    return any(_is_arabic_char(ch) for ch in text)


def has_latin(text: str) -> bool:
    return any(_is_latin_char(ch) for ch in text)


def letter_count(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha())


# ---------------------------------------------------------------------------
# Nettoyage
# ---------------------------------------------------------------------------


def clean_text(value: str) -> str:
    """NFC, invisibles supprimés, contrôles et blancs → un espace, apostrophes uniformisées."""
    text = unicodedata.normalize("NFC", value)
    chars = []
    for ch in text:
        category = unicodedata.category(ch)
        if category == "Cf":  # invisibles : espaces de largeur nulle, marques de direction, BOM
            continue
        chars.append(" " if category == "Cc" or ch.isspace() else ch)
    return " ".join("".join(chars).translate(_QUOTES).split())


def _strip_separators(text: str) -> str:
    return text.strip(_SEPARATORS)


def split_scripts(text: str) -> tuple[str, str] | None:
    """Sépare « Bab Agnaou باب أكناو » en ("Bab Agnaou", "باب أكناو") ; None si non bilingue."""
    tokens = text.split()
    arabic = [t for t in tokens if has_arabic(t)]
    other = [t for t in tokens if not has_arabic(t)]
    if not arabic or not any(has_latin(t) for t in other):
        return None
    latin_part = _strip_separators(" ".join(other))
    arabic_part = _strip_separators(" ".join(arabic))
    if not latin_part or not arabic_part:
        return None
    return latin_part, arabic_part


_SMALL_WORDS = frozenset(
    {
        "de",
        "du",
        "des",
        "la",
        "le",
        "les",
        "et",
        "au",
        "aux",
        "en",
        "l",
        "d",
        "a",
        "à",
        "the",
        "of",
        "and",
    }  # fmt: skip
)


def fix_case(text: str) -> str:
    """Met en casse titre un nom écrit ENTIÈREMENT en majuscules ; sinon le renvoie inchangé.

    Mots de 4 lettres ou plus : casse titre. Mots de 3 lettres : casse titre s'ils contiennent
    une voyelle (« SPA » → « Spa »), sinon conservés comme sigles (« KFC »). Petits mots
    (de, la, the…) en minuscules, sauf en tête.
    """
    if not has_latin(text) or any(ch.islower() for ch in text):
        return text

    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        lower = word.lower()
        if lower in _SMALL_WORDS:
            return word.capitalize() if match.start() == 0 else lower
        if len(word) >= 4 or (len(word) == 3 and _VOWELS & set(lower)):
            return word.capitalize()
        return word

    return _WORD.sub(replace, text)


# ---------------------------------------------------------------------------
# Clés de comparaison
# ---------------------------------------------------------------------------


def normalize_arabic(text: str) -> str:
    return _ARABIC_DIACRITICS.sub("", text).translate(_ARABIC_LETTERS)


def match_key(text: str) -> str:
    """Clé de comparaison (jamais affichée) : minuscules, sans accents ni ponctuation."""
    key = normalize_arabic(clean_text(text).casefold()).replace("œ", "oe").replace("æ", "ae")
    key = unicodedata.normalize("NFKD", key)
    key = "".join(ch for ch in key if not unicodedata.combining(ch))
    key = re.sub(r"[\W_]+", " ", key)
    return " ".join(key.split())


def _keys(words: Iterable[str]) -> frozenset[str]:
    return frozenset(match_key(word) for word in words)


# Mots qui, SEULS, ne nomment pas un lieu précis (formes naturelles, normalisées au chargement).
CATEGORY_WORDS = _keys([
    "café", "coffee", "coffee shop", "restaurant", "resto", "snack", "fast food", "pizzeria",
    "bar", "salon de thé", "tea room", "pâtisserie", "boulangerie", "glacier",
    "mosquée", "mosque", "jardin", "garden", "parc", "park", "musée", "museum", "galerie",
    "gallery", "hammam", "spa", "monument", "place", "square", "souk", "market", "marché",
    "bazar", "bazaar", "boutique", "shop", "magasin", "artisanat", "riad", "médina", "palais",
    "palace", "fontaine", "fountain", "belvédère", "viewpoint",
    "مقهى", "مطعم", "مسجد", "جامع", "حديقة", "حمام", "متحف", "سوق", "ساحة", "رياض", "قصر",
    "بازار", "مخبزة",
])  # fmt: skip
CITY_WORDS = _keys(["marrakech", "marrakesh", "marrakch", "marrakesch", "مراكش"])
STREET_WORDS = _keys([
    "rue", "avenue", "av", "boulevard", "bd", "derb", "impasse", "route", "street", "road",
    "شارع", "زنقة", "درب", "طريق",
])  # fmt: skip
FILLER_WORDS = _keys(_SMALL_WORDS | {"in", "في"})
PLACEHOLDERS = _keys([
    "yes", "no", "unknown", "inconnu", "fixme", "name", "nom", "test", "none", "null",
    "sans nom", "noname",
])  # fmt: skip
_ARABIC_PREFIXES = "بلوف"  # « بمراكش » = « à Marrakech »


def _without_arabic_prefix(token: str, vocabulary: frozenset[str]) -> str:
    if len(token) > 2 and token[0] in _ARABIC_PREFIXES and token[1:] in vocabulary:
        return token[1:]
    return token


def generic_reason(key: str) -> str | None:
    """Raison pour laquelle une clé n'est pas un nom de lieu exploitable, ou None."""
    if letter_count(key) < 2:
        return "moins de deux lettres"
    tokens = [t for t in key.split() if _without_arabic_prefix(t, CITY_WORDS) not in CITY_WORDS]
    if not tokens:
        return "nom de la ville"
    if " ".join(tokens) in PLACEHOLDERS:
        return "valeur de remplissage"
    if " ".join(tokens) in CATEGORY_WORDS:
        return "mot générique de catégorie"
    if tokens[0] in STREET_WORDS and all(t in FILLER_WORDS for t in tokens[1:]):
        return "nom de voie sans précision"
    return None


def only_generic_words(key: str) -> bool:
    """Vrai si le nom n'est fait QUE de mots génériques (« Café Restaurant », « Bazaar Cafe »).

    Ce n'est pas un motif de rejet (le nom peut être celui d'un vrai établissement) : le lieu est
    conservé avec l'avertissement `generic_name`, pour la sélection (E5) ou une vérification.
    """
    tokens = key.split()
    generic = [t for t in tokens if t in CATEGORY_WORDS]
    return len(generic) >= 2 and all(t in CATEGORY_WORDS or t in FILLER_WORDS for t in tokens)


def core_key(key: str) -> str:
    """Clé sans mots génériques (« restaurant le foundouk » → « foundouk »)."""
    ignored = CATEGORY_WORDS | FILLER_WORDS | CITY_WORDS
    return " ".join(t for t in key.split() if t not in ignored)


# ---------------------------------------------------------------------------
# Similarité
# ---------------------------------------------------------------------------


def _ratio(a: str, b: str) -> float:
    direct = SequenceMatcher(None, a, b, autojunk=False).ratio()
    sorted_a, sorted_b = " ".join(sorted(a.split())), " ".join(sorted(b.split()))
    return max(direct, SequenceMatcher(None, sorted_a, sorted_b, autojunk=False).ratio())


def similarity(keys_a: Iterable[str], keys_b: Iterable[str]) -> float:
    """Meilleure similarité entre variantes de MÊME écriture (latin/latin, arabe/arabe)."""
    best = 0.0
    list_b = [k for k in keys_b if k]
    for a in keys_a:
        if not a:
            continue
        for b in list_b:
            if has_arabic(a) == has_arabic(b):
                best = max(best, _ratio(a, b))
    return best


# ---------------------------------------------------------------------------
# Nom d'un lieu
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CleanName:
    display: str
    display_source: str  # "name:fr", "name(latin)", "name:en", "name", "name:ar" ou "name(ar)"
    original: str  # valeur brute du tag d'où vient le nom affiché
    variants: Mapping[str, str]  # variantes nettoyées, par tag
    match_keys: tuple[str, ...]
    changes: tuple[str, ...]
    source: str  # "osm:node/123"

    @property
    def ar(self) -> str | None:
        return self.variants.get("name:ar") or self.variants.get(ARABIC_PART)

    @property
    def core_keys(self) -> tuple[str, ...]:
        return tuple(sorted({c for k in self.match_keys if (c := core_key(k))}))

    def to_dict(self) -> dict[str, Any]:
        return {
            "display": self.display,
            "display_source": self.display_source,
            "original": self.original,
            "variants": dict(sorted(self.variants.items())),
            "match_keys": list(self.match_keys),
            "changes": list(self.changes),
            "source": self.source,
        }


@dataclass(frozen=True)
class NameIssue:
    status: FieldStatus  # MISSING ou INVALID
    detail: str
    raw: str | None


def _display_order(variants: Mapping[str, str]) -> list[str]:
    name = variants.get("name", "")
    latin_name = LATIN_PART if LATIN_PART in variants else ("name" if has_latin(name) else None)
    order = ["name:fr", latin_name, "name:en", "name", "name:ar", ARABIC_PART]
    return list(dict.fromkeys(label for label in order if label and label in variants))


def build_name(tags: Mapping[str, str], source: str) -> CleanName | NameIssue:
    present = {tag: tags[tag] for tag in NAME_TAGS if tag in tags}
    if not present:
        return NameIssue(FieldStatus.MISSING, "aucun tag name, name:fr, name:en ni name:ar", None)

    changes: list[str] = []
    variants: dict[str, str] = {}
    for tag, raw in present.items():
        cleaned = clean_text(raw)
        if cleaned != raw and "nettoyage" not in changes:
            changes.append("nettoyage")
        if cleaned:
            variants[tag] = cleaned
    if "name" in variants and (parts := split_scripts(variants["name"])):
        variants[LATIN_PART], variants[ARABIC_PART] = parts
        changes.append("séparation latin/arabe")

    usable = {label: v for label, v in variants.items() if generic_reason(match_key(v)) is None}
    chosen = next((label for label in _display_order(variants) if label in usable), None)
    first_raw = next(iter(present.values()))
    if chosen is None:
        reasons = sorted({generic_reason(match_key(v)) or "" for v in variants.values()})
        detail = (
            "nom vide après nettoyage"
            if not variants
            else "nom inexploitable : " + ", ".join(reasons)
        )
        return NameIssue(FieldStatus.INVALID, detail, first_raw)

    display = fix_case(usable[chosen])
    if display != usable[chosen]:
        changes.append("casse")
    original_tag = "name" if chosen in (LATIN_PART, ARABIC_PART) else chosen
    return CleanName(
        display=display,
        display_source=chosen,
        original=present[original_tag],
        variants=MappingProxyType(variants),
        match_keys=tuple(sorted({match_key(v) for v in usable.values()})),
        changes=tuple(changes),
        source=source,
    )
