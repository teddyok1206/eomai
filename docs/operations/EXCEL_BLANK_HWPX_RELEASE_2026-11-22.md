# Excel 빈 자리 HWPX 출력 운영 반영

2026-11-22 15:17 UTC, release source
`452e32d8e069d2cc4e31305da50b8c346bb2f247`.
Excel의 저장된 빈 자리만 출력할 때 편집 가능한 한 문항 HWPX로 치환한다.
기존 배치·사용 이력과 미완성 인쇄 기록 차단은 그대로다. DB migration,
Builder/Web/API wheel 교체, 출제 프롬프트 또는 GPU 런타임 변경은 없다.

- 격리 clean source에서 공식 build-only 검증과 wheel RECORD 검사 통과. 기존
  `da5c8e32` platform wheel을 실제 설치 파일과 대조했고, 새 파일 차이는 관련
  platform 모듈 다섯 개뿐이다. 설치 후 platform wheel 멤버 2,943개 일치.
- 교체 전 HWPX 미완료 빌드 0건 확인. Catalog·HWPX Manager만 재기동했다.
  두 소켓과 서비스 active, API readiness 200, Studio HTTPS 로그인 접속 200 확인.
- 첫 적용은 설치 후 확인 명령에 잘못된 포인터 타입을 지정해 이전 wheel로 복구했다.
  복구 후 readiness를 확인하고, 수정한 확인 명령을 기존 Manager 계정으로 미리
  실행해 음성/양성 원인을 구분한 뒤 같은 배포본을 적용했다. 활성화 후 Manager가
  승인된 빈 HWPX 포인터·크기·해시를 다시 검증했다.
- 회귀 139건 통과. 기존 운영 Builder와 NAS의 최종 빈 양식으로 별도 작업 공간에서
  앞뒤 빈 양식이 낀 합본을 생성하고 독립 검증했다. 이는 운영 GUI에서 사용자 계정으로
  새 출력을 제출한 증거는 아니다.

이전 wheel과 최종 wheel은 root 전용
`/var/lib/eom-excel-blank-hwpx-release-452e32d8-v2`에 보관한다.
설계: [Excel 빈 자리의 한글 출력](../architecture/EXCEL_BLANK_HWPX_DELIVERY.md).

## 2026-11-23 후속 운영 검증

- 운영 경로가 두 단계에서 이전 코드를 읽고 있었다. Catalog의 별도 package pin이
  `CONTENT_DELIVERY_UNFILLED_PLACEMENTS`를 냈고, Catalog를 정렬한 뒤에도 재시작하지
  않은 API가 메모리의 과거 입력 검사로 실제 빈 자리를 다시 거부했다. 이전·현재
  Catalog 설치본을 동일한 disposable DB 입력으로 대조했다. 현재 후보는 빈 자리
  포함 순서, 동일 요청 재조회와 신규 build 분리를 보존한다.
- 같은 기존 출력 범위는 50자리였다. 14번째 저장 위치는 빈 자리가 아니라 기출
  revision이고 제목·고유번호가 표시 메타데이터에 없었다. 실제 실패 위치는
  먼저 2번째 그림(표시 치수와 해시로 확인한 실제 PNG 치수 불일치), 그 다음
  16번째 구형 HWP(Java와 V1 변환기 pin 불일치), 이어서 V1 보존 검사에서 17번째
  HWP였다. 기존 기록의 상태와 문항 정본은 변경하지 않았다.
- `4e6c974994e8ea85b9051e0a346a7b45e029690b`의 보호된 Platform·Builder 후보로
  실패 요청의 원래 파일을 로컬 격리 진단에서 다시 처리했다. PNG는 입력 준비에서
  실제 픽셀 크기를 읽고, HWP는 별도 schema/protocol의 reviewed V2 번들
  `288cfcea0106fb5ad70ec10210605ab9ba86464107243cd083494763ba4765c0`에 고정했다.
  50자리 → 50섹션이 성공하고 별도 Manager 검증이 같은 SHA-256을 확인했다.
  이 진단은 운영 DB에 새 결과를 게시하거나 기존 build를 재실행하지 않았다.
- Catalog·Manager·고정 Builder가 읽는 경로를 별도 설치 prefix로 반영했다.
  API의 인증 코드와 유사도 QUERY 소유자의 런타임은 유지해야 한다. QUERY가
  유효하다고 인정하는 API unit에는 drop-in이 없어야 하므로, API의
  HWPX-only 설치 경로를 본래 보호된 fragment에 지정하고 인증 코드 import가
  기존 경로임을 별도로 검사한다. 운영 재시작과 실제 다운로드 결과는 아래
  체크포인트에서 별도 기록한다.

04:57 UTC 운영: API·Catalog·HWPX Manager, 기존 유사도 QUERY owner active.
Studio HTTPS 로그인 페이지 200. QUERY 인증 경계를 유지하기 위해 API의
HWPX 패키지만 선택하는 배치로 분리했으며 API 인증 코드나 계정은 그대로다.
사용자가 보는 기존 실패는 보존한다. 실제 Studio 재제작/다운로드는 새 요청
확인 전까지 미검증이다. 이전 확정 거절을 계속 재시도시키는 Web 수정 후보
`035cf070`은 브라우저 테스트를 통과했으나 현재 세션을 보존하려고 적용하지
않았다. disposable DB는 검증 후 정리했다.
