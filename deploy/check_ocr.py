"""빌드와 오프라인 실행 모두에서 글자 검출과 한국어 인식 모델 로딩을 확인한다."""

import io

from PIL import Image, ImageDraw, ImageFont

from document.contract.reader import read_contract


def main():
    # 빈 이미지로는 검출 단계에서 끝나 인식 모델이 준비되지 않는다.
    image = Image.new("RGB", (480, 120), "white")
    font = ImageFont.load_default(size=60)
    ImageDraw.Draw(image).text((30, 20), "123456789", fill="black", font=font)
    png = io.BytesIO()
    image.save(png, format="PNG")

    result = read_contract(png.getvalue())
    text = "".join(line.text for line in result.lines).replace(" ", "")
    if result.source != "ocr" or "123456789" not in text:
        raise RuntimeError(f"OCR failed to read the test PNG: {text!r}")
    print("OCR passed")


if __name__ == "__main__":
    main()
