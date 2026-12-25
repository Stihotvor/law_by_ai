"""Batch-OCR every PNG in /data with tesseract (Polish), print {stem: text} JSON to stdout."""

import json
from pathlib import Path

import pytesseract
from PIL import Image

DATA_DIR = Path("/data")


def main() -> None:
    results = {
        png.stem: pytesseract.image_to_string(Image.open(png), lang="pol")
        for png in sorted(DATA_DIR.glob("*.png"))
    }
    print(json.dumps(results))


if __name__ == "__main__":
    main()
