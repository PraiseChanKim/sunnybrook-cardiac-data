# JCloud 배포

> 2026-12-01에 `jcloud.jedutools.io`에서 인스턴스를 만들어 확인한 내용이다. 화면과 접속 규칙은 바뀔 수 있다.
> 공개 저장소이므로 서버 IP, SSH 포트, 키 파일, 계정 정보는 이 문서에 적지 않는다.

## 1. 인스턴스 만들기
`jcloud.jedutools.io`에 로그인한 뒤 **컴퓨팅 → 인스턴스 → 인스턴스 생성**을 누른다.

| 항목 | 값 |
|---|---|
| 이름 | 학번 |
| 운영체제 | **Ubuntu 24.04** |
| 사양 | micro (CPU 2, RAM 2GB, 디스크 10GB) |
| 키 페어 | 새로 만들고 개인 키(`.pem`)를 저장 |

- 디스크와 네트워크는 자동으로 설정된다.
- 앱의 라이브러리는 Python 3.12 이상이 필요한 버전이 설치될 수 있다. Ubuntu 24.04의 기본 Python은 3.12다.
- 프로젝트를 여러 학생이 함께 쓴다. 다른 사람의 인스턴스와 공용 보안 그룹은 건드리지 않는다.

## 2. SSH 접속
인스턴스 목록의 **SSH 접속 주소**(`s.jedutools.io:<포트>`)를 확인한다. 내 컴퓨터에서:

```bash
mkdir -p ~/.ssh && mv -n ~/Downloads/<키이름>.pem ~/.ssh/ && chmod 600 ~/.ssh/<키이름>.pem
```

```bash
ssh -i ~/.ssh/<키이름>.pem -p <포트> ubuntu@s.jedutools.io
```

개인 키 파일은 저장소 폴더 밖에 보관하고 다른 사람에게 보내지 않는다.

## 3. 코드 받기
접속한 서버에서:

```bash
git clone https://github.com/PraiseChanKim/sunnybrook-cardiac-data.git
```

`main`이 아닌 브랜치를 배포할 때는 저장소 폴더에서 `git checkout <브랜치>`를 실행한다.

## 4. 데이터와 설정 보내기
`data/`([data.md](data.md))와 `.streamlit/secrets.toml`은 git에 없다. **내 컴퓨터의 저장소 폴더**에서 실행한다. (데이터 약 500MB)

LLM 참고 의견을 쓰려면 보내기 전에 `secrets.toml`의 `[gemini]`를 채운다([README](../README.md#llm-참고-의견-설정)). 설정을 바꾸면 다시 보내고 서비스를 다시 시작한다.

분할 AI 모델 파일(`models/cine_model.onnx`)은 git에 올리지 않고 `upload.sh`도 보내지 않는다. 서버의 저장소 폴더 `models/`에 `scp`로 직접 넣어 두며(현재 배포 서버에는 있다), 파일은 팀원에게 따로 전달받는다.

```bash
bash deploy/upload.sh ~/.ssh/<키이름>.pem <포트> s.jedutools.io
```

## 5. swap 만들기 (처음 한 번)
메모리가 2GB이므로 swap 2GB를 추가한다. 서버에서:

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
```

```bash
echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab
```

## 6. 설치와 실행
서버에서:

```bash
cd ~/sunnybrook-cardiac-data && bash deploy/setup.sh
```

앱은 `pacs` 서비스로 등록되어 서버의 3000번 포트에서 실행된다. SSH 접속을 끊어도 계속 실행되고, 부팅할 때 자동으로 시작하도록 설정된다.

## 7. 접속

### 개발자 확인용: SSH 터널
내 컴퓨터에서 실행하고 켜 둔 채로 `http://localhost:3000`에 접속한다.

```bash
ssh -i ~/.ssh/<키이름>.pem -p <포트> -N -L 3000:localhost:3000 ubuntu@s.jedutools.io
```

### 외부 접속
JCloud 콘솔의 **접속 주소** 표에서 서버 내부 포트 3000이 공인 포트로 연결된다(2026-12 기준 44045). 주소는 `http://s.jedutools.io:<공인 포트>`이며, 개발 컴퓨터에서 응답(200)과 상태 확인(`/_stcore/health`)을 확인했다. 제출 전에 학교 밖 네트워크에서도 접속되는지 한 번 더 확인한다.

## 8. 업데이트와 문제 확인

| 할 일 | 서버의 저장소 폴더에서 실행 |
|---|---|
| 새 코드 반영 | `git pull` 후 `bash deploy/setup.sh` |
| 상태 확인 | `sudo systemctl status pacs` |
| 로그 확인 | `sudo journalctl -u pacs -n 100` |
| 다시 시작 | `sudo systemctl restart pacs` |
| 배포한 커밋 확인 | `git rev-parse HEAD` |
| 남은 디스크 확인 | `df -h /` |

## 9. 보안
- `http://`로 외부 접속하면 로그인 비밀번호가 암호화되지 않는다. **시험용 계정만** 사용하고, 다른 서비스에서 쓰는 비밀번호를 쓰지 않는다.
- `secrets.toml`에는 Firebase 서비스 계정 키가 있다. 서버와 개발 컴퓨터 밖에 복사하지 않는다.

## 10. 배포 확인 목록
- [ ] 학교 밖 네트워크에서 접속된다 (개발 컴퓨터에서는 확인함)
- [ ] 로그인과 로그아웃이 된다
- [ ] 영상이 보이고 영상 처리가 된다
- [ ] 서버를 다시 시작해도 접속된다
- [ ] 역할별 시험 계정으로 메뉴가 다르게 보인다
- [ ] 배포한 커밋이 제출하는 커밋과 같다
