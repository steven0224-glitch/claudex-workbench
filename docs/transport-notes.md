# Windows CLI 연결에서 확인한 차이

2026-09-21 실제 설치 환경에서 관찰한 구현 근거. 전역 설정은 수정하지 않았다.

문제: 기존 one-shot 검토 러너는 대화형 권한/질문 호스트가 아니었다. Codex exec용 프로필을 app-server에 그대로 붙이면 0.155.0에서 `--profile only applies to runtime commands` 오류가 났다. CLI 도움말만으로 질문 재개나 MCP 승인 경로를 확정할 수도 없었다.

접근: 설치 버전 확인 → app-server JSON schema 생성 → 부작용 없는 사용자 질문과 로컬 MCP 각각 호출 → 응답 후 완료 이벤트 확인 → Windows 후손 프로세스 정리 → 앱에 연결 순서로 확인했다.

결정: Claude는 공식 SDK의 기존 CLI 로그인·PreToolUse·질문 콜백을 사용한다. Codex app-server에는 per-thread config를 전달하고 native/dynamic tool 요청에 JSON-RPC로 답한다. MCP 승인은 `mcpServer/elicitation/request`의 form 요청으로 실제 관찰했다. 기존 검토 러너는 검사자만 담당한다. npm shim은 셸 문자열로 실행하지 않고 러너가 확인한 Node 엔트리로 호출한다.

하지 않은 것: 검토 러너를 대화 호스트로 개조하지 않았고, permission bypass나 새 API 키로 호환성 실패를 우회하지 않았다. 다른 CLI를 자동 대체하지 않았다.

검증: Claude 질문/응답 완료와 allow 규칙보다 우선하는 WebSearch 거절을 실제 실행했다. Codex 질문/응답 완료와 무해한 MCP 승인 후 `LOCAL_MCP_PROBE_OK` 반환을 확인했다. `tests/test_app.py`는 중첩 Job Object 중단 및 부모 비정상 종료 때 분리 실행된 후손도 정리되는지 확인한다. 실제 호출 기록은 Git에서 제외한 개발 scratch에 보존한다.

재사용 원칙: 설치된 버전의 실제 프로토콜을 작은 무해한 호출로 증명한 뒤 연결한다. CLI 버전·계정·기업 관리 정책이 달라지면 같은 결과를 보장하지 않는다.

앱 통합에서 추가 확인: 대화용 stdin을 상속한 검토 자식 프로세스가 CLI 시작 전에 멈췄다. 검토 전용 프로세스에 DEVNULL stdin을 주자 양쪽 검토가 실제 완료됐다. Windows 가상환경 실행 파일은 실제 인터프리터를 추가 생성하므로, 작업자에는 base interpreter와 가상환경 site-packages를 쓰고 전달한 PID가 실제 작업자 PID와 같은지 확인한다. 열린 질문 파이프를 유지하는 subprocess 회귀 검사가 이 전환을 확인한다.

이벤트 식별자: 작업자 payload의 질문 `id`와 DB 스트림 순번 `id`는 용도가 다르다. JSON 병합에서 payload가 DB 순번을 덮으면 재연결 요청의 정수 변환이 실패한다. 직렬화할 때 DB의 `id/job/at`를 마지막에 넣고, 답변용 질문 ID는 별도 질문 저장소에서 가져온다. 합성 질문을 기록한 뒤 정수 cursor로 후속 이벤트를 가져오고 원래 질문 ID로 조회하는 회귀 검사로 확인했다. 재연결 실패가 특정 이벤트 뒤에만 발생하면 지연 시간보다 cursor의 출처와 자료형부터 확인한다.
