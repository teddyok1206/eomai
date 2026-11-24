"""Reviewed bootstrap for the Graph-backed single-item Execution Preset."""

from __future__ import annotations

import hashlib
import re
import stat
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Literal

import yaml
from eom_identifiers import canonical_json_bytes
from eom_workflow import ExecutionPresetRevision, ExecutionPresetRevisionV2
from eom_workflow.control_schemas import validate_control_contract
from jsonschema import ValidationError as JsonSchemaValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from eom_orchestrator.control_artifacts import ControlArtifactPublisher
from eom_orchestrator.control_models import (
    ExecutionBundleRevisionRecord,
    ExecutionPresetEvaluationRecord,
    ExecutionPresetRecord,
    ExecutionPresetRevisionRecord,
)
from eom_orchestrator.control_service import ControlPlaneError, compute_control_document_hash
from eom_orchestrator.database import build_session_factory, transaction
from eom_orchestrator.preset_lifecycle import (
    create_execution_preset_draft_v2,
    execution_preset_policy_sha256,
    record_execution_preset_evaluation,
    release_execution_preset,
)
from eom_orchestrator.settings import Settings

MAX_MANIFEST_BYTES = 64 * 1024
EXPECTED_ROLES = ("authoring", "image", "item_management", "review")
EXPECTED_V7_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_4d9b9032a2212992e50bfb83e076776e",
        "image": "instrrev_5465e863ee8c5bc7186449a9d5953ced",
        "review": "instrrev_3868d73bc11ebfb17067ab51e4f44759",
        "item_management": "instrrev_c7df93dbbc2d8dca23d633c75b6219e9",
    }
)
EXPECTED_V7_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:2ecc15cfa8309843c9dd6b8528471602f7fc506a99c0f982726e8c8aa4c3d2ce",
        "image": "sha256:7f9f1c9eb5dee44ef76981b04121f1a689a849e8388051f266c4d0ea80cd74ca",
        "review": "sha256:5613e757e33555695ee3b3536e24744d33b940c6fb14bc489ee62992d9c06cdb",
        "item_management": (
            "sha256:c5af5ca1137f1ef2c2e724e3a3692178d6d48eeee7eac8f293d7014e67ec156a"
        ),
    }
)
EXPECTED_V8_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_7e9b2a26f7ef365568f42d464dd19288",
        "image": "instrrev_bf74d32e4fd504ceffac0a55b9c7612d",
        "review": "instrrev_84c074615116dc103e98d8c05f57ae89",
        "item_management": "instrrev_d9d4df3d43f4e5678eec0ce04b215ab8",
    }
)
EXPECTED_V8_BASE_INSTRUCTION_BUNDLE_IDS = MappingProxyType(
    {
        "authoring": "instrbundle_7bcd83d35c6ac27021fb5fcd8d9065a4",
        "image": "instrbundle_f536a34f517207e39abd32d469a4e834",
        "review": "instrbundle_713c412dfd049dfdaa8b2bbe961eeda8",
        "item_management": "instrbundle_bea9c5397ee3b8069d3ee9ef74418a37",
    }
)
EXPECTED_V8_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:30defef4703364a81ba8ae50101216238bef8e9f691d056b6efd29ee75c141cd",
        "image": "sha256:7f9f1c9eb5dee44ef76981b04121f1a689a849e8388051f266c4d0ea80cd74ca",
        "review": "sha256:c6afe8fe84c2a0776765d316ef089dd216eeb15c968b78155a3a9c771e77e1c3",
        "item_management": (
            "sha256:c5af5ca1137f1ef2c2e724e3a3692178d6d48eeee7eac8f293d7014e67ec156a"
        ),
    }
)
EXPECTED_V9_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_839b244faddefda6199bbe361a4ff8a2",
        "image": "instrrev_721829a87e6048d2096611407a28dbba",
        "review": "instrrev_73f07339500f5e7f008fa29be5e77a82",
        "item_management": "instrrev_da71ff515300d075d0acfa9ff0283b7e",
    }
)
EXPECTED_V9_BASE_INSTRUCTION_BUNDLE_IDS = EXPECTED_V8_BASE_INSTRUCTION_BUNDLE_IDS
EXPECTED_V9_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:b69abc29477482e290d63360ddfbb4699f775d5f97fa2eed37197f97df20cf0d",
        "image": "sha256:342f9e90057557a59433e4b4c2e54498af26a4e47f905ee9df71b4d001b3e609",
        "review": "sha256:723fb4b1f7e7987be1b98389cbb0ecf12dce0cced2c262023446534459ce1625",
        "item_management": (
            "sha256:8ba95a2d3dbad009d04dd7aee122a1b592429cebee08fa738fe26798ce1194ed"
        ),
    }
)
EXPECTED_V10_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_4461aab9c805e6d0ebba20221f5ff106",
        "image": "instrrev_bf70df3ccaba7fbd7914ceaeab0668d0",
        "review": "instrrev_49e3e2b33cf9cacd577776b09f8ba5ae",
        "item_management": "instrrev_b605d7ca148a0172c0818501fc5f16ed",
    }
)
EXPECTED_V10_BASE_INSTRUCTION_BUNDLE_IDS = EXPECTED_V9_BASE_INSTRUCTION_BUNDLE_IDS
EXPECTED_V10_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:b69abc29477482e290d63360ddfbb4699f775d5f97fa2eed37197f97df20cf0d",
        "image": "sha256:4641d2fdeb7d78431d2b00190c117c6b27433e02f14c3750a89fbefbde0cdfb2",
        "review": "sha256:723fb4b1f7e7987be1b98389cbb0ecf12dce0cced2c262023446534459ce1625",
        "item_management": (
            "sha256:8ba95a2d3dbad009d04dd7aee122a1b592429cebee08fa738fe26798ce1194ed"
        ),
    }
)
EXPECTED_V11_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_4f9222ae43e2888182d5638485ce5571",
        "image": "instrrev_0a2cf0ffb0f68d573534f1777b4504a8",
        "review": "instrrev_ad5bda678de0e23872c75a72cfdd5a32",
        "item_management": "instrrev_7ccd6d6c1b36ba5c12370bc3d460a559",
    }
)
EXPECTED_V11_BASE_INSTRUCTION_BUNDLE_IDS = EXPECTED_V10_BASE_INSTRUCTION_BUNDLE_IDS
EXPECTED_V11_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:a638fc707723770b85222c8eae8321f0a65373613b0a2c1f9b0250235a7ed913",
        "image": "sha256:4641d2fdeb7d78431d2b00190c117c6b27433e02f14c3750a89fbefbde0cdfb2",
        "review": "sha256:9b7f5d27d5f08b82e39572bd3f42e30b38b0513294e619859ba4026042941682",
        "item_management": (
            "sha256:8ba95a2d3dbad009d04dd7aee122a1b592429cebee08fa738fe26798ce1194ed"
        ),
    }
)
EXPECTED_V12_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_f6b5237c9e635e3aba9d33f41369b8e3",
        "image": "instrrev_c9e473bc085a1b878afc2dc9a72ee788",
        "review": "instrrev_11820f6f455fc43286c2c65b3832cb0b",
        "item_management": "instrrev_5d5eec49d02f10eb629e2440a9e495fd",
    }
)
EXPECTED_V12_BASE_INSTRUCTION_BUNDLE_IDS = EXPECTED_V11_BASE_INSTRUCTION_BUNDLE_IDS
EXPECTED_V12_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:5f4f4310e89425ca9068b6702ff37304af667eb31447445c2e5aba5d63981a70",
        "image": "sha256:8beaab8891e74a32fbd739f26f8ba1c8da562dc7d2cef69ef6b8de2727e8c361",
        "review": "sha256:1b930e0dd1a5f4cb0b24877e4243c29b73c5110d0fa312b770529cfa703e794f",
        "item_management": (
            "sha256:6bb460e4acab7d78f0ccd4b952f044261660e7c5f280a3c8019dfd3cc09868c4"
        ),
    }
)
EXPECTED_V13_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_a9534d5257bd2b296284c7b03b5e0d6b",
        "image": "instrrev_de46a725c0669895800f39a85dd49570",
        "review": "instrrev_753cf196875a8727bdaac95352a2b692",
        "item_management": "instrrev_a14c34553e29458a44e68c909a13d9bf",
    }
)
EXPECTED_V13_BASE_INSTRUCTION_BUNDLE_IDS = EXPECTED_V12_BASE_INSTRUCTION_BUNDLE_IDS
EXPECTED_V13_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:bc7e896e4910eb3328cfc2c8594a03b796cbc13fc315148e52b02eaee1a9c1aa",
        "image": "sha256:8beaab8891e74a32fbd739f26f8ba1c8da562dc7d2cef69ef6b8de2727e8c361",
        "review": "sha256:318c24577678f72790985174ada155f6a11474799c658a54929db233fd9e05ed",
        "item_management": (
            "sha256:6bb460e4acab7d78f0ccd4b952f044261660e7c5f280a3c8019dfd3cc09868c4"
        ),
    }
)
EXPECTED_V14_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_962c3376a767113a6467b20038f92d1e",
        "image": "instrrev_ba147748d79ebf929979cba963afec20",
        "review": "instrrev_5fea0e7c90c9c925c494afa2babd29b8",
        "item_management": "instrrev_e3739f17cd6f72c6ee5f9d10b3cc6a04",
    }
)
EXPECTED_V14_BASE_INSTRUCTION_BUNDLE_IDS = EXPECTED_V13_BASE_INSTRUCTION_BUNDLE_IDS
EXPECTED_V14_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:f6019d8e13c8887bce76adbf183eaa5aa13bf014a749fcddfb97fa349dc3be0b",
        "image": "sha256:18ad7994b5d84bb395be1dddc40f3fde6d6637419926f1a7a59c8e8e6ec527e1",
        "review": "sha256:616b46ceb031c3044242597422c93e5538ab3caebaa16ea5d4650a01725f2898",
        "item_management": (
            "sha256:9482b7380920b1f0ffcdbca342e66a1c3797962beaa4d37d8d54eadcc30bdcd8"
        ),
    }
)
EXPECTED_V15_BASE_INSTRUCTION_BUNDLE_REVISION_IDS = MappingProxyType(
    {
        "authoring": "instrrev_a40ff14a7c1ffa4267a472f44132a5c4",
        "image": "instrrev_bcb93654a5a7c27b7607b4191ab8ce81",
        "review": "instrrev_1d7a645780b664dc51a0de6de7bd780a",
        "item_management": "instrrev_43ab0b6410412523d178fa14ac6a6b0d",
    }
)
EXPECTED_V15_BASE_INSTRUCTION_BUNDLE_IDS = EXPECTED_V14_BASE_INSTRUCTION_BUNDLE_IDS
EXPECTED_V15_BASE_INSTRUCTION_MEMBER_SHA256S = MappingProxyType(
    {
        "platform": "sha256:5a3cfab6dc1c195ebc93cb13c7549cd31ea30f6229a4b134bed818d9dd69271b",
        "authoring": "sha256:68713e96bb75004d75b3f259472057ff51f5bf92e0615183a67d24dd7dfa3e19",
        "image": "sha256:09a0e889d7441cdcf288c87c243c7916c60c2b7275f89b3af90916a046244019",
        "review": "sha256:2a38fc95128fdfff905165d2ca6b183fc3a5d9a440b82cbdce4ddbbe3e59b8b2",
        "item_management": EXPECTED_V14_BASE_INSTRUCTION_MEMBER_SHA256S["item_management"],
    }
)
PINNED_STANDARD_INSTRUCTION_REVISION_BY_KNOWLEDGE_SCHEMA = MappingProxyType(
    {
        "knowledge-item-control-bootstrap/7.0": 10,
        "knowledge-item-control-bootstrap/8.0": 11,
        "knowledge-item-control-bootstrap/9.0": 12,
        "knowledge-item-control-bootstrap/10.0": 13,
        "knowledge-item-control-bootstrap/11.0": 14,
        "knowledge-item-control-bootstrap/12.0": 15,
        "knowledge-item-control-bootstrap/13.0": 16,
        "knowledge-item-control-bootstrap/14.0": 17,
        "knowledge-item-control-bootstrap/15.0": 18,
    }
)


class KnowledgeItemRetrievalBootstrapPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    access_policy_revision_id: Literal["accessrev_4f62f8b4c4544443a9d0a809dd1c0bb9"]
    access_policy_sha256: Literal[
        "sha256:bf35bc53cd756efdff81fe4154a639968083b5d91932bdc09deaa439b32fcbc0"
    ]
    allowed_corpus_keys: tuple[Literal["integrated-science-textbooks"], ...] = Field(
        min_length=1, max_length=1
    )
    allowed_query_kinds: tuple[Literal["ITEM_PREPARATION"], ...] = Field(min_length=1, max_length=1)
    allowed_source_classes: tuple[Literal["APPROVED_ITEM", "PAST_EXAM", "TEXTBOOK"], ...] = Field(
        min_length=2, max_length=3
    )
    maximum_budget: dict[str, int]

    @model_validator(mode="after")
    def exact_retrieval_boundary(self) -> KnowledgeItemRetrievalBootstrapPolicy:
        if self.allowed_corpus_keys != ("integrated-science-textbooks",):
            raise ValueError("knowledge item corpus policy differs")
        if self.allowed_query_kinds != ("ITEM_PREPARATION",):
            raise ValueError("knowledge item query policy differs")
        if self.allowed_source_classes not in {
            ("APPROVED_ITEM", "TEXTBOOK"),
            ("APPROVED_ITEM", "PAST_EXAM", "TEXTBOOK"),
        }:
            raise ValueError("knowledge item source policy differs")
        if self.maximum_budget != {
            "max_documents": 16,
            "max_item_revisions": 32,
            "max_graph_nodes": 128,
            "max_claims": 64,
            "max_context_tokens": 16000,
        }:
            raise ValueError("knowledge item evidence budget differs")
        return self


class KnowledgeItemBootstrapManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[
        "knowledge-item-control-bootstrap/1.0",
        "knowledge-item-control-bootstrap/2.0",
        "knowledge-item-control-bootstrap/3.0",
        "knowledge-item-control-bootstrap/4.0",
        "knowledge-item-control-bootstrap/5.0",
        "knowledge-item-control-bootstrap/6.0",
        "knowledge-item-control-bootstrap/7.0",
        "knowledge-item-control-bootstrap/8.0",
        "knowledge-item-control-bootstrap/9.0",
        "knowledge-item-control-bootstrap/10.0",
        "knowledge-item-control-bootstrap/11.0",
        "knowledge-item-control-bootstrap/12.0",
        "knowledge-item-control-bootstrap/13.0",
        "knowledge-item-control-bootstrap/14.0",
        "knowledge-item-control-bootstrap/15.0",
    ]
    preset_key: Literal["knowledge-grounded-item"]
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=1000)
    created_at: datetime
    base_preset_key: Literal["standard-item"]
    base_preset_schema_version: Literal["execution-preset-revision/1.0"]
    base_instruction_bundle_ids: dict[str, str] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    base_instruction_bundle_revision_ids: dict[str, str] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    base_instruction_member_sha256s: dict[str, str] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    general_knowledge_policy: Literal["ALLOW_WITH_PROVENANCE"]
    compatible_workflow_protocols: tuple[
        Literal[
            "workflow-role/1.12.0",
            "workflow-role/1.15.0",
            "workflow-role/1.17.0",
            "workflow-role/1.19.0",
            "workflow-role/1.20.0",
            "workflow-role/1.23.0",
            "workflow-role/1.24.0",
        ],
        ...,
    ] = Field(min_length=1, max_length=1)
    evidence_access_by_role: dict[str, Literal["NONE", "EVIDENCE_CONTEXT"]]
    retrieval_policy: KnowledgeItemRetrievalBootstrapPolicy

    @model_validator(mode="after")
    def exact_role_and_protocol_boundary(self) -> KnowledgeItemBootstrapManifest:
        if self.created_at.tzinfo is None or self.created_at.utcoffset() != timedelta(0):
            raise ValueError("knowledge item bootstrap timestamp must use UTC")
        if self.schema_version == "knowledge-item-control-bootstrap/7.0":
            if self.base_instruction_bundle_ids is not None:
                raise ValueError("knowledge item V7 cannot pin V8 bundle identities")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V7_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V7 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V7_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V7 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/8.0":
            if self.base_instruction_bundle_ids != dict(EXPECTED_V8_BASE_INSTRUCTION_BUNDLE_IDS):
                raise ValueError("knowledge item V8 base instruction bundle identities differ")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V8_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V8 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V8_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V8 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/9.0":
            if self.base_instruction_bundle_ids != dict(EXPECTED_V9_BASE_INSTRUCTION_BUNDLE_IDS):
                raise ValueError("knowledge item V9 base instruction bundle identities differ")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V9_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V9 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V9_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V9 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/10.0":
            if self.base_instruction_bundle_ids != dict(EXPECTED_V10_BASE_INSTRUCTION_BUNDLE_IDS):
                raise ValueError("knowledge item V10 base instruction bundle identities differ")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V10_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V10 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V10_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V10 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/11.0":
            if self.base_instruction_bundle_ids != dict(EXPECTED_V11_BASE_INSTRUCTION_BUNDLE_IDS):
                raise ValueError("knowledge item V11 base instruction bundle identities differ")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V11_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V11 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V11_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V11 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/12.0":
            if self.base_instruction_bundle_ids != dict(EXPECTED_V12_BASE_INSTRUCTION_BUNDLE_IDS):
                raise ValueError("knowledge item V12 base instruction bundle identities differ")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V12_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V12 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V12_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V12 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/13.0":
            if self.base_instruction_bundle_ids != dict(EXPECTED_V13_BASE_INSTRUCTION_BUNDLE_IDS):
                raise ValueError("knowledge item V13 base instruction bundle identities differ")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V13_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V13 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V13_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V13 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/14.0":
            if self.base_instruction_bundle_ids != dict(EXPECTED_V14_BASE_INSTRUCTION_BUNDLE_IDS):
                raise ValueError("knowledge item V14 base instruction bundle identities differ")
            if self.base_instruction_bundle_revision_ids != dict(
                EXPECTED_V14_BASE_INSTRUCTION_BUNDLE_REVISION_IDS
            ):
                raise ValueError("knowledge item V14 base instruction revisions differ")
            if self.base_instruction_member_sha256s != dict(
                EXPECTED_V14_BASE_INSTRUCTION_MEMBER_SHA256S
            ):
                raise ValueError("knowledge item V14 base instruction hashes differ")
        elif self.schema_version == "knowledge-item-control-bootstrap/15.0":
            if (
                self.base_instruction_bundle_ids != dict(EXPECTED_V15_BASE_INSTRUCTION_BUNDLE_IDS)
                or self.base_instruction_bundle_revision_ids
                != dict(EXPECTED_V15_BASE_INSTRUCTION_BUNDLE_REVISION_IDS)
                or self.base_instruction_member_sha256s
                != dict(EXPECTED_V15_BASE_INSTRUCTION_MEMBER_SHA256S)
            ):
                raise ValueError("knowledge item V15 base instruction pins differ")
        elif (
            self.base_instruction_bundle_ids is not None
            or self.base_instruction_bundle_revision_ids is not None
            or self.base_instruction_member_sha256s is not None
        ):
            raise ValueError("legacy knowledge item bootstrap cannot pin successor instructions")
        expected_protocol = {
            "knowledge-item-control-bootstrap/1.0": "workflow-role/1.12.0",
            "knowledge-item-control-bootstrap/2.0": "workflow-role/1.15.0",
            "knowledge-item-control-bootstrap/3.0": "workflow-role/1.17.0",
            "knowledge-item-control-bootstrap/4.0": "workflow-role/1.17.0",
            "knowledge-item-control-bootstrap/5.0": "workflow-role/1.19.0",
            "knowledge-item-control-bootstrap/6.0": "workflow-role/1.19.0",
            "knowledge-item-control-bootstrap/7.0": "workflow-role/1.19.0",
            "knowledge-item-control-bootstrap/8.0": "workflow-role/1.19.0",
            "knowledge-item-control-bootstrap/9.0": "workflow-role/1.20.0",
            "knowledge-item-control-bootstrap/10.0": "workflow-role/1.20.0",
            "knowledge-item-control-bootstrap/11.0": "workflow-role/1.20.0",
            "knowledge-item-control-bootstrap/12.0": "workflow-role/1.23.0",
            "knowledge-item-control-bootstrap/13.0": "workflow-role/1.23.0",
            "knowledge-item-control-bootstrap/14.0": "workflow-role/1.24.0",
            "knowledge-item-control-bootstrap/15.0": "workflow-role/1.24.0",
        }[self.schema_version]
        if self.compatible_workflow_protocols != (expected_protocol,):
            raise ValueError("knowledge item workflow protocol differs")
        if self.evidence_access_by_role != {
            "authoring": "EVIDENCE_CONTEXT",
            "image": "EVIDENCE_CONTEXT",
            "review": "EVIDENCE_CONTEXT",
            "item_management": "NONE",
        }:
            raise ValueError("knowledge item evidence role map differs")
        return self


class KnowledgeItemBootstrapResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    preset_id: str
    preset_revision_id: str
    preset_policy_sha256: str
    base_preset_revision_id: str
    base_preset_policy_sha256: str
    access_policy_revision_id: str
    access_policy_sha256: str
    evaluation_id: str
    source_commit: str


def load_knowledge_item_bootstrap_manifest(
    config_directory: Path,
) -> KnowledgeItemBootstrapManifest:
    """Load one local reviewed manifest through JSON Schema and Pydantic."""

    root = _safe_root(config_directory)
    raw = _read_manifest(root / "bootstrap.yaml", root=root)
    try:
        value: object = yaml.safe_load(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("knowledge item bootstrap manifest must be an object")
        schema_version = value.get("schema_version")
        if not isinstance(schema_version, str):
            raise ValueError("knowledge item bootstrap schema version is missing")
        schema_name = {
            "knowledge-item-control-bootstrap/1.0": "knowledge-item-control-bootstrap",
            "knowledge-item-control-bootstrap/2.0": "knowledge-item-control-bootstrap-v2",
            "knowledge-item-control-bootstrap/3.0": "knowledge-item-control-bootstrap-v3",
            "knowledge-item-control-bootstrap/4.0": "knowledge-item-control-bootstrap-v4",
            "knowledge-item-control-bootstrap/5.0": "knowledge-item-control-bootstrap-v5",
            "knowledge-item-control-bootstrap/6.0": "knowledge-item-control-bootstrap-v6",
            "knowledge-item-control-bootstrap/7.0": "knowledge-item-control-bootstrap-v7",
            "knowledge-item-control-bootstrap/8.0": "knowledge-item-control-bootstrap-v8",
            "knowledge-item-control-bootstrap/9.0": "knowledge-item-control-bootstrap-v9",
            "knowledge-item-control-bootstrap/10.0": "knowledge-item-control-bootstrap-v10",
            "knowledge-item-control-bootstrap/11.0": "knowledge-item-control-bootstrap-v11",
            "knowledge-item-control-bootstrap/12.0": "knowledge-item-control-bootstrap-v12",
            "knowledge-item-control-bootstrap/13.0": "knowledge-item-control-bootstrap-v13",
            "knowledge-item-control-bootstrap/14.0": "knowledge-item-control-bootstrap-v14",
            "knowledge-item-control-bootstrap/15.0": "knowledge-item-control-bootstrap-v15",
        }.get(schema_version)
        if schema_name is None:
            raise ValueError("knowledge item bootstrap schema version is unsupported")
        validate_control_contract(schema_name, value)
        return KnowledgeItemBootstrapManifest.model_validate(value)
    except (
        UnicodeError,
        yaml.YAMLError,
        JsonSchemaValidationError,
        ValidationError,
        ValueError,
    ) as exc:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_INVALID", "knowledge item bootstrap manifest is invalid"
        ) from exc


