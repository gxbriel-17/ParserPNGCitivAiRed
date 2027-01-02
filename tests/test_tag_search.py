import pytest
from core.tag_search import tag_ids, tag_queries, tag_folder


def test_tag_query_plans_and_stable_folder():
    assert tag_ids("#02, 3 2") == ["2", "3"]
    assert tag_queries("2 3", "and") == ["2,3"]
    assert tag_queries("2 3", "or") == ["2", "3"]
    assert tag_folder("2 3", "or") == tag_folder("3 2", "or")
    assert tag_folder("2 3", "or") != tag_folder("2 3", "and")


@pytest.mark.parametrize("value", ["", "anime", "0", "1 -2"])
def test_invalid_tag_ids(value):
    with pytest.raises(ValueError):
        tag_ids(value)
