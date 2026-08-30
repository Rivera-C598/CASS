import json


def load_corrections(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as file:
        corrections = json.load(file)
    if not isinstance(corrections, list):
        raise ValueError(f"{path}: corrections must be a JSON list")
    for index, correction in enumerate(corrections):
        if set(correction) - {"match", "set", "drop", "expected_matches", "note"}:
            raise ValueError(f"{path}: correction {index} has unrecognized keys")
        if not isinstance(correction.get("match"), dict) or not correction["match"]:
            raise ValueError(f"{path}: correction {index} requires a non-empty match object")
        has_set = isinstance(correction.get("set"), dict) and bool(correction["set"])
        has_drop = correction.get("drop") is True
        if has_set == has_drop:
            raise ValueError(
                f"{path}: correction {index} requires exactly one action: "
                "a non-empty set object or drop: true"
            )
        expected = correction.get("expected_matches", 1)
        if not isinstance(expected, int) or expected < 1:
            raise ValueError(f"{path}: correction {index} expected_matches must be a positive integer")
    return corrections


def apply_raw_corrections(records: list[dict], corrections: list[dict]) -> tuple[list[dict], list[dict]]:
    """Apply exact-match, count-checked source corrections without mutating input records."""
    corrected = [record.copy() for record in records]
    audit = []
    for index, correction in enumerate(corrections):
        match = correction["match"]
        matching_indices = [
            record_index for record_index, record in enumerate(corrected)
            if all(record.get(key) == value for key, value in match.items())
        ]
        expected = correction.get("expected_matches", 1)
        if len(matching_indices) != expected:
            raise ValueError(
                f"correction {index} expected {expected} match(es), found {len(matching_indices)}: {match}"
            )
        if correction.get("drop") is True:
            for record_index in matching_indices:
                record = corrected[record_index]
                audit.append({
                    "correction_index": index,
                    "source": {
                        "workbook": record.get("source_workbook"),
                        "sheet": record.get("source_sheet"),
                        "cell": record.get("source_cell"),
                    },
                    "before": record.copy(),
                    "after": {"dropped": True},
                    "note": correction.get("note"),
                })
            matching_index_set = set(matching_indices)
            corrected = [
                record for record_index, record in enumerate(corrected)
                if record_index not in matching_index_set
            ]
            continue
        for record_index in matching_indices:
            before = {key: corrected[record_index].get(key) for key in correction["set"]}
            corrected[record_index].update(correction["set"])
            audit.append({
                "correction_index": index,
                "source": {
                    "workbook": corrected[record_index].get("source_workbook"),
                    "sheet": corrected[record_index].get("source_sheet"),
                    "cell": corrected[record_index].get("source_cell"),
                },
                "before": before,
                "after": correction["set"],
                "note": correction.get("note"),
            })
    return corrected, audit