def bootstrap_knowledge_item_control_plane(
    engine: Engine,
    *,
    config_directory: Path,
    source_commit: str,
    actor_id: str,
    evaluation_cases_total: int,
    settings: Settings | None = None,
) -> KnowledgeItemBootstrapResult:
    """Publish one V2 preset by pinning the current reviewed standard-item policy."""

    if re.fullmatch(r"[0-9a-f]{40}", source_commit) is None:
        raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "source commit is invalid")
    if not actor_id or len(actor_id) > 128 or not 1 <= evaluation_cases_total <= 10000:
        raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "bootstrap operator input is invalid")
    manifest = load_knowledge_item_bootstrap_manifest(config_directory)
    sessions = build_session_factory(engine)
    with transaction(sessions) as session:
        base, draft = _find_or_create_draft(session, manifest=manifest, actor_id=actor_id)
    base_policy_sha256 = execution_preset_policy_sha256(base.canonical_document)
    policy_sha256 = execution_preset_policy_sha256(draft.canonical_document)
    if draft.state == "RELEASED":
        evaluation = _released_evaluation(sessions, draft=draft, policy_sha256=policy_sha256)
        return _result(
            draft=draft,
            base=base,
            policy_sha256=policy_sha256,
            base_policy_sha256=base_policy_sha256,
            evaluation_id=evaluation.evaluation_id,
            source_commit=source_commit,
        )

    actual_settings = settings or Settings.from_environment()
    publisher = ControlArtifactPublisher(engine, actual_settings)
    report_document: dict[str, object] = {
        "schema_version": "execution-preset-evaluation-report/1.0",
        "evaluated_preset_revision_id": draft.preset_revision_id,
        "evaluated_policy_sha256": policy_sha256,
        "scope": "NON_LIVE",
        "outcome": "PASS",
        "summary_code": "FAKE_ADAPTER_ACCEPTANCE",
        "cases_total": evaluation_cases_total,
        "cases_passed": evaluation_cases_total,
        "quality_score_permille": 1000,
        "completed_at": (manifest.created_at + timedelta(minutes=1))
        .isoformat()
        .replace("+00:00", "Z"),
        "report_sha256": "sha256:" + "0" * 64,
    }
    report_document["report_sha256"] = compute_control_document_hash(
        report_document, "report_sha256"
    )
    payload = canonical_json_bytes(report_document) + b"\n"
    artifact = publisher.publish_bytes(
        payload=payload,
        logical_name="knowledge-item-preset-evaluation.json",
        schema_ref="eom://schemas/workflow/execution-preset-evaluation-report/1.0",
        media_type="application/json",
        artifact_type="control_preset_evaluation",
        idempotency_key=(
            "control-bootstrap:knowledge-item-evaluation:" + hashlib.sha256(payload).hexdigest()
        ),
        created_at=manifest.created_at + timedelta(minutes=1),
        source_commit=source_commit,
    )
    with transaction(sessions) as session:
        evaluation = record_execution_preset_evaluation(
            session,
            document=report_document,
            report_artifact=artifact.pointer,
            created_by=actor_id,
        )
        released = release_execution_preset(
            session,
            draft_revision_id=draft.preset_revision_id,
            released_by=actor_id,
            released_at=manifest.created_at + timedelta(minutes=2),
        )
    return _result(
        draft=released,
        base=base,
        policy_sha256=policy_sha256,
        base_policy_sha256=base_policy_sha256,
        evaluation_id=evaluation.evaluation_id,
        source_commit=source_commit,
    )


