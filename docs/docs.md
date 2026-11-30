# XQUARE RELAY DISCORD BOT
- 디스코드 봇으로 스퀘어 릴레이를 제어하게 해야 함.
- API로 지원되는 거의 모든 기능을 가능하게 해야 함.

## github
- https://github.com/team-xquare/xquare-relay-bot
- 모든 작업은 위 레포지토리에서 할 것
- MAIN 브랜치에서 분기한 여러 FEATURE 브랜치들에서 개발 후 머지하는 방식
- 커밋 컨벤션 지켜줄 것

## 참고자료
- https://github.com/team-xquare/xquare-ct-relay-v2
    - 릴레이 서버. API 참고할 것
- relay 서버 주소 : https://xquare-relay-admin.dsmhs.kr

## 배포 관련
- DockerFile 만들어서 빌드 해주고, docker hub에다가 배포해줄 것
- 명령어 한 줄로 PULL 받아와서 배포 가능하게, 명령어 딱 한 줄 줄 것.

## 기타
- 아이피 + 유저이름 + 비밀번호 입력하면 시작 스크립트 실행되게 하는 명령어 만들 것 ssh로 접속해서
```
sudo apt update
sudo apt install curl
sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/team-xquare/xquare-ct-relay-v2/main/scripts/enable-ssh-password-auth.sh)"
```
- 관리자는 기본 1337070890323673182 이고, sqlite 등을 활용해 추가 가능하게 할 것
