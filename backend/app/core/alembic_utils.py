"""Utilitaires partagés entre alembic/env.py et les tests de migration."""


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """Ignore les tables présentes en base mais absentes des modèles.

    Ce sont les tables internes de PostGIS (spatial_ref_sys, topology...) : sans ce filtre,
    l'autogénération d'Alembic proposerait de les supprimer.
    """
    return not (type_ == "table" and reflected and compare_to is None)
