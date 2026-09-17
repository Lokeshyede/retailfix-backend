"""add_material_master_fields

Revision ID: a1b2c3d4e5f6
Revises: e7980129dd92
Create Date: 2026-09-16 22:30:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.sql import text

# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = 'e7980129dd92'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add columns to raw_materials table
    conn = op.get_bind()
    insp = sa.inspect(conn)
    rm_cols = [c['name'] for c in insp.get_columns('raw_materials')]

    if 'specification' not in rm_cols:
        op.add_column('raw_materials', sa.Column('specification', sa.String(), server_default='', nullable=False))
    if 'description' not in rm_cols:
        op.add_column('raw_materials', sa.Column('description', sa.Text(), server_default='', nullable=False))
    if 'is_active' not in rm_cols:
        op.add_column('raw_materials', sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False))
    if 'normalized_identity' not in rm_cols:
        op.add_column('raw_materials', sa.Column('normalized_identity', sa.String(length=500), server_default='', nullable=True))
        op.create_index('ix_raw_materials_normalized_identity', 'raw_materials', ['normalized_identity'])

    # 2. Add columns to production_material_requirements table
    pmr_cols = [c['name'] for c in insp.get_columns('production_material_requirements')]
    if 'specification' not in pmr_cols:
        op.add_column('production_material_requirements', sa.Column('specification', sa.String(), server_default='', nullable=False))
    if 'material_description' not in pmr_cols:
        op.add_column('production_material_requirements', sa.Column('material_description', sa.Text(), server_default='', nullable=True))

    # 3. Populate normalized_identity on existing raw_materials
    conn.execute(text("""
        UPDATE raw_materials
        SET normalized_identity = LOWER(TRIM(name)) || '::' || LOWER(TRIM(COALESCE(specification, ''))) || '::' || LOWER(TRIM(COALESCE(unit, 'pcs')))
        WHERE normalized_identity IS NULL OR normalized_identity = '';
    """))


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    
    pmr_cols = [c['name'] for c in insp.get_columns('production_material_requirements')]
    if 'specification' in pmr_cols:
        op.drop_column('production_material_requirements', 'specification')

    rm_cols = [c['name'] for c in insp.get_columns('raw_materials')]
    if 'normalized_identity' in rm_cols:
        op.drop_index('ix_raw_materials_normalized_identity', table_name='raw_materials')
        op.drop_column('raw_materials', 'normalized_identity')
    if 'is_active' in rm_cols:
        op.drop_column('raw_materials', 'is_active')
    if 'description' in rm_cols:
        op.drop_column('raw_materials', 'description')
    if 'specification' in rm_cols:
        op.drop_column('raw_materials', 'specification')
