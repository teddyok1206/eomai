# KakaoTalk 주기 수집

실제 배포 증거는 [체크포인트](../operations/KAKAO_ARCHIVE_IMPLEMENTATION_CHECKPOINT.md),
정본 설계는 [수집 실행 경계](../architecture/KAKAO_COLLECTION_EXECUTION_BOUNDARY.md)다.
개별 방 수명주기·브라우저·소스 수락은 [KakaoTalk 수집](kakao-collection.md)이 안내한다.

- `room_list_observation.py`는 exact 채널 목록에서 내부 방 key와 스크롤/로딩 표시만 읽는다.
  끝에 도착하거나 로딩 표시가 없다는 사실만으로 범위를 완료하지 않는다.
  `room_list_probe.py`는 root의 프로필·채널·시간 pin이 있을 때만 최대 24개 aggregate를
  관측한다. 제목·대화·URL·방 key는 기록하지 않는다. 실방 목록 채택이나 수집 인가가 아니다.
- `kakao_periodic_plan.py`는 두 독립 순회의 scope별 방 집합 일치를 검사한다. complete
  C1 inventory, exact Artifact pointer와 정책을 UTC 창의 계획에 고정한다.
  `kakao_periodic_publication.py`는 같은 창에 같은 계획만 기존 Artifact owner로 발행한다.
- `room_inventory_observation.py`는 두 순회를 고정 C1 command fingerprint에 묶는 private
  wire schema다. `kakao_roster_inventory.py`는 exact 프로필 fence/채널/scope와 순회를
  대조한다. 이 값은 활동 중인 세션이나 실제 채널 관측 범위를 스스로 인가하지 않는다.
  `kakao_room_service.py`의 provider digest는 확인 경로와 무관한 기존 정본 ID로 해석한다.
  `kakao_roster_inventory_publication.py`는 모든 방이 resolve됐을 때 순회 원본 한 파일과
  논리 room ID로 된 C1 inventory 한 파일을 기존 Artifact owner로 발행한다. 같은 revision의
  재조회는 같은 Artifacts를 사용하며 대화·파일명·학생 이름을 관측 증거에 담지 않는다.
- `kakao_periodic_window_service.py`는 0106의 window cursor와 방별 기존 run link를 소유한다.
  profile STOPPED 및 기존 queue idle일 때만 `PERIODIC` 조립이 창을 고른다. 방별 실행과
  링크는 같은 transaction으로 접수한다. 매 효과 전 현재 권한·채널·정책·adapter·계획 pin을
  확인한다. NAS 읽기, 브라우저 시작, 결과 채택은 window 잠금 안에서 실행하지 않는다.
- 기존 room run의 종료가 증명되면 다음 순번으로 이동하고, 누락이 있으면 PARTIAL이다.
  인정된 provider 인증 거절은 같은 순번에서 멈춘다. 현재 slice에는 새 카카오 인증 후
  재개, 실방 roster worker 접수 및 새 방의 자동 등록→실행 capability, 주기 신호·승인의
  운영 연결이 포함되지 않는다. 특히 legacy manual capability는 최초 수동 확인 증거를
  사용하므로 새 `SOURCE_VERIFIED` 방을 현재 수동 수집기로 인가하지 않는다. 운영
  ONE_ROOM을 이 소스만으로 바꾸지 않는다.
