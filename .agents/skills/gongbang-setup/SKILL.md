---
name: gongbang-setup
description: 공방 저장소를 새 Mac에 설치·갱신하거나 로컬 로그인, 개인 설정, 선택적 Tailscale Serve 및 기능별 실행기 준비 상태를 점검할 때 사용한다.
---

# 공방 설치 지원

저장소 루트에서 작업한다. 설치와 점검만 요청한 경우를 구분하고, 사용자가 선택한 기능에 필요한 프로그램만 다룬다. 소스에서 실행할 명령과 접속 방식은 루트의 `README.md`, `docs/setup-access.md`, `.env.example`에서 확인한다. 저장소 밖에 복사한 스킬이라면 사용자가 지정한 공방 체크아웃을 먼저 찾는다.

1. macOS 로그인 세션인지 확인한다. 사용자 앱 빌드에는 Xcode Command Line Tools의 Python 3·clang과 유효한 Apple Development 또는 Developer ID Application 서명 ID가 필요하다. 기본 소스 편집에 Docker·외부 AI 계정·Tailscale을 일괄 설치하지 않는다.
2. `python3 -B live/setup_config.py init`으로 개인 설정 파일을 초기화한다. 기본 경로는 `config/.env.local`이고 소유자 전용 0600을 사용한다. 기존 파일이 있으면 사용자 값을 보존한다. `.env.example`은 공개 키 목록과 예시다. 선택된 설정만 바꾸고 동일한 이름의 OS 환경변수가 개인 파일에 우선함을 고려한다. 설정·토큰·인증번호·키체인 내용을 로그·채팅·저장소에 복사하지 않는다.
3. 새 설치는 `GONGBANG_ACCESS=local`이 기본이다. 원격 접속을 요청한 경우만 `tailscale`을 선택하고 사용자 tailnet 로그인·HTTPS/Serve 준비를 확인한다. 공방 접속을 위해 공개 터널이나 Funnel을 만들지 않는다.
4. `python3 -B live/setup_config.py check`로 선택한 설정 형식을 검사한다. `check`는 로컬 브라우저 로그인, 실제 메일 발송, GitHub·AI 공급자 로그인, Docker 빌드의 성공까지 증명하지 않는다. 설치·업데이트 요청 범위가 있으면 `python3 -B live/install.py`로 앱·LaunchAgent를 설치 또는 갱신한다. 점검만 요청받았으면 서비스 재시작을 생략한다.
5. 로컬 접속은 해당 Mac에서 `~/.local/bin/gongbang-open`으로 연다. 브라우저 인증은 로컬 도구에 맡긴다. 소유자가 이미 승인한 테스트 프로젝트에서 목록과 파일 하나를 열어 확인하거나, 사용자가 브라우저를 직접 사용하는 경우 동일한 점검 경로를 알려 준다. 사용자가 요청한 기능만 별도로 확인한다. 터미널 메일 실발송·GitHub 푸시·인프라 생성에는 각 작업에 대한 승인이 필요하다.

결과에는 선택한 접속 방식, 설정 검사 및 설치 여부, 검증한 화면·기능, 필요한 추가 조건을 기록한다. 오류가 나면 개인 설정 값을 출력하지 않고 원인이 된 키 이름·실행 파일·권한 종류와 다음 확인 위치를 설명한다.
