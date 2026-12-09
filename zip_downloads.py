from pathlib import Path
from zipfile import ZIP_STORED, ZipFile
import sys


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif"}


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: zip_downloads.py <image-folder> <zip-path>")
        return 2

    source = Path(sys.argv[1])
    destination = Path(sys.argv[2])
    images = sorted(
        (path for path in source.rglob("*") if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda path: path.relative_to(source).as_posix().lower(),
    )
    if not images:
        print(f"No image files found in: {source}")
        return 1

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    try:
        with ZipFile(temporary, "w", compression=ZIP_STORED, allowZip64=True) as archive:
            for index, image in enumerate(images, start=1):
                archive.write(image, arcname=image.relative_to(source).as_posix())
                if index % 250 == 0 or index == len(images):
                    print(f"Packed {index}/{len(images)} images")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)

    print(f"Created {destination} ({len(images)} images)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
