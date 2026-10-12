# Mac 전용 검증

현재 검사는 `.venv/bin/python -m unittest discover -s tests -v`로 실행한다. 프로세스 그룹·후손 정리와 백엔드 종료 감시는 macOS에서 실제 합성 프로세스로 확인한다. 공급자·모델 동작의 모의 검사는 실제 모델 연결의 증명이 아니다.

화면 구문은 `node --check static/app.js`, `node --check static/workflow.js`, `node --check static/maintenance.js`로 확인한다. Mac 앱은 `./macos/build.sh`로 빌드·자체 검사·서명 검증한다.

이전 플랫폼의 검증 기록은 `.local/retired-windows/`에 보존한다. 현재 실행 중인 서버와 CLI 환경 진단 및 최신 검사 결과를 기준으로 판단한다. 알림 배너는 macOS 권한 허용 후 별도 확인이 필요하다.