def _find_or_create_draft(
    session: Session,
    *,
    manifest: KnowledgeItemBootstrapManifest,
    actor_id: str,
) -> tuple[ExecutionPresetRevisionRecord, ExecutionPresetRevisionRecord]:
    base_logical = session.scalar(
        select(ExecutionPresetRecord)
        .where(ExecutionPresetRecord.preset_key == manifest.base_preset_key)
        .with_for_update()
    )
    base = (
        session.get(ExecutionPresetRevisionRecord, base_logical.current_revision_id)
        if base_logical is not None and base_logical.current_revision_id is not None
        else None
    )
    if (
        base_logical is None
        or base_logical.state != "ACTIVE"
        or base is None
        or base.preset_id != base_logical.preset_id
        or base.state != "RELEASED"
        or base.schema_version != manifest.base_preset_schema_version
        or base.content_sha256
        != compute_control_document_hash(base.canonical_document, "content_sha256")
    ):
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_BASE_PRESET_INVALID",
            "released standard-item base preset is unavailable or stale",
        )
    try:
        base_model = ExecutionPresetRevision.model_validate(base.canonical_document)
    except ValidationError as exc:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_BASE_PRESET_INVALID", "standard-item base policy is invalid"
        ) from exc
    if (
        base_model.compatible_workflow_protocols != manifest.compatible_workflow_protocols
        or base_model.general_knowledge_policy != manifest.general_knowledge_policy
        or tuple(sorted(str(policy.role) for policy in base_model.role_policies)) != EXPECTED_ROLES
        or len(base_model.role_policies) != len(EXPECTED_ROLES)
        or any(policy.reference_bundle is None for policy in base_model.role_policies)
    ):
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_BASE_PRESET_INVALID",
            "standard-item base policy differs from the reviewed Graph-item boundary",
        )
    _require_base_instruction_revisions(
        manifest,
        {
            str(policy.role): policy.instruction_bundle.bundle_revision_id
            for policy in base_model.role_policies
        },
    )
    _require_base_instruction_bundle_identities(
        manifest,
        {
            str(policy.role): policy.instruction_bundle.bundle_id
            for policy in base_model.role_policies
        },
    )
    _require_base_instruction_member_hashes(session, manifest=manifest, base=base_model)
    logical = session.scalar(
        select(ExecutionPresetRecord)
        .where(ExecutionPresetRecord.preset_key == manifest.preset_key)
        .with_for_update()
    )
    if logical is not None and logical.state != "ACTIVE":
        raise ControlPlaneError("CONTROL_PRESET_RETIRED", "knowledge item preset is retired")
    current = None
    if logical is not None and logical.current_revision_id is not None:
        current = session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
        if current is None or current.state != "RELEASED":
            raise ControlPlaneError(
                "CONTROL_BOOTSTRAP_CONFLICT", "released knowledge item pointer differs"
            )
    role_policies = []
    for policy in base_model.role_policies:
        projected = policy.model_dump(mode="json")
        projected["evidence_access"] = manifest.evidence_access_by_role[str(policy.role)]
        role_policies.append(projected)
    capacity_policy_revision_id = base_model.capacity_policy_revision_id
    general_knowledge_policy: Literal["DENY", "ALLOW_WITH_PROVENANCE"] = (
        base_model.general_knowledge_policy
    )
    retrieval_policy = manifest.retrieval_policy.model_dump(mode="json")
    if current is not None and manifest.schema_version == "knowledge-item-control-bootstrap/15.0":
        current_model = validate_prompt_successor_predecessor(current, manifest)
        pointers = {policy.role: policy for policy in base_model.role_policies}
        role_policies = [
            policy.model_copy(
                update={
                    "instruction_bundle": pointers[policy.role].instruction_bundle,
                    "reference_bundle": pointers[policy.role].reference_bundle,
                }
            ).model_dump(mode="json")
            for policy in current_model.role_policies
        ]
        capacity_policy_revision_id = current_model.capacity_policy_revision_id
        general_knowledge_policy = current_model.general_knowledge_policy
        retrieval_policy = current_model.retrieval_policy.model_dump(mode="json")
    preview: dict[str, object] = {
        "schema_version": "execution-preset-revision/2.0",
        "preset_id": "execpreset_" + "0" * 32,
        "preset_revision_id": "execpresetrev_" + "0" * 32,
        "revision_number": 1,
        "state": "DRAFT",
        "display_name": manifest.display_name,
        "description": manifest.description,
        "role_policies": role_policies,
        "capacity_policy_revision_id": capacity_policy_revision_id,
        "general_knowledge_policy": general_knowledge_policy,
        "compatible_workflow_protocols": list(manifest.compatible_workflow_protocols),
        "retrieval_policy": retrieval_policy,
        "content_sha256": "sha256:" + "0" * 64,
        "created_at": manifest.created_at,
    }
    expected_policy_sha256 = execution_preset_policy_sha256(preview)
    revisions = (
        tuple(
            session.scalars(
                select(ExecutionPresetRevisionRecord)
                .where(ExecutionPresetRevisionRecord.preset_id == logical.preset_id)
                .order_by(ExecutionPresetRevisionRecord.revision_number)
            )
        )
        if logical is not None
        else ()
    )
    if current is not None:
        if execution_preset_policy_sha256(current.canonical_document) == expected_policy_sha256:
            return base, current
        current_protocols = tuple(current.compatible_workflow_protocols)
        requested_protocol = manifest.compatible_workflow_protocols[0]
        protocol_rank = {
            "workflow-role/1.12.0": 1,
            "workflow-role/1.15.0": 2,
            "workflow-role/1.17.0": 3,
            "workflow-role/1.19.0": 4,
            "workflow-role/1.20.0": 5,
            "workflow-role/1.23.0": 6,
            "workflow-role/1.24.0": 7,
        }
        if (
            len(current_protocols) != 1
            or current_protocols[0] not in protocol_rank
            or protocol_rank[current_protocols[0]] > protocol_rank[requested_protocol]
        ):
            raise ControlPlaneError(
                "CONTROL_BOOTSTRAP_CONFLICT",
                "knowledge item preset succession cannot move backward",
            )
    released_matching = [
        revision
        for revision in revisions
        if revision.state == "RELEASED"
        and execution_preset_policy_sha256(revision.canonical_document) == expected_policy_sha256
    ]
    if released_matching:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_CONFLICT",
            "matching released knowledge item policy is not current",
        )
    matching = [
        revision
        for revision in revisions
        if revision.state == "DRAFT"
        and execution_preset_policy_sha256(revision.canonical_document) == expected_policy_sha256
    ]
    released_policy_hashes = {
        execution_preset_policy_sha256(revision.canonical_document)
        for revision in revisions
        if revision.state == "RELEASED"
    }
    unresolved_other_drafts = [
        revision
        for revision in revisions
        if revision.state == "DRAFT"
        and revision not in matching
        and execution_preset_policy_sha256(revision.canonical_document)
        not in released_policy_hashes
    ]
    if len(matching) > 1 or unresolved_other_drafts:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_CONFLICT", "knowledge item preset draft history differs"
        )
    if matching:
        return base, matching[0]
    draft = create_execution_preset_draft_v2(
        session,
        preset_key=manifest.preset_key,
        display_name=manifest.display_name,
        description=manifest.description,
        role_policies=role_policies,
        capacity_policy_revision_id=capacity_policy_revision_id,
        general_knowledge_policy=general_knowledge_policy,
        compatible_workflow_protocols=list(manifest.compatible_workflow_protocols),
        retrieval_policy=retrieval_policy,
        created_by=actor_id,
        created_at=manifest.created_at,
    )
    return base, draft


