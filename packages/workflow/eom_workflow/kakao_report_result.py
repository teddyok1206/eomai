"""Optional Kakao payload; ordinary Workflow startup imports only its result header."""

from eom_kakao_archive_contracts.report_coupling import KakaoReportCouplingResult

from .models import KakaoReportRoleResultHeader


class KakaoReportRoleResult(KakaoReportRoleResultHeader):
    output: KakaoReportCouplingResult
