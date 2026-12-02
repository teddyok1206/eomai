# 자료 검토 HWPX 변환 장애 — 2026-12-02 UTC

## 원인

오전 02:49 UTC에 올라온 HWPX의 원본 Artifact는 정상 등록됐다. 같은 요청은
`OFFICE_DOCUMENT_CONVERSION_RETURNED_FAILURE`로 종료됐고 검토 Workflow/슬롯은 시작되지 않았다.
정본과 실패 기록은 그대로 두고, 권한 있는 읽기 경계에서 정확한 hash를 확인하고 사본만
파일 전용 격리 변환기에 넣었다. PIN된 v3에서 H2Orestart가 정상 `INSIDE_BOTTOM`을
내부 enum 이름으로 읽으려다 예외를 냈고 LibreOffice가 Signal 6으로 종료했다.
이 값은 [한컴의 공개 OWPML 모델](https://github.com/hancom-io/hwpx-owpml-model/blob/main/OWPML/Class/enumdef.h#L3555)
에 정의돼 있다.

쪽 번호 변환만 고친 사본은 PDF를 만들었지만 품질 검사를 통과하지 못했다.
실제 PDF와 같은 356개 수식의 격리 대조에서, 단독 물결/비교 기호 9곳이 양쪽 항을
필요로 하는 StarMath 연산으로 남는 문제를 확인했다. 두 원인은 따로 고쳤다.

## 확인 결과와 범위

- 최종 0.7.14.4 OXT SHA-256:
  `6610dccd362cb9e499fa35a1431a085f9013d77bd4bc83c63351f918faefe62f`.
  동일 원본의 격리 변환에서 86쪽 PDF가 생성되고 기존 StarMath 품질 검사를 통과했다.
  원본의 쪽 번호/수식 속성을 덮어쓰거나 오류 glyph를 숨기지 않았다.
- 최종 OXT의 실제 Java 클래스, Catalog 검토 연결/기존 미리보기와 converter의 기존
  회귀 117건, formatter/linter, 변경 Python 모듈 type 검사와 unit 구문 검사를 통과했다.
- 배포 후보 platform wheel의 RECORD 3,091개를 검증했다. 운영 설치와 대조한 실행 코드
  차이는 자료 검토 intake, 고정 변환기와 profile 3개뿐이다. 격리 설치본 회귀 58건이
  통과했다. wheel SHA-256은
  `d087631cd88ced24e289e350408c8da94b2992a2b1bcaff0e4f32a2570f35c69`다.
- 현재 단일 자료 검토 계약은 최대 32쪽(`PdfDocumentReviewRequest`)이다. 이 86쪽
  변환 성공은 전체 검토 처리의 증거가 아니다. 지원 범위로 나눠 제출하거나 별도 큰 문서
  검토 설계가 필요하다. 문서를 몰래 자르거나 계약 상한을 바꾸지는 않았다.
- 프로그램이 지원하던 다른 레이아웃, 수식과 기존 품질 검사, 단일/짝 검토 계약을
  유지한다. 새 review profile만 반영 대상으로 잡았다. 기존 preview, 학습, Graph,
  작업 슬롯은 바꾸지 않았다. 별도 체크가 필요한 양면 제본의 쪽 번호 정렬을 이번 변경에서
  개선했다고 주장하지 않는다.
- 이 기록은 소스와 격리 원본 확인이다. 운영 서비스 전환, 실제 새 검토 Workflow 또는
  모델 실행은 아직 하지 않았다. 운영 반영은 기존 보호 설치 절차와 서비스 계정
  검증을 거친 후 별도로 기록한다.
