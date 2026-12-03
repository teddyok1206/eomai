# KakaoTalk 주기 수집

실제 배포 증거는 [체크포인트](../operations/KAKAO_ARCHIVE_IMPLEMENTATION_CHECKPOINT.md),
정본 설계는 [수집 실행 경계](../architecture/KAKAO_COLLECTION_EXECUTION_BOUNDARY.md)다.
개별 방 수명주기·브라우저·소스 수락은 [KakaoTalk 수집](kakao-collection.md)이 안내한다.

- `room_list_observation.py`는 exact 채널 목록에서 내부 방 key와 스크롤/로딩 표시만 읽고,
  같은 목록 상태가 재확인됐을 때 화면 절반 이내의 스크롤을 지원한다. 로딩 표시가 없거나
  물리적으로 바닥에 도착한 사실 자체로 범위를 완료하지 않는다.
  `room_list_probe.py`는 root의 프로필·채널·시간 pin이 있을 때만 최대 24개 aggregate를
  관측한다. V1 arm은 유지한다. V4 샘플은 고정 UI 범위 단서와 거절 코드를 남기며, 기존
  목록 마커가 없을 때만 같은 부모 아래의 기존 방 ID 쌍으로 읽기 전용 후보를 찾는다. 그
  후보와 기존 마커를 구분하고 실패에는 고정 구조 집계만 남긴다. AUTO 목록·스크롤 거절은
  이전과 같고 제목·대화·URL·방 key는 기록하지 않는다. 실방 목록 채택이나 수집 인가가 아니다.
  V5의 `room_list_structure.py`는 표식이 0개인 화면의 제목 주변, 스크롤 영역 및 반복 행을
  고정 어휘로만 집계한다. 브라우저를 다시 열지 않아도 새 보호 arm을 대기하다 받아들인다.
  별도 2.0 arm의 `room_list_scroll.py`는 확인된 MANUAL run의 유일한 상담 목록만 한 번
  내린다. 다른 주소의 탭도 하나라도 열려 있으면 `room_list_probe.py`가 스크롤을 거절한다.
  `room_list_scroll_operator.py`는 보호된 현재 화면 연결과 실행을 대조해 명령을
  발급하고, probe는 exclusive claim 및 위치 영수증을 남긴다. 주기 수집, 방 목록 채택,
  기존 읽기 arm이나 AUTO 목록 스크롤을 바꾸지 않는다.
- `auto_inventory_command.py`는 만료가 있는 private AUTO INVENTORY command다.
  `auto_browser_command.py`와 `kakao_browser_runtime.py`가 기존 room V1/V2와 같은
  fence별 단일 명령 파일을 사용한다. `auto_inventory_browser.py`는 검증된 설치 adapter를
  선택하지 못하면 Chromium과 workspace 생성 전에 거절한다. 검증된 테스트 분기는 현재
  목록만 읽고 다운로드를 끈다. scope 작업 전후 exact 채널을 재검사하며, 공식 계정
  화면 이동은 목록 원본 대신 실패 제안을 남긴다. 운영에서 이 경로를 새로 dispatch한 것은 아니다.
  `room_list_traversal.py`는 설치된 scope driver에서 시작/활성 scope/경계 겹침/명시적 EOF를
  검증하고 두 회차가 끝난 경우에만 고정 파일을 제출한다. 공식 필터 driver는 실방 검증
  전에는 등록되지 않는다. 새 방 근거의 V3 수집 명령은 목록에서 확인한 scope에 대해 같은
  순회기를 사용한다. scope와 방 ID를 다시 확인한 뒤 기존 한 방 열기만 사용한다. V1
  목록 명령은 기존 활성 목록 탐색으로 남아 있고, 수동/popup에는 범위 선택을 추가하지 않는다.
- `kakao_periodic_plan.py`는 두 독립 순회의 scope별 방 집합 일치를 검사한다. complete
  C1 inventory, exact Artifact pointer와 정책을 UTC 창의 계획에 고정한다.
  `kakao_periodic_publication.py`는 같은 창에 같은 계획만 기존 Artifact owner로 발행한다.
- `room_inventory_observation.py`는 두 순회를 고정 C1 command fingerprint에 묶는 private
  wire schema다. `kakao_roster_inventory.py`는 exact 프로필 fence/채널/scope와 순회를
  대조한다. 이 값은 활동 중인 세션이나 실제 채널 관측 범위를 스스로 인가하지 않는다.
  `kakao_room_service.py`는 provider digest를 기준으로 기존 Room ID를 유지하고, 처음
  발견된 방에는 수동·목록이 공통으로 사용할 정본 ID를 계산한다.
  `kakao_roster_inventory_publication.py`는 순회 원본 한 파일과 C1 inventory 한 파일을
  기존 Artifact owner로 발행하고 같은 binding 잠금에서 새 방만 일괄 채택한다. 새 방은
  미연결 상태이며 방별 원본 사본을 만들지 않는다. 같은 revision 재조회는 동일 Artifact와
  Room ID다. 목록 원본은 수동 실행 증거가 아니다. 나중에 확인한 최초 수동 원본은
  `kakao_capability_service.py`가 별도로 참조하고 기존 방의 최초 근거는 보존한다.
- `publish_staged_roster_inventory`는 완료·현재 인가된 원 attempt가 제출한 고정 파일을
  기존 `KakaoCaptureOutputReader`로 읽는다. 발행 I/O 전에 원 epoch/채널/만료/권한을 확인하고,
  그 기한 안에 끝난 원래 증거의 늦은 회수를 허용한다. 읽기 가능 여부는 권한이나 종료 증명이 아니다.
