import json


def load_metadata(path: str = "metadata.json") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def find_framework_metadata(metadata: dict, base_name: str) -> tuple[str, dict] | None:
    """Returns (framework_key, framework_metadata) for the first framework whose keywords all appear in base_name."""
    for k, v in metadata.items():
        keywords = v["file_props"]["keywords"]
        if keywords and all(kw.lower() in base_name.lower() for kw in keywords):
            return k, v
    return None
