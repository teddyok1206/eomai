"""Use the official single-item HWPX queue after each variation registers."""

from typing import cast

from eom_api_contracts.hwpx import HwpxBuildOptions
from eom_api_contracts.item_variation_execution import ItemVariationRunView, VariationHwpxState
from eom_hwpx_manager import HwpxApplicationService, HwpxCapabilityService
from eom_hwpx_manager.errors import HwpxManagerError, HwpxManagerErrorCode
from eom_identity_service.service import OperatorService
from eom_operator_identity import OperatorStatus, PermissionKey
from eom_operator_identity.errors import IdentityError

from eom_api.services.item_variation_runs import ItemVariationRuns, VariationOutputOrder


class ItemVariationDocuments:
    def __init__(
        self,
        runs: ItemVariationRuns,
        hwpx: HwpxApplicationService,
        capability: HwpxCapabilityService,
        operators: OperatorService,
    ) -> None:
        self.runs, self.hwpx, self.capability, self.operators = runs, hwpx, capability, operators

    def request_available(self) -> None:
        orders = self.runs.ready_for_output()
        if not orders or self.capability.inspect().state != "READY":
            return
        for order in orders:
            self._request(order)

    def _request(self, order: VariationOutputOrder) -> None:
        try:
            operator = self.operators.inspect_operator(order.operator_id)
        except IdentityError:
            operator = None
        if (
            operator is None
            or operator.status is not OperatorStatus.ACTIVE
            or operator.must_change_password
            or PermissionKey.HWPX_BUILD_CREATE not in operator.effective_permissions
        ):
            self.runs.record_output(order, error_code="VARIATION_OPERATOR_INELIGIBLE")
            return
        try:
            build, _created = self.hwpx.request_build(
                order.registration.item_revision_id,
                renderer="auto",
                options=HwpxBuildOptions(
                    document_profile="item-revision-auto",
                    item_number=order.ordinal,
                ).model_dump(mode="json"),
                operator_id=order.operator_id,
                idempotency_key=order.key,
            )
        except HwpxManagerError as exc:
            if exc.code is not HwpxManagerErrorCode.HWPX_BUILDER_UNAVAILABLE:
                self.runs.record_output(order, error_code=exc.code.value)
            return
        if (
            build.item_revision_id != order.registration.item_revision_id
            or build.item_id != order.registration.item_id
            or build.created_by_operator_id != order.operator_id
        ):
            self.runs.record_output(order, error_code="VARIATION_HWPX_RESULT_MISMATCH")
            return
        self.runs.record_output(order, build_id=build.build_id)

    def observe(self, owner: str, run: ItemVariationRunView) -> ItemVariationRunView:
        builds = self.hwpx.read_owned_builds(
            tuple(row.hwpx_build_id for row in run.children if row.hwpx_build_id),
            operator_id=owner,
        )
        rows = []
        for row in run.children:
            if row.hwpx_build_id is None or row.registration is None:
                rows.append(row)
                continue
            build = builds.get(row.hwpx_build_id)
            if (
                build is None
                or build.item_id != row.registration.item_id
                or build.item_revision_id != row.registration.item_revision_id
                or (
                    build.state == "SUCCEEDED"
                    and (build.validation_state != "PASS" or build.output_sha256 is None)
                )
            ):
                rows.append(
                    row.model_copy(
                        update={
                            "hwpx_build_id": None,
                            "hwpx_error_code": "VARIATION_HWPX_RESULT_MISMATCH",
                        }
                    )
                )
                continue
            rows.append(
                row.model_copy(
                    update={
                        "hwpx_state": cast(VariationHwpxState, build.state),
                        "hwpx_error_code": build.failure_code,
                    }
                )
            )
        return run.model_copy(update={"children": tuple(rows)})
