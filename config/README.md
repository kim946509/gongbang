# 공방 설치 설정

이 폴더의 `.env.local`에 이 Mac에서 사용할 프로젝트 경로, 접속 방식, 인증 메일 수신 주소를 저장한다. 새 체크아웃에서는 저장소 루트에서 `python3 -B live/setup_config.py init`을 실행하면 개인 파일이 생긴다. Git은 이 파일을 제외한다.

설정을 바꾼 뒤 `python3 -B live/setup_config.py check`로 검사하고 `python3 -B live/install.py`로 로그인 서비스에 적용한다. [공개 설정 예시](../.env.example) · [설치 안내](../docs/setup-access.md)
