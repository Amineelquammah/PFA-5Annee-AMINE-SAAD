"""schema initial : categories, pois, itineraries, itinerary_stops

Autogénérée puis relue. Ajout manuel : création des extensions PostGIS et pg_trgm,
pour que la migration fonctionne sur n'importe quelle base PostgreSQL (sans init.sql).
Les extensions ne sont pas supprimées au downgrade (elles peuvent servir à d'autres objets).

Revision ID: 77e63fbd415c
Revises: 
Create Date: 2026-12-04 10:18:04.516926
"""
from collections.abc import Sequence

import geoalchemy2  # noqa: F401  (types géographiques référencés par les migrations)
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '77e63fbd415c'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table('categories',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=50), nullable=False),
    sa.Column('name_fr', sa.String(length=100), nullable=False),
    sa.Column('name_en', sa.String(length=100), nullable=False),
    sa.Column('icon', sa.String(length=50), nullable=True),
    sa.Column('default_duration_min', sa.Integer(), nullable=False),
    sa.Column('default_cost_mad', sa.Numeric(precision=8, scale=2), server_default='0', nullable=False),
    sa.Column('default_opening_hours', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('default_cost_mad >= 0', name=op.f('ck_categories_cost_positive')),
    sa.CheckConstraint('default_duration_min > 0', name=op.f('ck_categories_duration_positive')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_categories')),
    sa.UniqueConstraint('code', name=op.f('uq_categories_code'))
    )
    op.create_table('itineraries',
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('transport_mode', sa.Enum('foot', 'car', name='transport_mode', native_enum=False, create_constraint=True, length=20), server_default='foot', nullable=False),
    sa.Column('start_geom', geoalchemy2.types.Geography(geometry_type='POINT', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeogFromText', name='geography', nullable=False), nullable=False),
    sa.Column('start_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('time_budget_min', sa.Integer(), nullable=False),
    sa.Column('budget_mad', sa.Numeric(precision=8, scale=2), nullable=False),
    sa.Column('return_to_start', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('routing_provider', sa.String(length=50), nullable=False),
    sa.Column('total_distance_m', sa.Integer(), nullable=False),
    sa.Column('total_travel_s', sa.Integer(), nullable=False),
    sa.Column('total_visit_min', sa.Integer(), nullable=False),
    sa.Column('total_cost_mad', sa.Numeric(precision=8, scale=2), nullable=False),
    sa.Column('route_geom', geoalchemy2.types.Geography(geometry_type='LINESTRING', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeogFromText', name='geography'), nullable=True),
    sa.Column('algo_stats', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('budget_mad >= 0', name=op.f('ck_itineraries_budget_positive')),
    sa.CheckConstraint('time_budget_min > 0', name=op.f('ck_itineraries_time_budget_positive')),
    sa.CheckConstraint('total_distance_m >= 0 AND total_travel_s >= 0 AND total_visit_min >= 0 AND total_cost_mad >= 0', name=op.f('ck_itineraries_totals_positive')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_itineraries'))
    )
    op.create_table('pois',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('source', sa.Enum('osm', 'manual', name='poi_source', native_enum=False, create_constraint=True, length=20), server_default='osm', nullable=False),
    sa.Column('osm_type', sa.Enum('node', 'way', 'relation', name='osm_type', native_enum=False, create_constraint=True, length=20), nullable=True),
    sa.Column('osm_id', sa.BigInteger(), nullable=True),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('name_fr', sa.String(length=255), nullable=True),
    sa.Column('name_ar', sa.String(length=255), nullable=True),
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.Column('description_text', sa.Text(), nullable=True),
    sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('geom', geoalchemy2.types.Geography(geometry_type='POINT', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeogFromText', name='geography', nullable=False), nullable=False),
    sa.Column('address', sa.String(length=500), nullable=True),
    sa.Column('opening_hours_raw', sa.Text(), nullable=True),
    sa.Column('opening_hours', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('hours_status', sa.Enum('verified', 'osm_parsed', 'osm_unparsed', 'unknown', name='hours_status', native_enum=False, create_constraint=True, length=20), server_default='unknown', nullable=False),
    sa.Column('estimated_cost_mad', sa.Numeric(precision=8, scale=2), nullable=True),
    sa.Column('visit_duration_min', sa.Integer(), nullable=True),
    sa.Column('popularity_score', sa.REAL(), server_default='0', nullable=False),
    sa.Column('embedding', postgresql.ARRAY(sa.REAL()), nullable=True),
    sa.Column('data_quality', sa.REAL(), server_default='0', nullable=False),
    sa.Column('curation_status', sa.Enum('auto', 'reviewed', name='curation_status', native_enum=False, create_constraint=True, length=20), server_default='auto', nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("source = 'manual' OR (osm_type IS NOT NULL AND osm_id IS NOT NULL)", name=op.f('ck_pois_osm_ref_required')),
    sa.CheckConstraint('data_quality BETWEEN 0 AND 1', name=op.f('ck_pois_data_quality_range')),
    sa.CheckConstraint('embedding IS NULL OR array_length(embedding, 1) = 384', name=op.f('ck_pois_embedding_dim')),
    sa.CheckConstraint('estimated_cost_mad IS NULL OR estimated_cost_mad >= 0', name=op.f('ck_pois_cost_positive')),
    sa.CheckConstraint('popularity_score BETWEEN 0 AND 1', name=op.f('ck_pois_popularity_range')),
    sa.CheckConstraint('visit_duration_min IS NULL OR visit_duration_min > 0', name=op.f('ck_pois_duration_positive')),
    sa.ForeignKeyConstraint(['category_id'], ['categories.id'], name=op.f('fk_pois_category_id_categories'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pois')),
    sa.UniqueConstraint('osm_type', 'osm_id', name='uq_pois_osm')
    )
    op.create_index('idx_pois_geom', 'pois', ['geom'], unique=False, postgresql_using='gist')
    op.create_index(op.f('ix_pois_category_id'), 'pois', ['category_id'], unique=False)
    op.create_index('ix_pois_name_trgm', 'pois', ['name'], unique=False, postgresql_using='gin', postgresql_ops={'name': 'gin_trgm_ops'})
    op.create_table('itinerary_stops',
    sa.Column('itinerary_id', sa.UUID(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('poi_id', sa.Integer(), nullable=False),
    sa.Column('arrival_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('departure_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('leg_distance_m', sa.Integer(), nullable=False),
    sa.Column('leg_duration_s', sa.Integer(), nullable=False),
    sa.Column('hours_status', sa.Enum('verified', 'osm_parsed', 'osm_unparsed', 'unknown', name='hours_status', native_enum=False, create_constraint=True, length=20), nullable=False),
    sa.Column('warning', sa.Text(), nullable=True),
    sa.CheckConstraint('departure_time >= arrival_time', name=op.f('ck_itinerary_stops_departure_after_arrival')),
    sa.CheckConstraint('leg_distance_m >= 0 AND leg_duration_s >= 0', name=op.f('ck_itinerary_stops_leg_positive')),
    sa.CheckConstraint('position >= 0', name=op.f('ck_itinerary_stops_position_positive')),
    sa.ForeignKeyConstraint(['itinerary_id'], ['itineraries.id'], name=op.f('fk_itinerary_stops_itinerary_id_itineraries'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['poi_id'], ['pois.id'], name=op.f('fk_itinerary_stops_poi_id_pois'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('itinerary_id', 'position', name=op.f('pk_itinerary_stops'))
    )
    op.create_index(op.f('ix_itinerary_stops_poi_id'), 'itinerary_stops', ['poi_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_itinerary_stops_poi_id'), table_name='itinerary_stops')
    op.drop_table('itinerary_stops')
    op.drop_index('ix_pois_name_trgm', table_name='pois', postgresql_using='gin', postgresql_ops={'name': 'gin_trgm_ops'})
    op.drop_index(op.f('ix_pois_category_id'), table_name='pois')
    op.drop_index('idx_pois_geom', table_name='pois', postgresql_using='gist')
    op.drop_table('pois')
    op.drop_table('itineraries')
    op.drop_table('categories')
