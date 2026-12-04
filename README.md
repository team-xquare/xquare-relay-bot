# XQUARE Relay Discord Bot

디스코드 슬래시 명령어로 `xquare-ct-relay-v2` 관리 API를 제어하는 봇입니다.

## 배포 (한 줄)

현재 디렉터리에 `.env` 파일을 둔 뒤 아래 한 줄을 실행합니다. `export`부터 배포까지 한 줄입니다.

```bash
export $(grep -vE '^[[:space:]]*(#|$)' ./.env | xargs) && sudo -E docker pull sungjujjang/xquare-relay-bot:latest && (sudo -E docker rm -f xquare-relay-bot >/dev/null 2>&1 || true) && sudo -E docker run -d --name xquare-relay-bot --restart unless-stopped --dns 8.8.8.8 --dns 1.1.1.1 -v xquare-relay-bot-data:/app/data -e DISCORD_TOKEN -e RELAY_API_KEY -e RELAY_URL=https://xquare-relay-admin.dsmhs.kr -e DEFAULT_ADMIN_ID=1337070890323673182 -e PROXMOX_URL -e PROXMOX_TOKEN_ID -e PROXMOX_TOKEN_SECRET -e PROXMOX_NODE -e PROXMOX_STORAGE -e PROXMOX_TEMPLATE -e PROXMOX_BRIDGE -e PROXMOX_VERIFY_SSL -e PROXMOX_CT_SSH_PUBLIC_KEY -e PROXMOX_CT_SSH_KEY_B64 -e PROXMOX_CT_ROOT_PASSWORD sungjujjang/xquare-relay-bot:latest
```

## 환경변수

| 이름 | 기본값 | 설명 |
| --- | --- | --- |
| `DISCORD_TOKEN` | 필수 | Discord 봇 토큰 |
| `RELAY_API_KEY` | 필수 | 릴레이 관리 API 키 (`X-API-Key`) |
| `RELAY_URL` | `https://xquare-relay-admin.dsmhs.kr` | 릴레이 주소 |
| `DISCORD_GUILD_ID` | 비어 있음 | 지정하면 해당 서버에만 커맨드를 즉시 동기화 |
| `DEFAULT_ADMIN_ID` | `1337070890323673182` | 최초 관리자 Discord 유저 ID |
| `DB_PATH` | `data/admins.db` | 관리자 SQLite 경로 |
| `LOG_LEVEL` | `INFO` | 로그 레벨 |
| `PROXMOX_URL` | `https://10.220.147.72:8006` | Proxmox API 주소 |
| `PROXMOX_TOKEN_ID` | 비어 있음 | Proxmox API 토큰 ID (예: `root@pam!bot`) |
| `PROXMOX_TOKEN_SECRET` | 비어 있음 | Proxmox API 토큰 시크릿 |
| `PROXMOX_NODE` | `pve` | CT를 만들 노드 |
| `PROXMOX_STORAGE` | `local-lvm` | CT 디스크 스토리지 |
| `PROXMOX_TEMPLATE` | Ubuntu 24.04 템플릿 | CT OS 템플릿 경로 |
| `PROXMOX_BRIDGE` | `vmbr0` | CT 네트워크 브리지 |
| `PROXMOX_VERIFY_SSL` | `false` | 자체 서명 인증서 검증 여부 |
| `PROXMOX_CT_SSH_PUBLIC_KEY` | 비어 있음 | CT에 주입할 root SSH 공개키 |
| `PROXMOX_CT_SSH_KEY_B64` | 비어 있음 | CT SSH 개인키 base64 |
| `PROXMOX_CT_ROOT_PASSWORD` | 비어 있음 | SSH 키 대신 사용할 CT root 비밀번호 |

