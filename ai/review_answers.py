"""Prepare a JSON review sheet and summarize paired public-question evaluations."""
import argparse
import json
from pathlib import Path

MODES = ("llm_only", "rag")


def prepare(report):
    rows = report["results"]
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Expected non-empty answer pairs with unique IDs")
    for row in rows:
        for mode in MODES:
            answer = row[mode]
            if answer["status"] == "ok":
                if "review" in answer:
                    raise ValueError("Already prepared")
                answer["review"] = {
                    "direct": None, "unsupported": None, "note": "",
                    **({"citation_support": None} if mode == "rag" else {}),
                }
            elif answer["status"] != "failed":
                raise ValueError("Unexpected response status")
    return report


def _ratio(count, total):
    return {"count": count, "total": total, "rate": count / total if total else None}


def summarize(report):
    rows = report["results"]
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Expected non-empty answer pairs with unique IDs")
    paired, reviewed = [], []
    rag_ok = hits = outside = 0
    for row in rows:
        valid = True
        for mode in MODES:
            answer = row[mode]
            if answer["status"] not in ("ok", "failed"):
                raise ValueError("Invalid response status")
            if answer["status"] == "failed":
                valid = False
                continue
            if mode == "rag":
                rag_ok += 1
                cited = set(answer["cited_ids"])
                retrieved = set(row["retrieved_ids"])
                hits += bool(cited & retrieved & set(row["expected_ids"]))
                outside += bool(cited - retrieved)
            review = answer["review"]
            for key in ("direct", "unsupported") + (("citation_support",) if mode == "rag" else ()):
                value = review[key]
                if value is None:
                    valid = False
                elif type(value) is not bool:
                    raise ValueError(f"{row['id']} {mode}.{key} must be true, false or null")
            if mode == "rag" and review["citation_support"] and (not cited or cited - retrieved):
                raise ValueError("Check the missing or out-of-context citation")
        if all(row[m]["status"] == "ok" for m in MODES):
            paired.append(row)
            if valid:
                reviewed.append(row)
    total = len(reviewed)
    result = {
        "cases": len(rows), "paired_success": len(paired), "reviewed_pairs": total,
        "pending_pairs": len(paired) - total,
        "expected_in_context": _ratio(hits, rag_ok),
        "outside_context": _ratio(outside, rag_ok),
        "citation_support": _ratio(sum(r["rag"]["review"]["citation_support"] for r in reviewed), total),
    }
    for mode in MODES:
        result[mode] = {
            key: _ratio(sum(r[mode]["review"][key] for r in reviewed), total)
            for key in ("direct", "unsupported")
        }
    baseline = result["llm_only"]["unsupported"]["count"]
    observed = result["rag"]["unsupported"]["count"]
    result["unsupported_at_most_half"] = (
        observed * 2 <= baseline if baseline and total == len(paired) else None
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--prepare", type=Path, help="Write a new blank review sheet")
    args = parser.parse_args()
    try:
        report = json.loads(args.input.read_text(encoding="utf-8-sig"))
        if args.prepare:
            data = prepare(report)
            with args.prepare.open("x", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
        else:
            print(json.dumps(summarize(report), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"Check the paired answer report and output path ({error})")


if __name__ == "__main__":
    main()
