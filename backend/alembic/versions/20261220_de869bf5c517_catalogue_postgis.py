"""catalogue postgis : place_id, scores, sélection, provenance, catalogue_loads (E6.1)

Migration n° 2 (ADR 007). Écrite à la main ; sa cohérence avec les modèles est vérifiée par
deux tests de tests/integration/test_migrations.py :
- compare_metadata (Alembic) : tables, colonnes, types, nullabilité, index, clés étrangères et
  contraintes d'unicité. Il ne compare NI les expressions des CHECK, NI les défauts serveur, NI
  le caractère différé (DEFERRABLE / INITIALLY DEFERRED) des contraintes ;
- test_migrated_schema_matches_models_ddl : compare, via pg_catalog, le schéma migré avec un
  schéma créé par Base.metadata.create_all (définitions complètes des contraintes, CHECK et
  caractère différé compris, types, nullabilité, défauts serveur et définitions des index).

Garde-fous (ADR 007, section 5) : la montée et la descente sont refusées si la table pois
contient au moins une ligne. La montée ajoute des colonnes NOT NULL sans défaut et change le type
de data_quality et d'address ; la descente détruirait les adresses (JSONB -> VARCHAR) et les
colonnes ajoutées. Sur une table vide, aucune donnée n'est convertie ni perdue.

Les CHECK des énumérations (VARCHAR + CHECK, ADR 004) sont créés explicitement, avec les noms et
les expressions que produit str_enum.

Revision ID: de869bf5c517
Revises: 77e63fbd415c
Create Date: 2026-12-20 18:50:02.800093
"""
from collections.abc import Sequence

import geoalchemy2  # noqa: F401  (types géographiques référencés par les migrations)
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'de869bf5c517'
down_revision: str | None = '77e63fbd415c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Énumérations ajoutées : (colonne, nom de l'énumération, valeurs). Le nom donne celui du CHECK
# (ck_pois_<nom>), comme pour les énumérations du schéma initial.
ENUM_COLUMNS = (
    ('coord_precision', 'coord_precision', ('exact', 'approx_center')),
    ('cost_origin', 'cost_origin', ('osm', 'estimated', 'assumed', 'manual')),
    ('duration_origin', 'duration_origin', ('osm', 'estimated', 'assumed', 'manual')),
    ('tourism_relevance', 'tourism_relevance', ('primary', 'secondary', 'service', 'not_relevant')),
    ('phase', 'selection_phase', ('minimum', 'target', 'fill')),
)

CHECKS = (
    ('place_id_osm', "source <> 'osm' OR place_id = 'osm:' || osm_type || '/' || osm_id"),
    ('rank_score_range', 'rank_score BETWEEN 0 AND 1'),
    ('osm_notoriety_proxy_range', 'osm_notoriety_proxy BETWEEN 0 AND 1'),
    ('cost_origin_consistency', '(cost_origin IS NULL) = (estimated_cost_mad IS NULL)'),
    ('duration_origin_consistency', '(duration_origin IS NULL) = (visit_duration_min IS NULL)'),
    ('rank_positive', 'rank > 0'),
    ('rank_in_category_positive', 'rank_in_category > 0'),
    (
        'selection_state',
        '(is_active AND rank IS NOT NULL AND rank_in_category IS NOT NULL AND phase IS NOT NULL) '
        'OR (NOT is_active AND rank IS NULL AND rank_in_category IS NULL AND phase IS NULL)',
    ),
)

# Colonnes ajoutées à pois, dans l'ordre d'ajout (supprimées dans l'ordre inverse).
NEW_POI_COLUMNS = (
    'place_id',
    'coord_precision',
    'assumed_opening_hours',
    'cost_origin',
    'duration_origin',
    'rank_score',
    'osm_notoriety_proxy',
    'tourism_relevance',
    'rank',
    'rank_in_category',
    'phase',
    'enriched',
    'catalogue_load_id',
)


def _refuse_if_pois_not_empty(direction: str) -> None:
    """Verrouille pois puis refuse l'opération si la table contient au moins une ligne.

    Le verrou empêche une insertion entre le contrôle et les modifications de schéma. Un bloc
    DO fonctionne aussi en mode hors ligne (alembic --sql).

    Le message est construit par concaténation, sans aucun caractère « % » : en mode --sql,
    Alembic double les « % » du texte (%%), ce qui rendait les paramètres de RAISE invalides
    (« too many parameters specified for RAISE »).
    """
    op.execute('LOCK TABLE pois IN ACCESS EXCLUSIVE MODE')
    op.execute(
        f"""
        DO $$
        DECLARE remaining bigint;
        BEGIN
            SELECT count(*) INTO remaining FROM pois;
            IF remaining > 0 THEN
                RAISE EXCEPTION USING MESSAGE =
                    'Migration de869bf5c517 ({direction}) refusée : la table pois contient '
                    || remaining || ' ligne(s). '
                    || 'Videz pois volontairement avant de relancer (ADR 007, section 5).';
            END IF;
        END $$
        """
    )


def _set_data_quality_type(new_type: sa.types.TypeEngine, old_type: sa.types.TypeEngine,
                            using: str) -> None:
    """Change le type de data_quality en recréant son CHECK et son défaut dans le nouveau type.

    Sans cela, PostgreSQL garderait un CHECK et un défaut exprimés dans l'ancien type
    (comparaison en double precision, défaut '0'::real).
    """
    op.drop_constraint(op.f('ck_pois_data_quality_range'), 'pois', type_='check')
    op.alter_column('pois', 'data_quality', server_default=None,
               existing_type=old_type, existing_nullable=False)
    op.alter_column('pois', 'data_quality',
               existing_type=old_type,
               type_=new_type,
               existing_nullable=False,
               postgresql_using=using)
    op.alter_column('pois', 'data_quality', server_default='0',
               existing_type=new_type, existing_nullable=False)
    op.create_check_constraint(op.f('ck_pois_data_quality_range'), 'pois',
               'data_quality BETWEEN 0 AND 1')