def validate_prompt_successor_predecessor(
    current: ExecutionPresetRevisionRecord, manifest: KnowledgeItemBootstrapManifest
) -> ExecutionPresetRevisionV2:
    """Only replace prompt pointers on a verified, compatible live-configured preset."""

    try:
        model = ExecutionPresetRevisionV2.model_validate(current.canonical_document)
    except ValidationError as exc:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_CONFLICT", "released knowledge item policy is invalid"
        ) from exc
    if (
        current.content_sha256
        != compute_control_document_hash(current.canonical_document, "content_sha256")
        or model.compatible_workflow_protocols != manifest.compatible_workflow_protocols
        or {str(policy.role): policy.evidence_access for policy in model.role_policies}
        != manifest.evidence_access_by_role
        or "TEXTBOOK" not in model.retrieval_policy.allowed_source_classes
    ):
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_CONFLICT",
            "prompt-only successor requires the compatible Graph policy",
        )
    return model


def _require_base_instruction_revisions(
    manifest: KnowledgeItemBootstrapManifest,
    actual: dict[str, str],
) -> None:
    """Reject a pinned bootstrap unless Standard has its exact instruction successor."""

    standard_revision = PINNED_STANDARD_INSTRUCTION_REVISION_BY_KNOWLEDGE_SCHEMA.get(
        manifest.schema_version
    )
    if standard_revision is None:
        return
    expected = manifest.base_instruction_bundle_revision_ids
    if expected is None or actual != expected:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_BASE_PRESET_INVALID",
            f"standard-item base does not pin the exact V{standard_revision} instruction revisions",
        )


def _require_base_instruction_bundle_identities(
    manifest: KnowledgeItemBootstrapManifest,
    actual: dict[str, str],
) -> None:
    """Reject identity-pinned successors unless Standard role bundle identities are exact."""

    if manifest.schema_version not in {
        "knowledge-item-control-bootstrap/8.0",
        "knowledge-item-control-bootstrap/9.0",
        "knowledge-item-control-bootstrap/10.0",
        "knowledge-item-control-bootstrap/11.0",
        "knowledge-item-control-bootstrap/12.0",
        "knowledge-item-control-bootstrap/13.0",
        "knowledge-item-control-bootstrap/15.0",
    }:
        return
    expected = manifest.base_instruction_bundle_ids
    if expected is None or actual != expected:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_BASE_PRESET_INVALID",
            "standard-item base does not pin the exact instruction bundle identities",
        )


