"""Return a review suggestion for one structured, synthetic clause scenario."""
import argparse
import json
import sys

SOURCE = {
    "id": "guide:moj:standard-lease-security-interest",
    "title": "법무부 · 주택임대차 표준계약서 2쪽",
    "url": "https://www.immigration.go.kr/bbs/moj/118/452786/download.do#page=2",
    "summary": "표준계약서 기본특약 ①에는 전입신고와 확정일자를 받기로 한 약정일의 다음 날까지 담보권 설정을 제한하는 예시가 있습니다.",
    "text_type": "paraphrase",
}

SCENARIOS = {
    "unreadable": "특약 구역을 확인할 수 없어요. 계약서 원본을 확인해 주세요.",
    "balance_only": "가상 특약에서 담보권 제한이 잔금일까지만 적용돼요. 전입신고와 확정일자 약정일을 기준으로 제한 기간을 확인해 보세요.",
    "covered": "가상 특약에 전입신고와 확정일자 약정일 다음 날까지의 담보권 제한이 포함돼 있어요.",
}


def review_demo_clause(scenario):
    result = {"scenario": scenario, "description": SCENARIOS[scenario], "suggestion": None, "evidence": []}
    if scenario == "balance_only":
        result["suggestion"] = {
            "label": "검토용 예시 문구",
            "notice": "협의용 예시예요. 법률 자문은 아니에요. 계약 원문과 담보권 설정 제한 기간을 중개사 또는 법률 전문가와 함께 확인하세요.",
            "text": "임대인은 전입신고와 확정일자를 받기로 한 약정일의 다음 날까지 이 주택에 저당권 등 담보권을 설정하지 않기로 한다.",
        }
        result["evidence"] = [SOURCE.copy()]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=SCENARIOS)
    args = parser.parse_args()
    result = json.dumps(review_demo_clause(args.scenario), ensure_ascii=False, indent=2)
    sys.stdout.buffer.write((result + "\n").encode("utf-8"))
