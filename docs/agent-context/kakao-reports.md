# KakaoTalk 학생별 보고서 초안

개발 탐색용이다. [설계](../architecture/KAKAO_STUDENT_ARCHIVE_REPORTS.md) 및
[운영 체크포인트](../operations/KAKAO_ARCHIVE_IMPLEMENTATION_CHECKPOINT.md)가 정본이다.
기존 카카오 조회·수집·정본 보관은 비AI다.

`kakao_report_sources.py`는 binding owner와 연결된 학생의 현재 방 매핑을 확인한다.
그 매핑으로 수락된 원본만 고르고, 원본 revision·학생 표시 revision을 고정한다.
조교 명부의 Q&A 역할은 원문이나 보고서 실행 권한이 아니다. NAS 열람 폴더는 입력이 아니다.

`kakao_report_evidence.py`는 학생 하나의 원본을 읽고 메시지 occurrence와 원래 첨부를
보존한다. 입력의 명시적 사진 위치는 후보가 바꾸지 못한다. 보호된 AUTO 및 열린 창 수집의
미확정 사진은 별도 사진 키가 되며, 날짜·순서를 추정한 조건은 확인이 필요한 상태로 남긴다.
입력 및 키 제한을 넘으면 파일을 조용히 자르지 않는다.

`kakao_report_input_store.py`는 기존 file-set owner로 private index와 슬롯용 입력을
같은 revision에 저장한다. 같은 child를 다시 열 때는 원본 권한을 재검사하고, 이전 파일을
읽으며 입력을 다시 만들지 않는다. `report_coupling.py`는 모델의 유효 키·역할·사진 후보와
기간을 검사한다.

`kakao_report_batch_service.py`와 migration 0103은 배치 순번·진행 중인 한 학생·
원래 입력 및 Workflow pin의 owner다. `kakao_report_batch_authority.py`는 최초 HTTP
세션을 다시 만들지 않고 승인된 현재 child의 읽기만 재인가한다.
`kakao_report_batch_execution.py`는 공식 Workflow 인계 포트를 호출해 실패/기존 결과를
해석하고, 완료 후보를 현재 권한으로 다시 연다. `kakao_report_workflow.py`가
Catalog 입력을 전용 Workflow에 연결하며 `kakao_report_start.py`와
`kakao_report_observation.py`가 같은 시작 명령·결과를 확인한다. 실행 정책 v44는
기존 support 풀만 허용한다. 같은 Workflow 행 잠금 아래 발행된 설정의 리비전·해시를
읽기 전용으로 고정한다. Catalog는 Control의 설정 테이블을 잠그거나 변경하지 않는다.
`kakao_report_request.py`의 private work와 redacted
worker request는 별도 모델이다. 임시 DB의 실제 큐 접수는 모델 실행을 뜻하지 않는다.
Runner의 `kakao_report_catalog_client.py`는 Catalog 소켓에서 acceptance pin을
재확인한다. `kakao_report_authorization.py`가 현재 접근과 정확한 Workflow를 검증하고,
`execution_materializer.py`가 같은 학생의 JSON·사진 별칭만 슬롯에 쓴다.
`kakao_report_execution.py`가 결과의 날짜·근거·키를 검사하고 본문 없는
`report-result.json`을 기존 Orchestrator Artifact로 발행한다. 다음 학생은 앞 학생의
결과 또는 실패가 확정될 때만 시작한다. 검증 범위는 연결된 격리 실행이며 운영 preset
발행, 활성화 및 실자료 시험은 별도다.

`kakao_support_bootstrap.py`의 `eomctl control-plane bootstrap-kakao-reports`는 먼저 등록한
`kakao-student-report.v1.yaml`과 정확한 보고서 지침 SHA를 검사하고, 현재 support 기준
preset revision·hash의 모델 후보/PLATFORM/capacity만 재사용한다. 같은 Control 발행/평가
경계를 개념 보강과 공유하지만 서로 다른 role protocol·purpose·Artifact key로 구별한다.
이 명령은 활성 모드·계정·슬롯 상태를 바꾸거나 모델을 실행하지 않는다.

`kakao_report_workspace.py`는 기존 배치에 신청하고, 이력과 현재 권한을 확인한 초안을 읽는다.
누락 또는 연결 미확정 사진과 모델 제안은 원본 연결과 구별한다. 사진 별칭은 해당 초안에서만
유효하고, 읽은 자료의 같은 권한과 포인터를 전송 전에 다시 검사한다. `report_workspace.py`
→ `kakao_report_rpc.py` → API `routers/kakao_reports.py` → Studio `kakao_report_routes.py`와
`static/kakao-reports.js`가 공개 경계다. 이력 인덱스는 0104다. 보고서 초안은 정본 질문
편집이나 PDF 출력을 자동으로 실행하지 않는다.

[검토 채택 설계](../architecture/KAKAO_REPORT_REVIEW_ADOPTION.md)의 첫 경계는
`kakao_report_review.py`의 선택 계약과 `kakao_report_review_selection.py`다. 사람이
확인한 그룹을 정확한 입력·결과와 대조해 원본 occurrence 및 사진 포인터로 해석한다.
`kakao_report_review_evidence.py`는 같은 해석에서 본문 없는 작은 immutable receipt를
구성하고 실제 수락 원본의 행·발신 역할·사진 수신 근거와 다시 대조한다. 사용자 입력을
실제 검토자·시각의 권한 근거로 사용하지 않는다.
Studio의 '검토하고 질문으로 저장'은 기존 API에서 `ADOPT`를 호출한다. 초안 별칭과
수동 확인한 사진만 받고 Catalog가 불변 초안의 결과 해시를 채운다. 정식 저장·수정은 같은
`KakaoQuestionService`가 소유한다. 최초 질문 Artifact에 receipt를, 수정·분할·병합의
후속 Artifact에는 exact receipt 링크를 둔다. `kakao_question_review_store.py`로
학생·정본·사진 근거를 재확인하고, 읽기/출력마다 질문별 해석을 구성한다. 받지 못했거나
별도 보관된 사진은 임의로 채택하지 않는다. 미확정 시각은 UTC로 만들거나 FINAL 사유를
제거하지 않는다. 기존 packet/export/renderer로만 PDF를 발행한다.
격리 증거: `test_kakao_report_adoption_http.py`의 CSV와 사진 수락, 동시 저장,
읽기·편집, 검토용 PDF 다운로드 및 재전송. 이 테스트는 운영 학생 PDF 성공 증거가 아니다.
일반 질문 저장도 DB의 분할·병합 무결성 검사를 거친다. Artifact 발행이 완료됐지만
질문이 여전히 RESERVED라면 `runtime_privileges.py`의 Catalog 역할과 deferred
trigger가 읽는 composition 이력을 대조한다. 권한을 복구해도 동일 요청·Artifact를
재사용하며, 실패/보류가 확인되지 않은 입력을 임의로 다시 등록하지 않는다.
