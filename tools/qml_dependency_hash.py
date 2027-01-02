"""Fingerprint both lock files for the Windows QML launcher."""
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parent.parent
digest = sha256()
for path in (root / "requirements-qml.lock.txt", root / "CivitAI_Image_grabber_upstream" / "requirements.lock.txt"):
    digest.update(path.read_bytes())
print(digest.hexdigest())
