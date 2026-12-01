#!/usr/bin/env bash
# 내 컴퓨터에서 실행한다. git에 없는 데이터와 secrets.toml을 서버로 보낸다.
# 사용: bash deploy/upload.sh <키파일.pem> <SSH포트> <서버IP>
set -euo pipefail

if [ $# -ne 3 ]; then
    echo "사용법: bash deploy/upload.sh <키파일.pem> <SSH포트> <서버IP>"
    exit 1
fi

KEY="$1"
PORT="$2"
HOST="ubuntu@$3"
REMOTE_DIR="sunnybrook-cardiac-data" # 서버 홈 폴더에 git clone한 위치
cd "$(dirname "$0")/.."

if ! ssh -i "$KEY" -p "$PORT" "$HOST" "test -d $REMOTE_DIR/.git"; then
    echo "서버에 저장소가 없거나 접속하지 못했습니다. 서버에서 git clone을 먼저 하세요."
    exit 1
fi

rsync -az --progress --exclude '__MACOSX' --exclude '.DS_Store' \
    -e "ssh -i '$KEY' -p $PORT" \
    data/ "$HOST:$REMOTE_DIR/data/"

scp -i "$KEY" -P "$PORT" .streamlit/secrets.toml "$HOST:$REMOTE_DIR/.streamlit/secrets.toml"
ssh -i "$KEY" -p "$PORT" "$HOST" "chmod 600 $REMOTE_DIR/.streamlit/secrets.toml"

echo "전송을 마쳤습니다. 서버에서 bash deploy/setup.sh 를 실행하세요."