def upgrade() -> None:
    _refuse_if_pois_not_empty('montée')

    op.create_table('catalogue_loads',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.String(length=16), nullable=False),
    sa.Column('catalogue_sha256', sa.CHAR(length=64), nullable=False),
    sa.Column('enriched_sha256', sa.CHAR(length=64), nullable=False),
    sa.Column('curation_sha256', sa.CHAR(length=64), nullable=False),
    sa.Column('categories_sha256', sa.CHAR(length=64), nullable=False),
    sa.Column('decisions_sha256', sa.CHAR(length=64), nullable=True),
    sa.Column('places_count', sa.Integer(), nullable=False),
    sa.Column('inserted', sa.Integer(), server_default='0', nullable=False),
    sa.Column('updated', sa.Integer(), server_default='0', nullable=False),
    sa.Column('reactivated', sa.Integer(), server_default='0', nullable=False),
    sa.Column('deactivated', sa.Integer(), server_default='0', nullable=False),
    sa.Column('loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_catalogue_loads'))
    )

    # Table vide (garde-fou) : aucune donnée à convertir.
    _set_data_quality_type(sa.Numeric(precision=7, scale=6), sa.REAL(),
                           'data_quality::numeric(7,6)')
    op.alter_column('pois', 'address',
               existing_type=sa.String(length=500),
               type_=postgresql.JSONB(astext_type=sa.Text()),
               existing_nullable=True,
               postgresql_using='NULL::jsonb')

    op.add_column('pois', sa.Column('place_id', sa.String(length=40), nullable=False))
    op.add_column('pois', sa.Column('coord_precision', sa.String(length=20), nullable=False))
    op.add_column('pois', sa.Column('assumed_opening_hours', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('pois', sa.Column('cost_origin', sa.String(length=20), nullable=True))
    op.add_column('pois', sa.Column('duration_origin', sa.String(length=20), nullable=True))
    op.add_column('pois', sa.Column('rank_score', sa.Numeric(precision=7, scale=6), nullable=True))
    op.add_column('pois', sa.Column('osm_notoriety_proxy', sa.Numeric(precision=7, scale=6), nullable=True))
    op.add_column('pois', sa.Column('tourism_relevance', sa.String(length=20), nullable=True))
    op.add_column('pois', sa.Column('rank', sa.Integer(), nullable=True))
    op.add_column('pois', sa.Column('rank_in_category', sa.Integer(), nullable=True))
    op.add_column('pois', sa.Column('phase', sa.String(length=20), nullable=True))
    op.add_column('pois', sa.Column('enriched', postgresql.JSONB(astext_type=sa.Text()), nullable=False))
    op.add_column('pois', sa.Column('catalogue_load_id', sa.Integer(), nullable=True))

    for column, enum_name, values in ENUM_COLUMNS:
        allowed = ', '.join(f"'{value}'" for value in values)
        op.create_check_constraint(op.f(f'ck_pois_{enum_name}'), 'pois', f'{column} IN ({allowed})')
    for name, condition in CHECKS:
        op.create_check_constraint(op.f(f'ck_pois_{name}'), 'pois', condition)

    # place_id : NON différée (arbitre de l'UPSERT) ; rank : différée, vérifiée au COMMIT (D4).
    op.create_unique_constraint('uq_pois_place_id', 'pois', ['place_id'])
    op.create_unique_constraint('uq_pois_rank', 'pois', ['rank'], deferrable=True, initially='DEFERRED')
    op.create_foreign_key(op.f('fk_pois_catalogue_load_id_catalogue_loads'), 'pois', 'catalogue_loads', ['catalogue_load_id'], ['id'], ondelete='RESTRICT')
    op.create_index('ix_pois_category_id_is_active', 'pois', ['category_id', 'is_active'], unique=False)


def downgrade() -> None:
    _refuse_if_pois_not_empty('descente')

    op.drop_index('ix_pois_category_id_is_active', table_name='pois')
    op.drop_constraint(op.f('fk_pois_catalogue_load_id_catalogue_loads'), 'pois', type_='foreignkey')
    op.drop_constraint('uq_pois_rank', 'pois', type_='unique')
    op.drop_constraint('uq_pois_place_id', 'pois', type_='unique')
    for name, _ in reversed(CHECKS):
        op.drop_constraint(op.f(f'ck_pois_{name}'), 'pois', type_='check')
    for _, enum_name, _ in reversed(ENUM_COLUMNS):
        op.drop_constraint(op.f(f'ck_pois_{enum_name}'), 'pois', type_='check')

    for column in reversed(NEW_POI_COLUMNS):
        op.drop_column('pois', column)

    # Table vide (garde-fou) : aucune adresse ni aucun score n'est détruit.
    op.alter_column('pois', 'address',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               type_=sa.String(length=500),
               existing_nullable=True,
               postgresql_using='NULL::varchar(500)')
    _set_data_quality_type(sa.REAL(), sa.Numeric(precision=7, scale=6), 'data_quality::real')

    op.drop_table('catalogue_loads')