- `kakao_roster_run_service.py`는 0107의 별도 목록 run과 승인 Artifact를 소유한다.
  연결 버전·채널·정책·프로필·scope capability를 고정한다. `kakao_one_roster_collection.py`는
  기존 MANUAL/AUTO 배타 예약 및 OS 종료 확인을 재사용한다. 같은 호출은 같은 browser/command를
  되찾고, 종료한 뒤에만 보호된 scope 목록 또는 C1 인증 거절을 인정한다. 상태 조회는 다시
  dispatch하지 않는다. 0109의 due run은 UTC 창 시작을 고정한다.
- `kakao_scheduled_roster.py`는 `PERIODIC`에서 보호된 설치 핀을 모두 제공할 때만
  Catalog loop에 연결한다. 현재 승인·관리자 권한을 확인하고 같은 UTC 창을 한 번 예약한다.
  기존 방/열린 창/완료 목록을 먼저 처리하며 이미 프로필을 얻은 목록만 같은 실행으로 회수한다.
  시각·승인 변경은 기존 실제 종료 경계를 사용한다. 설치 승인 파일을 바꿔도 마지막 인증
  거절을 넘길 수 없다. `kakao_scheduled_roster_recovery.py`는 0111의 명시적 영수증을
  확인하고 다음 유효 UTC 구간만 허용한다. 과거 예약은 그대로다.
  이 코드는 실제 provider 범위 승인 발급이나 설치 활성화 증거가 아니다.
- `kakao_roster_room_capabilities.py`는 채택 inventory를 한 번 대조한 뒤 room ID별로
  목록 기반 private capability를 기존 acceptance owner에 발행·재조회한다. 새 방은 수동
  proof인 것처럼 취급하지 않는다. 실제 방 접근 여부·CSV 범위·사진 판단은 기존 recorder의
  책임으로 남는다. `kakao_collection_authorization.py`가 periodic key와 실제 run link가
  있는 경우에만 이 근거를 실행에 허용한다. V2 방 근거는 정확한 목록 포인터와 확인된 scope IDs를
  고정하고, 방 명령은 현재 인가된 Artifact에서만 읽어 V3를 만든다. 공개 요청에서 받지 않는다.
- `kakao_periodic_window_service.py`는 최초 plan 접수에서 완전 목록 bytes의 방 순서 및
  정책의 UTC 창을 대조한다. 실행 중에는 같은 파일을 방마다 읽지 않는다.
- `kakao_roster_periodic_promotion.py`는 종료 후 채택한 exact 목록으로 원 UTC 창을 복구한다.
  `KakaoRosterRunService.load_completed`가 저장된 원 명령과 두 회차 증거를 해석한다.
  현재 관리자 권한으로 방별 capability를 조금씩 준비하며, 중단 뒤 이미 저장된 receipt를
  한 번에 찾아 건너뛴다. 별도 실행 큐나 Studio 세션을 만들지 않고 기존 plan owner에 넘긴다.
  `kakao_collection_continuation.py`의 `PERIODIC` idle 경로에서만 완성 계획이 없는 목록을
  선택한다. 완료 목록 복구 자체는 새 목록 예약이나 사이트 접속을 하지 않는다.
- `kakao_periodic_window_service.py`는 0106의 window cursor 및 방별 기존 run link를
  소유한다. 0108은 새 창을 원 목록 run에 불변 연결해 승인 철회가 대기 중인 방의 실행에도
  적용되게 한다. 기존 창은 기존 해석을 유지한다.
  profile STOPPED 및 기존 queue idle일 때만 `PERIODIC` 조립이 창을 고른다. 방별 실행과
  링크는 같은 transaction으로 접수한다. 매 효과 전 현재 권한·채널·정책·adapter·계획 pin을
  확인한다. NAS 읽기, 브라우저 시작, 결과 채택은 window 잠금 안에서 실행하지 않는다.
- 기존 room run의 종료가 증명되면 다음 순번으로 이동하고, 누락이 있으면 PARTIAL이다.
  인정된 provider 인증 거절은 같은 순번에서 멈춘다. 0110의 Cursor resume은 현 owner의
  명시적 명령과 원래 실패 이후에 열고 정상 종료한 같은 profile·채널의 정식 방 확인을
  요구한다. 기존 실패와 완료 순번을 바꾸지 않고 다음 인증 회차를 예약 가능한 상태로
  연다. 같은 window/version 요청은 저장 receipt를 반환하고 하나의 MANUAL lease는
  재사용하지 않는다. `catalog-kakao-periodic-recovery-v1`은 기존 API peer에서 현재
  window 조회와 명시적 재개만 노출한다. Studio의 `kakao-periodic-recovery.js`는
  새 방 확인이 수락되고 원격 창을 닫은 뒤 재개 버튼을 연다. 응답이 불명확하면 탭이
  동일 명령을 보존하지만 스스로 전송하지 않는다. 비활성 설치에서는 기능이 숨겨진다.
  목록 예약의 거절은 `catalog-kakao-roster-recovery-v1`로 같은 패널에 표시한다.
  scope 승인과 실제 재접근 영수증은 분리하고, 공유 proof 검증은 기존 MANUAL 방 확인과
  같은 profile의 정상 종료를 요구한다. 실방 필터·끝 표시 및 실제 활성화 검증은 남았다.
  목록 기반 단일 방은 이제 격리에서 기본 목록 밖까지 찾아 CSV 수신을 확인했다. 실제
  Kakao 필터 adapter를 등록하지 않았으므로 현재 운영 범위를 넓힌 것은 아니다.
  운영 ONE_ROOM을 이 소스만으로 바꾸지 않는다.
