from scripts.copy_movies import MOVIE_COLUMNS


def test_copy_columns_exclude_derived_and_legacy_retrieval_fields() -> None:
    assert "title" in MOVIE_COLUMNS
    assert "embeddings" not in MOVIE_COLUMNS
    assert "search_vector" not in MOVIE_COLUMNS
    assert "genres_arr" not in MOVIE_COLUMNS
    assert "release_year" not in MOVIE_COLUMNS
