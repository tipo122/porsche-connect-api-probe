FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# 社内プロキシ等のCAが必要な場合、certs/ に *.crt を置くと信頼される（無ければ何もしない）
COPY certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates 2>/dev/null || true

RUN apt-get update && apt-get install -y --no-install-recommends \
        git build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

CMD ["bash"]
