from types import SimpleNamespace
import pytest
from core.gallery_query import gallery_query


def test_model_and_version_share_filters():
    args = SimpleNamespace(gallery_sort="Newest", gallery_period="Week", gallery_nsfw="Account",
                           gallery_base_models="SDXL", gallery_username="artist", gallery_tag_ids="2, 3")
    model = gallery_query(args, model_id="123", browsing_level=3)
    version = gallery_query(args, version_id="456", browsing_level=3)
    assert model.pop("modelId") == "123"
    assert version.pop("modelVersionId") == "456"
    assert model == version
    assert model["tags"] == "2,3" and model["browsingLevel"] == 3
    args.gallery_tag_ids = "invalid"
    with pytest.raises(ValueError):
        gallery_query(args, model_id="123")


def test_requires_one_identifier():
    with pytest.raises(ValueError):
        gallery_query(None)
