"""Generate synthetic lease documents and evaluate them with the real document readers.

The synthetic PDF generator is shared with the registry tests
(document.registry.tests.fake_registry). Run this tool from a checkout that includes that fixture.
"""
import argparse
from datetime import date
import io
import json
from pathlib import Path
import re

from ..contract import analyze_contract
from ..registry import analyze_registry
from ..registry.ocr_reader import render_pdf_pages
from ..registry.tests.fake_registry import GAP_HEADERS, GAP_WIDTHS, find_korean_font, make_pdf, sample_pages
from .evaluate_cases import CASE_FILE, TODAY, build_case_result, evaluate

DEFAULT_CLAUSE = "임차인은 관리비 내역을 임대인에게 요청할 수 있다."
CLAUSES = {
    "check-08": "보증금은 새 임차인이 들어온 뒤에 돌려준다.",
    "check-12": "임대인은 잔금 지급일까지 임차주택에 저당권 등 담보권을 설정하지 않는다.",
    "check-14": "임대인은 국세 및 지방세 납세증명서를 제시하지 않는다.",
}
FAKE_ADDRESS = "서울특별시 강서구 가상동 123-4"


def require_pdf_font():
    import pdfplumber  # noqa: F401
    import reportlab  # noqa: F401

    font = find_korean_font()
    if not font:
        raise RuntimeError("한글 TTF 글꼴을 설치하거나 KOREAN_TTF에 파일 경로를 설정해 주세요.")
    return font


def build_documents(case, font):
    clause = CLAUSES.get(case["id"], DEFAULT_CLAUSE)
    contract = make_pdf([[
        ("title", "가상 주택 임대차계약서"),
        ("text", f"임차주택: {FAKE_ADDRESS}"),
        ("text", f"보증금: {case['deposit']:,}원"),
        ("text", "[특약사항]"),
        ("text", "※ 기타"),
        ("text", f"1. {clause}"),
        ("text", "본 계약을 증명하기 위하여 가상 서명을 적습니다."),
    ]], font_path=font, header="시험용 가상 문서", issued="")
    if case.get("registry_missing"):
        return None, contract, clause

    collective = case.get("collective", True)
    header = f"[집합건물] {FAKE_ADDRESS} 가상빌라 제3층 제302호" if collective else f"[건물] {FAKE_ADDRESS}"
    title = sample_pages()[0] if collective else []
    gap = [(["1", "소유권보존", "2017년1월1일 제1호", "", "소유자 가상임대인"], False)]
    eul = []
    for position, (section, rank, purpose, *details) in enumerate(case["entries"], start=2):
        holder, cause = (details + ["", ""])[:2]
        row = ([rank, purpose, f"2020년1월{position}일 제{position}호", cause, holder], False)
        (gap if section == "gap" else eul).append(row)

    eul_content = ("table", GAP_HEADERS, GAP_WIDTHS, eul) if eul else ("text", "기록사항 없음")
    blocks = [*title,
        ("title", "【 갑 구 】 ( 소유권에 관한 사항 )"),
        ("table", GAP_HEADERS, GAP_WIDTHS, gap),
        ("title", "【 을 구 】 ( 소유권 이외의 권리에 관한 사항 )"),
        eul_content,
    ]
    issued = date.fromisoformat(case.get("issued", TODAY.isoformat()))
    registry = make_pdf([blocks], font_path=font, header=header,
                        issued=f"열람일시 : {issued.year}년{issued.month}월{issued.day}일 10시00분00초")
    return registry, contract, clause


def render_images(pdf):
    for image in render_pdf_pages(io.BytesIO(pdf)):
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        yield buffer.getvalue()


def evaluate_documents(cases, output_dir, *, scan=False):
    font = require_pdf_font()
    checks = {}

    def analyze(case):
        registry_pdf, contract_pdf, expected_clause = build_documents(case, font)
        case_dir = output_dir / case["id"]
        case_dir.mkdir(parents=True, exist_ok=True)
        parts = {}
        for name, pdf in (("registry", registry_pdf), ("contract", contract_pdf)):
            if pdf is None:
                continue
            if scan:
                paths = []
                for number, image in enumerate(render_images(pdf), start=1):
                    path = case_dir / f"{name}-{number}.png"
                    path.write_bytes(image)
                    paths.append(path)
                parts[name] = paths
            else:
                path = case_dir / f"{name}.pdf"
                path.write_bytes(pdf)
                parts[name] = path

        registry = analyze_registry(parts["registry"], today=TODAY) if "registry" in parts else None
        contract = analyze_contract(parts["contract"])
        text = " ".join(item["text"] for item in contract["custom_terms"])
        checks[case["id"]] = {
            "registry_read": registry["data_status_item"]["status"] == "ok" if registry else None,
            "registry_reason": registry["data_status_item"]["reason"] if registry else None,
            "contract_clause_matches": (
                contract["extraction_status"] == "ok"
                and re.sub(r"\s+", "", text).rstrip(".") == re.sub(r"\s+", "", expected_clause).rstrip(".")
            ),
        }
        return build_case_result(case, registry, contract)

    report = evaluate(cases, analyzer=analyze)
    for row in report["results"]:
        row.update(checks[row["id"]])

    report["input_format"] = "scan_image" if scan else "text_pdf"
    report["registry_checked"] = sum(check["registry_read"] is not None for check in checks.values())
    report["registry_read"] = sum(check["registry_read"] is True for check in checks.values())
    report["contract_matches"] = sum(check["contract_clause_matches"] for check in checks.values())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--scan", action="store_true", help="Render synthetic documents to PNG and run local OCR")
    args = parser.parse_args()
    try:
        report = evaluate_documents(json.loads(CASE_FILE.read_text(encoding="utf-8")), args.out_dir, scan=args.scan)
    except (ImportError, RuntimeError) as exc:
        parser.error(f"문서 검증 환경을 확인해 주세요: {exc}")
    path = args.out_dir / "document-evaluation.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"보고서: {path}")
    print(f"등기부 읽기 {report['registry_read']}/{report['registry_checked']}, "
          f"특약 일치 {report['contract_matches']}/{report['cases']}, "
          f"등급 일치 {report['grade_matches']}/{report['cases']}")
    for row in report["results"]:
        if (row["registry_read"] is False or not row["contract_clause_matches"]
                or row["grade"] != row["expected_grade"] or row["missing_flags"] or row["unexpected_flags"]):
            print(json.dumps(row, ensure_ascii=False))
    return int(
        report["registry_read"] != report["registry_checked"]
        or report["contract_matches"] != report["cases"]
        or report["grade_matches"] != report["cases"]
        or bool(report["false_positive"] or report["false_negative"])
    )


if __name__ == "__main__":
    raise SystemExit(main())