## 로컬 실행

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && cp .env.example .env && python main.py
```

## 명령어

모든 명령어는 관리자만 사용할 수 있으며 응답은 채널에 공개되어 기록으로 남습니다. `/gateway list show_token:true`는 토큰이 채널에 노출되니 주의하세요.

| 명령어 | 설명 |
| --- | --- |
| `/ping` | 봇 상태 확인 |
| `/relay status` | 릴레이 상태/게이트웨이 조회 |
| `/relay health` | 헬스체크 |
| `/vm list` | VM 목록을 임베드로 표시 |
| `/vm get uid:` | VM 상세 |
| `/vm add name: ip: ...` | VM 등록 |
| `/vm update uid: ...` | VM 수정 |
| `/vm enable uid:` / `/vm disable uid:` | VM 활성/비활성 |
| `/vm delete uid:` | VM 삭제 |
| `/vm setup-script os:` | 셋업 스크립트를 복사 가능하게 출력 |
| `/vm setup host: username: password: os:` | SSH 접속 후 비밀번호 인증 스크립트 실행 |
| `/vm packages` | 설치 가능한 패키지 목록 |
| `/vm install host: username: password: packages: os:` | SSH 접속 후 여러 패키지 한 번에 설치 |
| `/ct list` | Proxmox CT 목록을 임베드로 표시 |
| `/ct create hostname: packages: ...` | CT 생성 → 셋업 스크립트 → 패키지 설치 → 릴레이 등록 |
| `/ct ip vmid:` | CT IP 조회 |
| `/ct start vmid:` / `/ct stop vmid: force:` | CT 시작/종료 |
| `/ct delete vmid: force:` | CT 삭제 및 릴레이 등록 제거 |
| `/gateway list show_token:` | 게이트웨이 목록을 임베드로 표시 (기본 토큰 마스킹) |
| `/gateway add name: ...` | 게이트웨이 등록 |
| `/gateway update name: ...` | 게이트웨이 수정 |
| `/gateway enable name:` / `/gateway disable name:` | 게이트웨이 활성/비활성 |
| `/gateway delete name:` | 게이트웨이 삭제 |
| `/admin list` | 관리자 목록 |
| `/admin add user_id:` / `/admin remove user_id:` | 관리자 추가/제거 |

`os`는 `auto`, `ubuntu`, `redhat` 중 선택합니다. `auto`는 원격 `/etc/os-release`를 읽어 자동 판별합니다.

`/vm setup`은 대상 VM에 지정한 비밀번호로 SSH 로그인한 뒤 `sudo`로 `enable-ssh-password-auth.sh`를 실행합니다. 대상 VM이 이미 비밀번호 SSH 로그인을 허용해야 하며, 스크립트는 `PasswordAuthentication`, `PermitRootLogin` 등을 켭니다. 비밀번호는 로그나 응답에 남지 않습니다.

`/vm install`은 `packages`에 `docker,git,nginx`처럼 쉼표로 구분해 여러 패키지를 한 번에 설치합니다. `all`을 쓰면 전체 목록을 설치하며, `docker`, `compose`, `nginx`, `git`, `curl`, `htop`, `vim`, `python`, `node`를 지원합니다. `docker` 또는 `compose`를 선택하면 Ubuntu/Debian 계열은 공식 Docker GPG 키와 저장소를 등록한 뒤 `docker-ce`를 설치하고, RHEL 계열은 공식 `docker-ce.repo`를 등록합니다.

`/ct create`는 Proxmox API로 LXC를 만들고 작업 완료를 기다린 뒤 CT IP를 찾아 SSH로 접속해 셋업 스크립트와 패키지 설치 스크립트를 자동 실행합니다. 기본적으로 같은 정보를 릴레이 API에도 등록하며 `relay:false`로 끌 수 있습니다. CT 내부 sshd가 떠 있어야 하므로 템플릿에 sshd가 없으면 실패합니다. Docker 중첩 사용을 위해 `features=nesting=1,keyctl=1`로 생성합니다.

SSH 키 방식은 다음처럼 키를 만들고 공개키는 Proxmox CT 생성 시 주입, 개인키는 base64로 env에 넣습니다.

```bash
ssh-keygen -t ed25519 -N '' -C xquare-relay-bot -f /root/.ssh/xquare-relay-bot
public_key=$(cat /root/.ssh/xquare-relay-bot.pub)
private_key_b64=$(base64 -w0 /root/.ssh/xquare-relay-bot)
```

## 빌드

```bash
sudo docker build -t sungjujjang/xquare-relay-bot:latest . && sudo docker push sungjujjang/xquare-relay-bot:latest
```
