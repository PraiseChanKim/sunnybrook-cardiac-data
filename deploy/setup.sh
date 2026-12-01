#!/usr/bin/env bash
# JCloud(Ubuntu) 서버의 저장소 폴더에서 실행한다: bash deploy/setup.sh
# 라이브러리를 설치하고 앱을 항상 실행되는 서비스(pacs)로 등록한다.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${PORT:-3000}" # 앱이 사용하는 서버 포트. 바꾸려면 PORT=번호 bash deploy/setup.sh
cd "$APP_DIR"

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "Python 3.11 이상이 필요합니다. Ubuntu 24.04 인스턴스를 사용하세요."
    exit 1
fi

if [ ! -f .streamlit/secrets.toml ]; then
    echo ".streamlit/secrets.toml 파일이 없습니다. docs/deploy.md의 파일 전송 단계를 먼저 하세요."
    exit 1
fi
chmod 600 .streamlit/secrets.toml

if ! ls -d data/*/*/TrainingDataDICOM >/dev/null 2>&1; then
    echo "주의: data/ 아래에 DICOM 데이터가 없습니다. 영상 목록이 비어 보입니다."
fi

sudo apt-get update
sudo apt-get install -y python3-venv curl
python3 -m venv venv
venv/bin/pip install -r requirements.txt

sed -e "s|__APP_DIR__|$APP_DIR|g" \
    -e "s|__USER__|$(id -un)|g" \
    -e "s|__PORT__|$PORT|g" \
    deploy/pacs.service.template | sudo tee /etc/systemd/system/pacs.service >/dev/null

sudo systemctl daemon-reload
sudo systemctl enable pacs
sudo systemctl restart pacs

for _ in $(seq 1 30); do
    if curl -fsS "http://localhost:$PORT/_stcore/health" >/dev/null 2>&1; then
        echo "앱이 실행 중입니다. (서버 내부 포트 $PORT)"
        exit 0
    fi
    sleep 1
done

echo "앱이 응답하지 않습니다. 다음 명령으로 원인을 확인하세요: sudo journalctl -u pacs -n 50"
exit 1
