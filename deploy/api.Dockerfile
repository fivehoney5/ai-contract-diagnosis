FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# 실행 계정은 패키지 폴더에 쓸 수 없으므로 빌드할 때 한국어 OCR 모델을 준비한다.
COPY document/contract document/contract
RUN python - <<'PY'
import numpy as np
from document.contract.reader import rapidocr_engine

rapidocr_engine().raw(np.full((64, 256, 3), 255, dtype=np.uint8))
PY

COPY backend/app backend/app
COPY document document
COPY ai ai
COPY data/knowledge_base data/knowledge_base
RUN useradd --create-home appuser \
    && install -d -o appuser -g appuser /app/backend/var

USER appuser
WORKDIR /app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
