"""Public input DTOs reuse the Catalog-owned bounded capture contract."""

from eom_catalog_contracts.kakao_capture_intake import (
    ConfirmKakaoManualCapture,
    KakaoManualCapturePage,
    KakaoPhotoCheckResult,
    KakaoPhotoCheckSelection,
)
from eom_catalog_contracts.kakao_supervised_intake import (
    AdoptSupervisedSource,
    AdoptSupervisedSourceResult,
    SupervisedSourcePage,
    SupervisedSourceScope,
)

__all__ = [
    "AdoptSupervisedSource",
    "AdoptSupervisedSourceResult",
    "ConfirmKakaoManualCapture",
    "KakaoManualCapturePage",
    "KakaoPhotoCheckResult",
    "KakaoPhotoCheckSelection",
    "SupervisedSourcePage",
    "SupervisedSourceScope",
]
