"""Score hybride, contraintes, explications et texte des lieux (sans base ni modèle)."""

import numpy as np
import pytest

from app.recommendation.embeddings import validate_vectors
from app.recommendation.scoring import Candidate, Preferences, rank, visit_time
from app.recommendation.text import normalize_words, poi_text
from app.services.pricing import CostStatus


def cand(pid: int, **extra) -> Candidate:
    values = {
        "id": pid,
        "category_code": "museum",
        "category_label": "Musées",
        "cost_mad": 50.0,
        "cost_status": CostStatus.ESTIMATED,
        "duration_min": 60,
        "notoriety": 0.5,
        "quality": 0.5,
        "hours_known": False,
    }
    values.update(extra)
    return Candidate(**values)


def prefs(**extra) -> Preferences:
    values = {
        "has_interests": False,
        "categories": frozenset(),
        "budget_mad": None,
        "available_minutes": None,
        "pace": "balanced",
        "prefer_popular": True,
    }
    values.update(extra)
    return Preferences(**values)


def ids(scored) -> list[int]:
    return [s.candidate.id for s in scored]


def test_without_interests_notoriety_orders_places() -> None:
    result = rank([cand(1, notoriety=0.1), cand(2, notoriety=0.9)], prefs(), "popularity")
    assert ids(result) == [2, 1]


def test_preferred_category_is_boosted() -> None:
    candidates = [
        cand(1, notoriety=0.6),
        cand(2, category_code="cafe", category_label="Cafés", notoriety=0.5),
    ]
    result = rank(candidates, prefs(categories=frozenset({"cafe"})), "popularity")
    assert ids(result) == [2, 1]
    assert "Catégorie préférée : Cafés" in result[0].reasons
    assert not any(r.startswith("Catégorie") for r in result[1].reasons)


def test_relevance_dominates_with_interests() -> None:
    candidates = [cand(1, relevance=0.2, notoriety=1.0), cand(2, relevance=0.7, notoriety=0.0)]
    result = rank(candidates, prefs(has_interests=True), "semantic")
    assert ids(result) == [2, 1]
    assert result[0].reasons[0] == "Proche de vos centres d'intérêt (similarité 0,70)"


def test_prefer_popular_false_reduces_notoriety_weight() -> None:
    candidates = [cand(1, notoriety=1.0, quality=0.0), cand(2, notoriety=0.0, quality=0.9)]
    assert ids(rank(candidates, prefs(prefer_popular=True), "popularity")) == [1, 2]
    assert ids(rank(candidates, prefs(prefer_popular=False), "popularity")) == [2, 1]


def test_budget_excludes_too_expensive_places_and_limits_plan() -> None:
    candidates = [cand(1, cost_mad=300.0), cand(2, cost_mad=80.0), cand(3, cost_mad=80.0)]
    result = rank(candidates, prefs(budget_mad=100), "popularity")
    assert ids(result) == [2, 3]  # 300 MAD > budget : écarté
    assert [s.in_plan for s in result] == [True, False]  # 80 + 80 > 100


def test_time_constraint_uses_pace_share() -> None:
    assert visit_time(prefs(available_minutes=100, pace="relaxed")) == 60
    candidates = [cand(1, duration_min=90), cand(2, duration_min=40), cand(3, duration_min=30)]
    result = rank(candidates, prefs(available_minutes=100, pace="balanced"), "popularity")
    assert ids(result) == [2, 3]  # 90 min > 75 min de visite
    assert [s.in_plan for s in result] == [True, True]


def test_missing_values_are_handled() -> None:
    candidate = cand(
        1,
        cost_mad=None,
        cost_status=CostStatus.UNKNOWN,
        duration_min=None,
        notoriety=None,
        quality=None,
    )
    [scored] = rank([candidate], prefs(budget_mad=0, available_minutes=120), "popularity")
    assert scored.in_plan  # coût inconnu compté 0, durée inconnue comptée 60 min
    assert "Tarif non renseigné" in scored.reasons


def test_no_eligible_place_gives_empty_result() -> None:
    assert rank([cand(1, cost_mad=500.0)], prefs(budget_mad=10), "popularity") == []


def test_plan_without_limits_is_capped() -> None:
    result = rank([cand(i) for i in range(1, 13)], prefs(), "popularity")
    assert sum(s.in_plan for s in result) == 8


@pytest.mark.parametrize(
    ("status", "cost", "reason"),
    [
        (CostStatus.FREE, 0.0, "Accès gratuit"),
        (CostStatus.PAID, 100.0, "Tarif : 100 MAD"),
        (CostStatus.ESTIMATED, 50.0, "Tarif estimé : environ 50 MAD"),
        (CostStatus.PAID_UNKNOWN, None, "Payant : tarif non renseigné"),
        (CostStatus.UNKNOWN, None, "Tarif non renseigné"),
    ],
)
def test_price_reason_follows_status(status, cost, reason) -> None:
    [scored] = rank([cand(1, cost_mad=cost, cost_status=status)], prefs(), "popularity")
    assert reason in scored.reasons
    assert any("gratuit" in r for r in scored.reasons) is (status is CostStatus.FREE)


def test_declared_paid_place_is_excluded_only_by_a_null_budget() -> None:
    paid = cand(1, cost_mad=None, cost_status=CostStatus.PAID_UNKNOWN)
    assert rank([paid], prefs(budget_mad=0), "popularity") == []
    assert ids(rank([paid], prefs(budget_mad=10), "popularity")) == [1]


def test_reasons_mark_hours_and_notoriety() -> None:
    [scored] = rank([cand(1, hours_known=True)], prefs(), "popularity")
    assert "Horaires d'ouverture connus (OpenStreetMap)" in scored.reasons
    assert "Lieu très documenté (Wikipédia, Wikidata)" in scored.reasons


def test_poi_text_is_deterministic_and_translates_tags() -> None:
    kwargs = {
        "name": "Dar Cherifa",
        "category_fr": "Cafés",
        "category_en": "Cafes",
        "tags": {"amenity": "cafe", "cuisine": "moroccan;coffee_shop", "outdoor_seating": "yes"},
        "description": "Riad littéraire",
        "name_variants": {"name:ar": "دار الشريفة", "name": "Dar Cherifa"},
    }
    text = poi_text(**kwargs)
    assert text == poi_text(**kwargs)
    assert text.startswith("Dar Cherifa / دار الشريفة. Cafés (Cafes). café")
    assert "cuisine marocaine traditionnelle tajine couscous" in text
    assert "outdoor seating" in text
    assert text.endswith("Riad littéraire")


def test_normalize_words_strips_accents_case_and_plural() -> None:
    assert normalize_words("Jardins, MUSÉES et art") == {"jardin", "musee", "art"}


@pytest.mark.parametrize(
    "vectors",
    [np.zeros((2, 10)), np.full((2, 384), np.nan), np.ones((2, 384))],
)
def test_invalid_vectors_are_refused(vectors) -> None:
    with pytest.raises(ValueError):
        validate_vectors(vectors.astype(np.float32), 2)
