"""movies retrieval fields and indexes

Revision ID: 000d_movies_retrieval
Revises: 000c_drop_group_role
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "000d_movies_retrieval"
down_revision: str | None = "000c_drop_group_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEARCH_DOCUMENT_FUNCTION = """
    CREATE OR REPLACE FUNCTION movies_search_document(
        p_title text,
        p_original_title text,
        p_actors text,
        p_director text,
        p_keywords text,
        p_description text
    ) RETURNS tsvector AS $$
        SELECT
            setweight(to_tsvector('simple', unaccent(coalesce(p_title, ''))), 'A') ||
            setweight(to_tsvector('simple', unaccent(coalesce(p_original_title, ''))), 'A') ||
            setweight(to_tsvector('simple', unaccent(coalesce(p_actors, ''))), 'B') ||
            setweight(to_tsvector('simple', unaccent(coalesce(p_director, ''))), 'B') ||
            setweight(to_tsvector('simple', unaccent(coalesce(p_keywords, ''))), 'C') ||
            setweight(to_tsvector('simple', unaccent(left(coalesce(p_description, ''), 1000))), 'D')
    $$ LANGUAGE sql STABLE;
"""

RETRIEVAL_FIELDS_TRIGGER_FUNCTION = r"""
    CREATE OR REPLACE FUNCTION movies_retrieval_fields_update() RETURNS trigger AS $$
    BEGIN
        NEW.search_vector := movies_search_document(
            NEW.title,
            NEW.original_title,
            NEW.actors,
            NEW.director,
            NEW.keywords,
            NEW.description
        );
        NEW.genres_arr := CASE
            WHEN NEW.genres IS NULL OR btrim(NEW.genres) = '' THEN NULL
            ELSE regexp_split_to_array(NEW.genres, '\s*,\s*')
        END;
        NEW.release_year := EXTRACT(YEAR FROM NEW.release_date)::smallint;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.add_column("movies", sa.Column("genres_arr", postgresql.ARRAY(sa.Text())))
    op.add_column("movies", sa.Column("release_year", sa.SmallInteger()))
    op.add_column("movies", sa.Column("search_vector", postgresql.TSVECTOR()))
    op.execute(SEARCH_DOCUMENT_FUNCTION)
    op.execute(RETRIEVAL_FIELDS_TRIGGER_FUNCTION)
    op.execute(
        """
        CREATE TRIGGER movies_retrieval_fields_trigger
        BEFORE INSERT OR UPDATE OF
            title, original_title, actors, director, keywords, description, genres, release_date
        ON movies FOR EACH ROW EXECUTE FUNCTION movies_retrieval_fields_update();
        """
    )
    op.create_index("ix_movies_search_vector", "movies", ["search_vector"], postgresql_using="gin")
    op.create_index(
        "ix_movies_title_trgm",
        "movies",
        ["title"],
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )
    op.create_index("ix_movies_genres_arr", "movies", ["genres_arr"], postgresql_using="gin")
    op.create_index("ix_movies_release_year", "movies", ["release_year"])


def downgrade() -> None:
    op.drop_index("ix_movies_release_year", table_name="movies")
    op.drop_index("ix_movies_genres_arr", table_name="movies")
    op.drop_index("ix_movies_title_trgm", table_name="movies")
    op.drop_index("ix_movies_search_vector", table_name="movies")
    op.execute("DROP TRIGGER IF EXISTS movies_retrieval_fields_trigger ON movies")
    op.execute("DROP FUNCTION IF EXISTS movies_retrieval_fields_update()")
    op.execute("DROP FUNCTION IF EXISTS movies_search_document(text, text, text, text, text, text)")
    op.drop_column("movies", "search_vector")
    op.drop_column("movies", "release_year")
    op.drop_column("movies", "genres_arr")
