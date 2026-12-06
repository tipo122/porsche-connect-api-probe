FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# pip / requests にシステムのCA束を使わせる。
# 普通のPCでは標準CA束なので無害。社内プロキシ/クラウドでは certs/ の
# CAが update-ca-certificates でここに統合され、HTTPS傍受環境でも検証が通る。
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt

# 社内プロキシ等のCAが必要な場合、certs/ に *.crt を置くと信頼される（無ければ何もしない）
COPY certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates 2>/dev/null || true

# git / build-essential が必要なときだけ入れる（既定オフ＝apt通信不要でどこでもビルド可）
#   有効化: docker compose build --build-arg INSTALL_APT=true
ARG INSTALL_APT=false
RUN if [ "$INSTALL_APT" = "true" ]; then \
        apt-get update && apt-get install -y --no-install-recommends git build-essential \
        && rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /workspace
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

CMD ["bash"]