def _require_base_instruction_member_hashes(
    session: Session,
    *,
    manifest: KnowledgeItemBootstrapManifest,
    base: ExecutionPresetRevision,
) -> None:
    """Resolve pinned Standard bundles and verify exact member content hashes."""

    standard_revision = PINNED_STANDARD_INSTRUCTION_REVISION_BY_KNOWLEDGE_SCHEMA.get(
        manifest.schema_version
    )
    if standard_revision is None:
        return
    expected = manifest.base_instruction_member_sha256s
    if expected is None:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_BASE_PRESET_INVALID",
            f"standard-item V{standard_revision} instruction member hashes are missing",
        )
    for policy in base.role_policies:
        role = str(policy.role)
        pointer = policy.instruction_bundle
        bundle = session.get(ExecutionBundleRevisionRecord, pointer.bundle_revision_id)
        component_hashes = (
            _instruction_component_hashes(bundle.canonical_document) if bundle is not None else None
        )
        if (
            bundle is None
            or bundle.bundle_id != pointer.bundle_id
            or bundle.bundle_revision_id != pointer.bundle_revision_id
            or bundle.bundle_kind != "INSTRUCTION"
            or bundle.revision_number != standard_revision
            or bundle.schema_version != "instruction-bundle-manifest/1.0"
            or bundle.state != "RELEASED"
            or bundle.manifest_artifact_id != pointer.manifest_artifact.artifact_id
            or bundle.manifest_artifact_revision_id
            != pointer.manifest_artifact.artifact_revision_id
            or bundle.manifest_sha256 != pointer.manifest_sha256
            or bundle.manifest_sha256 != pointer.manifest_artifact.sha256
            or bundle.content_sha256
            != compute_control_document_hash(bundle.canonical_document, "content_sha256")
            or bundle.canonical_document.get("bundle_id") != pointer.bundle_id
            or bundle.canonical_document.get("bundle_revision_id") != pointer.bundle_revision_id
            or bundle.canonical_document.get("revision_number") != standard_revision
            or component_hashes
            != {
                "PLATFORM": expected["platform"],
                "ROLE": expected[role],
            }
        ):
            raise ControlPlaneError(
                "CONTROL_BOOTSTRAP_BASE_PRESET_INVALID",
                f"standard-item V{standard_revision} instruction member pointer or hash differs",
            )


def _instruction_component_hashes(document: object) -> dict[str, str] | None:
    if not isinstance(document, dict):
        return None
    components = document.get("components")
    if not isinstance(components, list) or len(components) != 2:
        return None
    hashes: dict[str, str] = {}
    for component in components:
        if not isinstance(component, dict):
            return None
        layer = component.get("layer")
        artifact = component.get("artifact")
        if layer not in {"PLATFORM", "ROLE"} or not isinstance(artifact, dict):
            return None
        sha256 = artifact.get("sha256")
        if not isinstance(sha256, str) or layer in hashes:
            return None
        hashes[layer] = sha256
    return hashes if set(hashes) == {"PLATFORM", "ROLE"} else None


def _released_evaluation(
    sessions: sessionmaker[Session],
    *,
    draft: ExecutionPresetRevisionRecord,
    policy_sha256: str,
) -> ExecutionPresetEvaluationRecord:
    with sessions() as session:
        evaluation = session.scalar(
            select(ExecutionPresetEvaluationRecord)
            .where(
                ExecutionPresetEvaluationRecord.preset_id == draft.preset_id,
                ExecutionPresetEvaluationRecord.evaluated_policy_sha256 == policy_sha256,
                ExecutionPresetEvaluationRecord.outcome == "PASS",
                ExecutionPresetEvaluationRecord.scope.in_(("NON_LIVE", "LIVE_ONE_SHOT")),
            )
            .order_by(
                ExecutionPresetEvaluationRecord.completed_at.desc(),
                ExecutionPresetEvaluationRecord.evaluation_id.desc(),
            )
        )
    if evaluation is None:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_HISTORY_INVALID",
            "released knowledge item preset lacks evaluation evidence",
        )
    return evaluation


def _result(
    *,
    draft: ExecutionPresetRevisionRecord,
    base: ExecutionPresetRevisionRecord,
    policy_sha256: str,
    base_policy_sha256: str,
    evaluation_id: str,
    source_commit: str,
) -> KnowledgeItemBootstrapResult:
    retrieval = ExecutionPresetRevisionV2.model_validate(draft.canonical_document).retrieval_policy
    return KnowledgeItemBootstrapResult(
        preset_id=draft.preset_id,
        preset_revision_id=draft.preset_revision_id,
        preset_policy_sha256=policy_sha256,
        base_preset_revision_id=base.preset_revision_id,
        base_preset_policy_sha256=base_policy_sha256,
        access_policy_revision_id=retrieval.access_policy_revision_id,
        access_policy_sha256=retrieval.access_policy_sha256,
        evaluation_id=evaluation_id,
        source_commit=source_commit,
    )


def _safe_root(path: Path) -> Path:
    try:
        metadata = path.lstat()
        if path.is_symlink() or not stat.S_ISDIR(metadata.st_mode) or not path.is_absolute():
            raise OSError("unsafe bootstrap root")
        resolved = path.resolve(strict=True)
        if resolved != path or metadata.st_mode & 0o002:
            raise OSError("bootstrap root must be canonical and not world-writable")
        return resolved
    except OSError as exc:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_INVALID", "knowledge item bootstrap root is unsafe"
        ) from exc


def _read_manifest(path: Path, *, root: Path) -> bytes:
    try:
        if path.parent != root:
            raise OSError("manifest path escaped its root")
        metadata = path.lstat()
        if (
            path.is_symlink()
            or not stat.S_ISREG(metadata.st_mode)
            or not 0 < metadata.st_size <= MAX_MANIFEST_BYTES
            or metadata.st_mode & 0o002
        ):
            raise OSError("unsafe bootstrap manifest")
        return path.read_bytes()
    except OSError as exc:
        raise ControlPlaneError(
            "CONTROL_BOOTSTRAP_INVALID", "knowledge item bootstrap manifest is unsafe"
        ) from exc
