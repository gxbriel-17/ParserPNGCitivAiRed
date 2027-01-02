import json
import sqlite3
from PIL import Image
from core.collection_audit import audit_collection


def test_audit_is_read_only_and_reports_findings(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    Image.new("RGB", (3, 3), "red").save(root / "1.png")
    (root / "2.png").write_bytes((root / "1.png").read_bytes())
    (root / "3.png").write_bytes(b"broken")
    (root / "4.part").write_bytes(b"partial")
    db = sqlite3.connect(root / ".gallery-recovery.sqlite3")
    db.execute("CREATE TABLE images (image_id TEXT, payload TEXT, post_id TEXT)")
    db.execute("INSERT INTO images VALUES (?,?,?)", ("9", json.dumps({"id": 9}), "20"))
    db.execute("INSERT INTO images VALUES (?,?,?)", ("1", json.dumps({"id": 1}), "20"))
    db.commit()
    db.close()
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    report = audit_collection(root)
    assert report["images"] == 2
    assert report["counts"] == {"corrupt": 1, "temporary": 1, "duplicate": 1,
                                 "missing_metadata": 1, "possibly_incomplete_post": 1}
    assert before == {p.name: p.read_bytes() for p in root.iterdir()}
