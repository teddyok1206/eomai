"""Use the official single-item HWPX queue after each variation registers."""

from collections.abc import Callable
from typing import cast

from eom_api_contracts.hwpx import HwpxBuildOptions
from eom_api_contracts.item_variation_execution import ItemVariationRunView, VariationHwpxState
from eom_hwpx_contracts.variation_merge import VariationHwpxDocument, VariationHwpxMergeOrder
from eom_hwpx_manager import HwpxApplicationService, HwpxCapabilityService
from eom_hwpx_manager.errors import HwpxManagerError, HwpxManagerErrorCode
from eom_hwpx_manager.variation_merge_queue import VariationMergeQueue, merge_workspace_id
from eom_identity_service.service import OperatorService
from eom_operator_identity import OperatorStatus, PermissionKey
from eom_operator_identity.errors import IdentityError

from eom_api.errors import ApiError
from eom_api.services.item_variation_runs import ItemVariationRuns, VariationOutputOrder


class ItemVariationDocuments:
    def __init__(
        self,
        runs: ItemVariationRuns,
        hwpx: HwpxApplicationService,
        capability: HwpxCapabilityService,
        operators: OperatorService,
        merge: VariationMergeQueue,
        request_merge: Callable[[VariationHwpxMergeOrder], str],
    ) -> None:
        self.runs, self.hwpx, self.capability, self.operators = runs, hwpx, capability, operators
        self.merge = merge
        self.request_merge = request_merge

    def request_available(self) -> None:
        orders = self.runs.ready_for_output()
        merges = self.runs.ready_for_merge()
        if not (orders or merges) or self.capability.inspect().state != "READY":
            return
        for order in orders:
            self._request(order)
        for run_id, owner in merges:
            self._merge(run_id, owner)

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
        job_id, error = self.runs.merge_pointer(owner, run.run_id)
        state = "FAILED" if error else None
        if job_id is not None:
            job = self.merge.read(job_id, owner=owner, run_id=run.run_id)
            if job is None:
                state, error = "FAILED", "VARIATION_HWPX_RESULT_MISMATCH"
            elif job.status in {"FAILED", "CANCELLED"}:
                state, error = "FAILED", job.error_code or "HWPX_RESULT_INVALID"
            else:
                state = "SUCCEEDED" if job.status == "SUCCEEDED" else "REQUESTED"
        return run.model_copy(
            update={
                "children": tuple(rows),
                "merged_hwpx_state": state,
                "merged_hwpx_error_code": error,
            }
        )

    def _merge(self, run_id: str, owner: str) -> None:
        run = self.runs.get(owner, run_id)
        builds = self.hwpx.read_owned_builds(
            tuple(row.hwpx_build_id for row in run.children if row.hwpx_build_id),
            operator_id=owner,
        )
        ordered = []
        for child in run.children:
            if child.hwpx_build_id is None or child.registration is None:
                return
            row = builds.get(child.hwpx_build_id)
            if row is None or row.item_revision_id != child.registration.item_revision_id:
                self.runs.record_merge(owner, run_id, error_code="VARIATION_HWPX_RESULT_MISMATCH")
                return
            if row.state == "FAILED":
                self.runs.record_merge(owner, run_id, error_code="VARIATION_HWPX_CHILD_FAILED")
                return
            if row.state != "SUCCEEDED":
                return
            if (
                row.validation_state != "PASS"
                or row.output_artifact_id is None
                or row.output_artifact_revision_id is None
                or row.output_sha256 is None
            ):
                self.runs.record_merge(owner, run_id, error_code="VARIATION_HWPX_RESULT_MISMATCH")
                return
            ordered.append(
                VariationHwpxDocument(
                    build_id=row.build_id,
                    item_revision_id=row.item_revision_id,
                    artifact_id=row.output_artifact_id,
                    artifact_revision_id=row.output_artifact_revision_id,
                    sha256=row.output_sha256,
                )
            )
        try:
            job_id = self.request_merge(
                VariationHwpxMergeOrder(
                    run_id=run_id,
                    operator_id=owner,
                    sources=tuple(ordered),
                )
            )
        except HwpxManagerError as exc:
            if exc.code is not HwpxManagerErrorCode.HWPX_BUILDER_UNAVAILABLE:
                self.runs.record_merge(owner, run_id, error_code=exc.code.value)
            return
        self.runs.record_merge(owner, run_id, job_id=job_id)

    def merged_download_id(self, owner: str, run_id: str) -> str:
        job_id, _error = self.runs.merge_pointer(owner, run_id)
        job = self.merge.read(job_id, owner=owner, run_id=run_id) if job_id is not None else None
        if job is None or job.status != "SUCCEEDED":
            raise ApiError(
                409,
                "VARIATION_HWPX_DOWNLOAD_UNAVAILABLE",
                "Merge output unavailable",
                "A validated whole-list HWPX has not completed.",
            )
        return merge_workspace_id(job)
