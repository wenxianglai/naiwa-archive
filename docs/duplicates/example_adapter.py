"""Protocol fixture only. Replace the fixed pair with the trained model's candidates."""
import hashlib
import json
from pathlib import Path
import sys


def main():
    request = json.load(sys.stdin)
    if request["protocol"] != "naiwa.duplicates.v1" or not request["sample"]:
        raise SystemExit("Example accepts sample data only")
    images = request["images"]
    for image in images:
        if hashlib.sha256(Path(image["path"]).read_bytes()).hexdigest() != image["sha256"]:
            raise SystemExit("Image changed")
    ids = [image["id"] for image in images]
    response = {
        "protocol": "naiwa.duplicates.v1",
        "model_version": "example-v1",
        "processed": ids,
        "pairs": [{"a": ids[0], "b": ids[1], "score": 0.9}],
    }
    json.dump(response, sys.stdout, allow_nan=False)


if __name__ == "__main__":
    main()
