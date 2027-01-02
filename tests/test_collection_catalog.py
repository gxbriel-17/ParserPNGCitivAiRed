from PIL import Image
from core.collection_catalog import discover_collections


def test_catalog_discovers_without_modifying_files(tmp_path):
    folder = tmp_path / "Model_ID_Search" / "Example [123]"
    folder.mkdir(parents=True)
    Image.new("RGB", (2, 2)).save(folder / "1.png")
    rows = discover_collections(tmp_path)
    assert len(rows) == 1
    assert rows[0]["count"] == 1
    assert rows[0]["url"] == "https://civitai.com/models/123"
    assert rows[0]["bytes"] == (folder / "1.png").stat().st_size
