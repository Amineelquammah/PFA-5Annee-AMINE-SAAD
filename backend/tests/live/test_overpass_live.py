"""Test sur un VRAI serveur Overpass : exclu par défaut, lancé manuellement.

    docker compose run --rm api pytest -m live

Une seule petite requête (zone de la place Jemaa el-Fna), avec la politique de nouvelles
tentatives et de serveur de secours de pipeline.yaml.
"""

from __future__ import annotations

import pytest

from etl.extract.overpass_client import open_overpass_client
from etl.settings import DEFAULT_CONFIG_DIR, load_etl_config

pytestmark = pytest.mark.live

JEMAA_EL_FNA_QUERY = (
    '[out:json][timeout:25][bbox:31.6245,-7.9905,31.6270,-7.9875];nwr["tourism"];out center tags;'
)


def test_small_real_query_returns_complete_result() -> None:
    settings = load_etl_config(DEFAULT_CONFIG_DIR).pipeline.overpass

    with open_overpass_client(settings) as client:
        response = client.fetch(JEMAA_EL_FNA_QUERY)

    assert response.osm_base_timestamp
    assert "remark" not in response.data
    assert response.element_count >= 1
