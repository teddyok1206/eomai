# 등록 문항 인쇄 배점 복원 (2026-11-27 UTC)

- `835c69595ccb9f73855431e42e30eb222ee8bd55`: Catalog/HWPX 설치본으로
  운영 승인본 73건(기출 61, 외부 12)을 동일한 Item의 새 현재 승인판으로 등록했다.
  3건을 먼저 등록한 뒤 같은 검증된 범위의 나머지 70건에 적용했다. 독립 재조회
  `SCORE_SCOPE_REVALIDATED 73 previously_applied 73`, `SCORE_VERIFIED 73 TARGET 73`:
  새 배점과 본문 표기, 새 content SHA, 이전 content SHA, 현재 승인 상태가 일치했다.
- `d81ace3e03d9b7ae3f9ec226676e4238b9159311`: 07:25 UTC Catalog/API/Studio의
  조회·편성 릴리스를 활성화했다. 운영 역할의 읽기 전용 검증에서 기출 DB 61건과
  외부 DB 11건의 현재판을 확인했다. 이전판과 수정판의 편성 pin 144개를 동일한
  published Graph에서 재인가했다. revision/hash로 명시한 기출 과거 조회는 원래 판을
  돌려준다. HTTPS가 새 릴리스의 Studio 자산을 제공하는 것도 대조했다.
- 외부 1건은 현재판 배점 복원은 완료됐으나 현재 Graph의 회원이 아니다. 새 Graph
  발행, 풀이 재실행, 임베딩 변경, 이전 편성·인쇄 이력의 재작성은 하지 않았다.
- disposable PostgreSQL 및 집중 테스트 87건, 격리 Chromium DB/Excel 흐름, 패키지
  설치 검증이 통과했다. 추가 OpenAPI 검사에서 출제 준비 POST의 `Idempotency-Key`
  기대값은 이전 설치 기준에서도 동일하게 불일치하며 이 배점 범위에서는 변경하지 않았다.
