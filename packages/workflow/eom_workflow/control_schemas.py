"""Package-owned JSON Schema registry for Codex execution control-plane contracts."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import metadata, resources
from importlib.resources.abc import Traversable
from types import MappingProxyType
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError
from referencing import Registry, Resource


@dataclass(frozen=True)
class ControlSchemaResource:
    """Immutable identity for one installed control-plane schema resource."""

    canonical_path: str
    resource_path: str
    schema_version: str
    sha256: str


CONTROL_SCHEMA_RESOURCES: Mapping[str, ControlSchemaResource] = MappingProxyType(
    {
        "codex-image-input-manifest-v6": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-image-input-manifest-v6.schema.json",
            "resources/control-plane/codex-image-input-manifest-v6.schema.json",
            "6.0",
            "sha256:db624a3f031646a78c22b01e84e9824d2544ba036f24b66905da0abce16930df",
        ),
        "codex-image-input-manifest-v7": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-image-input-manifest-v7.schema.json",
            "resources/control-plane/codex-image-input-manifest-v7.schema.json",
            "7.0",
            "sha256:54055ab65b1bdb939271c37e925bbd5a2bbc72d3eed6acedc9903c5873c7f818",
        ),
        "kakao-concept-work": ControlSchemaResource(
            "schemas/workflow/control-plane/kakao-concept-work-v1.schema.json",
            "resources/control-plane/kakao-concept-work-v1.schema.json",
            "1.0",
            "sha256:1c65bc31f7ffa82ec7a0bd3230db4744e79981d098867d124cdf9dd7f9c159f4",
        ),
        "kakao-report-work": ControlSchemaResource(
            "schemas/workflow/control-plane/kakao-report-work-v1.schema.json",
            "resources/control-plane/kakao-report-work-v1.schema.json",
            "1.0",
            "sha256:d406006bc2be99fdbc8484f1c6e4c883153ebe89f5b836ccfdbf0df43cef8856",
        ),
        "resolved-execution-plan-v44": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v44.schema.json",
            "resources/control-plane/resolved-execution-plan-v44.schema.json",
            "44.0",
            "sha256:055c9c7aa74d278c458d8cc46ddf14ac84178f00d53ca6e759a1ae4bba27a0d5",
        ),
        "resolved-execution-plan-v42": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v42.schema.json",
            "resources/control-plane/resolved-execution-plan-v42.schema.json",
            "42.0",
            "sha256:9e210d5f8281ec9c2db6558aabae4fc5e3a6cb769cfb927952bd0e9e28f1a40c",
        ),
        "resolved-execution-plan-v41": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v41.schema.json",
            "resources/control-plane/resolved-execution-plan-v41.schema.json",
            "41.0",
            "sha256:ec0705e72324dca4de6a078235f6c985b4522d58df8e0d9323aa9ce12e391772",
        ),
        "resolved-execution-plan-v40": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v40.schema.json",
            "resources/control-plane/resolved-execution-plan-v40.schema.json",
            "40.0",
            "sha256:7b181ed22687d8e6bb31a6abc6e44a785cf6d871850b524d2552d62c3144a960",
        ),
        "resolved-execution-plan-v35": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v35.schema.json",
            "resources/control-plane/resolved-execution-plan-v35.schema.json",
            "35.0",
            "sha256:d0a4fcac0e02526fb185190817ea220ebe1201208b229fe87fa45caa875425c5",
        ),
        "resolved-execution-plan-v36": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v36.schema.json",
            "resources/control-plane/resolved-execution-plan-v36.schema.json",
            "36.0",
            "sha256:9ece5076657fdf2bec1394a206cdcd57241e823bbedd58b5d69d7e64ce64fd34",
        ),
        "resolved-execution-plan-v34": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v34.schema.json",
            "resources/control-plane/resolved-execution-plan-v34.schema.json",
            "34.0",
            "sha256:df3b271f7aea4c5d0b3b5027d39a7be407183f5c485a5a69e9994fb92a88ca95",
        ),
        "codex-image-input-manifest-v5": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-image-input-manifest-v5.schema.json",
            "resources/control-plane/codex-image-input-manifest-v5.schema.json",
            "5.0",
            "sha256:7d92584166897a5a3a82e4430e217799153b705bcf8c54be13b87e103dee991a",
        ),
        "resolved-execution-plan-v33": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v33.schema.json",
            "resources/control-plane/resolved-execution-plan-v33.schema.json",
            "33.0",
            "sha256:4d877271f144c8318201b1a4c589de75b0376aec179338d2555f9892dc827279",
        ),
        "resolved-execution-plan-v32": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v32.schema.json",
            "resources/control-plane/resolved-execution-plan-v32.schema.json",
            "32.0",
            "sha256:337a03c4cd28ec3f3a486f1b0d99d4cd934fbac0a9887304a1c7efa182a8cac3",
        ),
        "resolved-execution-plan-v30": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v30.schema.json",
            "resources/control-plane/resolved-execution-plan-v30.schema.json",
            "30.0",
            "sha256:601afd4b1b2648cca68a51efb6e7d60315f726aac7373920d840bbf932f8db4c",
        ),
        "resolved-execution-plan-v31": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v31.schema.json",
            "resources/control-plane/resolved-execution-plan-v31.schema.json",
            "31.0",
            "sha256:016f9b2c0d4872f21b387f71f0f126f5ebda9c0e668915060d99915d8d60eee3",
        ),
        "knowledge-analysis-control-bootstrap-v21": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-analysis-control-bootstrap-v21.schema.json",
            "resources/control-plane/knowledge-analysis-control-bootstrap-v21.schema.json",
            "21.0",
            "sha256:53b8dfeabb20855bfaa46c6eb82ce2a8d854d670b4591bcd39ea25ed282e5e45",
        ),
        "review-textbook-validation-receipt": ControlSchemaResource(
            "schemas/workflow/control-plane/review-textbook-validation-receipt-v1.schema.json",
            "resources/control-plane/review-textbook-validation-receipt-v1.schema.json",
            "1.0",
            "sha256:532d325429f21d556d3741819fa7b079da2eed206aaf40bebe5c405cd5bce885",
        ),
        "resolved-execution-plan-v25": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v25.schema.json",
            "resources/control-plane/resolved-execution-plan-v25.schema.json",
            "25.0",
            "sha256:b49d869555a1ded631982a6fcc67419d03dd22e9275b67ce07116b49f34d0363",
        ),
        "resolved-execution-plan-v26": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v26.schema.json",
            "resources/control-plane/resolved-execution-plan-v26.schema.json",
            "26.0",
            "sha256:bac425c3f5a77e6031bfa15191ab3c39c9116daeab71e18144e3e20752acc246",
        ),
        "resolved-execution-plan-v27": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v27.schema.json",
            "resources/control-plane/resolved-execution-plan-v27.schema.json",
            "27.0",
            "sha256:b5e70c59a502ffd0c985a22bbe051fb6c806fcb6b4517e684c0ca294df124f3c",
        ),
        "resolved-execution-plan-v28": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v28.schema.json",
            "resources/control-plane/resolved-execution-plan-v28.schema.json",
            "28.0",
            "sha256:64d503c519de79418e5609759bbdb4b19127d9b037d272018faf235e4fe9dda2",
        ),
        "resolved-execution-plan-v24": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v24.schema.json",
            "resources/control-plane/resolved-execution-plan-v24.schema.json",
            "24.0",
            "sha256:21c49d6a0a7e2a46ef0eca5cb02e1d4ac5f4685d692f1b27b577a13c334f699b",
        ),
        "resolved-execution-plan-v23": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v23.schema.json",
            "resources/control-plane/resolved-execution-plan-v23.schema.json",
            "23.0",
            "sha256:d0d41a79fee8d94c7815795081f55f46696e2802623670d09491559afefb02ad",
        ),
        "resolved-execution-plan-v22": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v22.schema.json",
            "resources/control-plane/resolved-execution-plan-v22.schema.json",
            "22.0",
            "sha256:bce10d2d6d08305a3d064884e4fb2beb4f972c82ba1f2b28376d82085110e909",
        ),
        "inference-transfer-control-bootstrap-v1.1": ControlSchemaResource(
            "schemas/workflow/control-plane/inference-transfer-control-bootstrap-v1_1.schema.json",
            "resources/control-plane/inference-transfer-control-bootstrap-v1_1.schema.json",
            "1.1",
            "sha256:7d0c56f0225118dcd6cd14e0718090c891293e8a1b4f743626c28aa8922ac4c5",
        ),
        "inference-transfer-control-invocation-v1.1": ControlSchemaResource(
            "schemas/workflow/control-plane/inference-transfer-control-invocation-v1_1.schema.json",
            "resources/control-plane/inference-transfer-control-invocation-v1_1.schema.json",
            "1.1",
            "sha256:ed29bd9c14c87b7474ba65c5e4cc0c73428a9ede15b68f320bf334eb2dd4b98e",
        ),
        "inference-transfer-control-invocation": ControlSchemaResource(
            "schemas/workflow/control-plane/inference-transfer-control-invocation-v1.schema.json",
            "resources/control-plane/inference-transfer-control-invocation-v1.schema.json",
            "1.0",
            "sha256:14cd3aca06371c5cb7a5b6140e56a1e81b19789937a10e04a93eb1c81f12dd0c",
        ),
        "inference-transfer-control-bootstrap": ControlSchemaResource(
            "schemas/workflow/control-plane/inference-transfer-control-bootstrap-v1.schema.json",
            "resources/control-plane/inference-transfer-control-bootstrap-v1.schema.json",
            "1.0",
            "sha256:4c8ee179d519bf05f8264528dde76bb839bbf49e38737c12a0bb1f253282dd5b",
        ),
        "codex-compatibility-matrix": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-compatibility-matrix-v1.schema.json",
            "resources/control-plane/codex-compatibility-matrix-v1.schema.json",
            "1.0",
            "sha256:630ba5b81de41ddb43cd03d8cf2e180936a1c5895468250d782f058c663ad549",
        ),
        "codex-reviewed-capability-policy-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-reviewed-capability-policy-v3.schema.json",
            "resources/control-plane/codex-reviewed-capability-policy-v3.schema.json",
            "3.0",
            "sha256:b10fe16f2b5730fd6e1b38dda484cae891cadbf427a09a91fc71e8d7e8928a95",
        ),
        "codex-reviewed-capability-policy-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-reviewed-capability-policy-v2.schema.json",
            "resources/control-plane/codex-reviewed-capability-policy-v2.schema.json",
            "2.0",
            "sha256:96af2acafd0c19dc4220761ee54e4e8094cc78b4542949f3cb43c4540cc69c69",
        ),
        "codex-compatibility-request": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-compatibility-request-v1.schema.json",
            "resources/control-plane/codex-compatibility-request-v1.schema.json",
            "1.0",
            "sha256:0a2ad833791fd522a347e26b63b2b9ddd01975f90980b1ed39684a7ee5f9d4a9",
        ),
        "codex-compatibility-report": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-compatibility-report-v1.schema.json",
            "resources/control-plane/codex-compatibility-report-v1.schema.json",
            "1.0",
            "sha256:551101ca8dffa54362b09aed07e01d6b2790113ef8ef3ee643322585afe96c3f",
        ),
        "codex-compatibility-invocation": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-compatibility-invocation-v1.schema.json",
            "resources/control-plane/codex-compatibility-invocation-v1.schema.json",
            "1.0",
            "sha256:92503c2d3dc8b1a6634c456f75f49f1e540136da917d094f1bd600383da7ccea",
        ),
        "codex-compatibility-probe-result": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-compatibility-probe-result-v1.schema.json",
            "resources/control-plane/codex-compatibility-probe-result-v1.schema.json",
            "1.0",
            "sha256:87de6755b663a41591c987c02bdd5004d7f487133d47b014bceb2e73d8e342ed",
        ),
        "preset-model-acceptance-cases": ControlSchemaResource(
            "schemas/workflow/control-plane/preset-model-acceptance-cases-v1.schema.json",
            "resources/control-plane/preset-model-acceptance-cases-v1.schema.json",
            "1.0",
            "sha256:7a8d939a109c403153beca585ea73751314e8e917be2935aaa9ea2fbc5b143c4",
        ),
        "preset-model-validation-request": ControlSchemaResource(
            "schemas/workflow/control-plane/preset-model-validation-request-v1.schema.json",
            "resources/control-plane/preset-model-validation-request-v1.schema.json",
            "1.0",
            "sha256:d2e2a78ee6fac5d9ae47a400b0bbf4f2ea615f3a3ea2a8e690e04e448cea7d54",
        ),
        "control-plane-types": ControlSchemaResource(
            "schemas/workflow/control-plane/control-plane-types-v1.schema.json",
            "resources/control-plane/control-plane-types-v1.schema.json",
            "1.0",
            "sha256:6132fb5243af979c1f7d77ee877dd24353f859a06962a439a6e3b9f386040f1f",
        ),
        "execution-preset-revision": ControlSchemaResource(
            "schemas/workflow/control-plane/execution-preset-revision-v1.schema.json",
            "resources/control-plane/execution-preset-revision-v1.schema.json",
            "1.0",
            "sha256:80db05c8001285e4a74b5d9554e60f0f3f95fb386350f3f0d2f1d42b7f43ca9b",
        ),
        "execution-preset-revision-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/execution-preset-revision-v2.schema.json",
            "resources/control-plane/execution-preset-revision-v2.schema.json",
            "2.0",
            "sha256:a05ed05270b170fb1e1207c6c4709df81f7ac436a2142489a40d140fdf6d72ea",
        ),
        "evidence-usage-validation-receipt": ControlSchemaResource(
            ("schemas/workflow/control-plane/evidence-usage-validation-receipt-v1.schema.json"),
            "resources/control-plane/evidence-usage-validation-receipt-v1.schema.json",
            "1.0",
            "sha256:180ed1de28badecb2fcea4fb8f78cfb1efd95b45a225434fe9654a97264f4b17",
        ),
        "evidence-usage-validation-receipt-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/evidence-usage-validation-receipt-v2.schema.json",
            "resources/control-plane/evidence-usage-validation-receipt-v2.schema.json",
            "2.0",
            "sha256:c467863c0cae6d5a4ff3a94d27bd09fa1b21f7b0805424497fffcc6e08f57c0a",
        ),
        "evidence-usage-validation-receipt-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/evidence-usage-validation-receipt-v3.schema.json",
            "resources/control-plane/evidence-usage-validation-receipt-v3.schema.json",
            "3.0",
            "sha256:1d7b3dbde6f27478f836194ebd1cb9cf95a71a0d4ccffd581f00d0c66a424577",
        ),
        "customer-support-control-bootstrap": ControlSchemaResource(
            "schemas/workflow/control-plane/customer-support-control-bootstrap-v1.schema.json",
            "resources/control-plane/customer-support-control-bootstrap-v1.schema.json",
            "1.0",
            "sha256:a9b3f83818b5d0e6b585b357867c254105a029d9a9917e6fe3f5f05587b97cbb",
        ),
        "pdf-document-review-control-bootstrap": ControlSchemaResource(
            "schemas/workflow/control-plane/pdf-document-review-control-bootstrap-v1.schema.json",
            "resources/control-plane/pdf-document-review-control-bootstrap-v1.schema.json",
            "1.0",
            "sha256:2f3941ac593d3adef67ecbed4214129037c7198560ce4a0abfcce3d10dcc2147",
        ),
        "pdf-document-review-control-bootstrap-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/pdf-document-review-control-bootstrap-v2.schema.json",
            "resources/control-plane/pdf-document-review-control-bootstrap-v2.schema.json",
            "2.0",
            "sha256:101a7b76a466873e18eb1b4970e75e68af7ed34d33a2a74db93769d33f82303c",
        ),
        "pdf-document-review-control-bootstrap-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/pdf-document-review-control-bootstrap-v3.schema.json",
            "resources/control-plane/pdf-document-review-control-bootstrap-v3.schema.json",
            "3.0",
            "sha256:0594029b1fd9daf1c2c08f5edf506f1eae6cb3423c97cff8ce6e745cd83a1403",
        ),
        "pdf-document-review-control-bootstrap-v4": ControlSchemaResource(
            "schemas/workflow/control-plane/pdf-document-review-control-bootstrap-v4.schema.json",
            "resources/control-plane/pdf-document-review-control-bootstrap-v4.schema.json",
            "4.0",
            "sha256:e89cf1199dc0b64fda9ec1e2708b25f8385f8102b7a37ff5807551df09a44b00",
        ),
        "pdf-document-review-control-bootstrap-v5": ControlSchemaResource(
            "schemas/workflow/control-plane/pdf-document-review-control-bootstrap-v5.schema.json",
            "resources/control-plane/pdf-document-review-control-bootstrap-v5.schema.json",
            "5.0",
            "sha256:949c2d083f1e9c1b4d80c1830977f6458ced10fbd0a9576c887a60f25a969e82",
        ),
        "pdf-document-review-control-bootstrap-v6": ControlSchemaResource(
            "schemas/workflow/control-plane/pdf-document-review-control-bootstrap-v6.schema.json",
            "resources/control-plane/pdf-document-review-control-bootstrap-v6.schema.json",
            "6.0",
            "sha256:852d96749a84433d685d9bf2915a659949f76caba130da8da8b2a65f4c0c353b",
        ),
        "pdf-document-review-control-bootstrap-v7": ControlSchemaResource(
            "schemas/workflow/control-plane/pdf-document-review-control-bootstrap-v7.schema.json",
            "resources/control-plane/pdf-document-review-control-bootstrap-v7.schema.json",
            "7.0",
            "sha256:479664f24da377ff8b8cbd3d8849533720dc17b5bc70bccd46fbadc7fdfbfa8e",
        ),
        "knowledge-item-control-bootstrap": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v1.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v1.schema.json",
            "1.0",
            "sha256:0b7d102659015fbbfdad0b81ecd0a0857198ca5d353758e4ca5382f3a583f4a4",
        ),
        "knowledge-item-control-bootstrap-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v2.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v2.schema.json",
            "2.0",
            "sha256:f2f11029321586e9fea0b043a94626521fde5c1fdbda5e412656961fd3633621",
        ),
        "knowledge-item-control-bootstrap-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v3.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v3.schema.json",
            "3.0",
            "sha256:525542f39940f2edb944b35f518ca7d9cd9ece34f366a68d24332ac7d1ae8675",
        ),
        "knowledge-item-control-bootstrap-v4": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v4.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v4.schema.json",
            "4.0",
            "sha256:ee9eff54388bb57b610e2cfc1d401536ac4f15d95852f749a9211a2f92f82f75",
        ),
        "knowledge-item-control-bootstrap-v5": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v5.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v5.schema.json",
            "5.0",
            "sha256:8233c7307b3d127fcea15c6d44a50fc298adda030042b819e8f21c9a8adc16c8",
        ),
        "knowledge-item-control-bootstrap-v6": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v6.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v6.schema.json",
            "6.0",
            "sha256:9b9eb9ff61ec59449b3594223d6bc8fe5fbc855993f17ed79e2c558ca208c674",
        ),
        "knowledge-item-control-bootstrap-v7": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v7.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v7.schema.json",
            "7.0",
            "sha256:38c49799b0d8fcf7abd6c3d090d2098fe49989bb524b4109c5d1d73583f59db0",
        ),
        "knowledge-item-control-bootstrap-v8": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v8.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v8.schema.json",
            "8.0",
            "sha256:f2d1dc2ce097cc45221a24d405811fae8829f4a0fc82de15b31fc5c8fff8171b",
        ),
        "knowledge-item-control-bootstrap-v9": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v9.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v9.schema.json",
            "9.0",
            "sha256:0041f286686bac150e424a0dd0d507c9c991d5ea46c9c377f07b83005941dfac",
        ),
        "knowledge-item-control-bootstrap-v10": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v10.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v10.schema.json",
            "10.0",
            "sha256:d91fb9fbe972d7e46916d882faf77bc033e8e45132d4a5b4058846cc6038a94d",
        ),
        "knowledge-item-control-bootstrap-v11": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v11.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v11.schema.json",
            "11.0",
            "sha256:5ae084d5bb9e535d2fd7970de4928988dfcc90ba3d032825f9f9036cb1c1e213",
        ),
        "knowledge-item-control-bootstrap-v12": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v12.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v12.schema.json",
            "12.0",
            "sha256:969afbca62c8fc9bbe395272da5ede9d22343fffd9c3822a908eedaba83e30b9",
        ),
        "knowledge-item-control-bootstrap-v13": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v13.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v13.schema.json",
            "13.0",
            "sha256:777218e1ae07505ab8852e80ca810d13cab8f03fe7435c5a7a51c12c39e3e301",
        ),
        "knowledge-item-control-bootstrap-v15": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v15.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v15.schema.json",
            "15.0",
            "sha256:fe025f167e440668bfc28ea10d205c7c1a5876d2373ee272fc791803db2b102c",
        ),
        "knowledge-item-control-bootstrap-v14": ControlSchemaResource(
            "schemas/workflow/control-plane/knowledge-item-control-bootstrap-v14.schema.json",
            "resources/control-plane/knowledge-item-control-bootstrap-v14.schema.json",
            "14.0",
            "sha256:3e7e4f6702c31bcd1989e9da486952f2b37d591fc6ec7eab36c235d7b9408308",
        ),
        "legacy-item-extraction-control-bootstrap": ControlSchemaResource(
            "schemas/workflow/control-plane/legacy-item-extraction-control-bootstrap-v1.schema.json",
            "resources/control-plane/legacy-item-extraction-control-bootstrap-v1.schema.json",
            "1.0",
            "sha256:487d26ccd825de39737f202cfa336896ecfdb0bbec128cc274cd72c35dc60dbb",
        ),
        "legacy-item-extraction-control-bootstrap-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/legacy-item-extraction-control-bootstrap-v2.schema.json",
            "resources/control-plane/legacy-item-extraction-control-bootstrap-v2.schema.json",
            "2.0",
            "sha256:66d3874bbb4a58fe67520be60ca5c564b9444fd4eada0846254ba5c5bac2a635",
        ),
        "legacy-item-editorial-compatibility-control-bootstrap": ControlSchemaResource(
            (
                "schemas/workflow/control-plane/"
                "legacy-item-editorial-compatibility-control-bootstrap-v1.schema.json"
            ),
            (
                "resources/control-plane/"
                "legacy-item-editorial-compatibility-control-bootstrap-v1.schema.json"
            ),
            "1.0",
            "sha256:e4bf8a32be224b531368ff137bf11e2b0cf6b8c3f2bd3cae4cabb7cdaa0d1ba9",
        ),
        "legacy-item-editorial-compatibility-control-bootstrap-v2": ControlSchemaResource(
            (
                "schemas/workflow/control-plane/"
                "legacy-item-editorial-compatibility-control-bootstrap-v2.schema.json"
            ),
            (
                "resources/control-plane/"
                "legacy-item-editorial-compatibility-control-bootstrap-v2.schema.json"
            ),
            "2.0",
            "sha256:3190e33215b5a4b896695eaaabafd980c09ebd6ff169ee8a8e0e882637d11738",
        ),
        "standard-control-bootstrap-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v3.schema.json",
            "resources/control-plane/standard-control-bootstrap-v3.schema.json",
            "3.0",
            "sha256:cb83aa2124fc1116f55b08daa080ade2ff849c6623d78632c0db64f57732fd68",
        ),
        "standard-control-bootstrap-v4": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v4.schema.json",
            "resources/control-plane/standard-control-bootstrap-v4.schema.json",
            "4.0",
            "sha256:45d327d0e5f03f8d26d479d46feffd5e6dccbdb6f4dfd33cf9a2e576a81fdb4d",
        ),
        "standard-control-bootstrap-v5": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v5.schema.json",
            "resources/control-plane/standard-control-bootstrap-v5.schema.json",
            "5.0",
            "sha256:c6841eadcc68fa11f2191b8777400b48c15556489bb31c30628116d3b672ff4e",
        ),
        "standard-control-bootstrap-v6": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v6.schema.json",
            "resources/control-plane/standard-control-bootstrap-v6.schema.json",
            "6.0",
            "sha256:d76a82760b67dcb99ccc96870c163ba6c6ad48e9883e1f58a83c50a022753b34",
        ),
        "standard-control-bootstrap-v7": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v7.schema.json",
            "resources/control-plane/standard-control-bootstrap-v7.schema.json",
            "7.0",
            "sha256:c984f7f37c98e8b562c84a9e68cfc5ea627376b6ae2e6431e18e38dd3a494cd5",
        ),
        "standard-control-bootstrap-v8": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v8.schema.json",
            "resources/control-plane/standard-control-bootstrap-v8.schema.json",
            "8.0",
            "sha256:ed471af12e1ef9966dcd53cf77531dd1b64c707b3c22720cd60e760d94299eff",
        ),
        "standard-control-bootstrap-v9": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v9.schema.json",
            "resources/control-plane/standard-control-bootstrap-v9.schema.json",
            "9.0",
            "sha256:3b170564aacd2651e6d13bc3dc8821710053f8119ea40869cbc2564f04d9e527",
        ),
        "standard-control-bootstrap-v10": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v10.schema.json",
            "resources/control-plane/standard-control-bootstrap-v10.schema.json",
            "10.0",
            "sha256:a38cfb16f92d5ddaa358f3ac253f171f22e44ffed37c14a6828ba77559af8ce3",
        ),
        "standard-control-bootstrap-v11": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v11.schema.json",
            "resources/control-plane/standard-control-bootstrap-v11.schema.json",
            "11.0",
            "sha256:880146b948d0e41f30c32c948f2c3438bdf21b84b68a1ebe887761d7fc9b2238",
        ),
        "standard-control-bootstrap-v12": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v12.schema.json",
            "resources/control-plane/standard-control-bootstrap-v12.schema.json",
            "12.0",
            "sha256:daf30c40e011cc3272637b24f82ac10392f5b3d172f629c6a8f22caa435d0d6d",
        ),
        "standard-control-bootstrap-v13": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v13.schema.json",
            "resources/control-plane/standard-control-bootstrap-v13.schema.json",
            "13.0",
            "sha256:20b9d00dc326469fa353aacd7b0d28216ad2b245fd86be27cc3c6fcfb411117c",
        ),
        "standard-control-bootstrap-v14": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v14.schema.json",
            "resources/control-plane/standard-control-bootstrap-v14.schema.json",
            "14.0",
            "sha256:869601a838763f7fdc7e774a2b2a605ac7a700a7e3ce0f1741e8a752cd1efa94",
        ),
        "standard-control-bootstrap-v15": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v15.schema.json",
            "resources/control-plane/standard-control-bootstrap-v15.schema.json",
            "15.0",
            "sha256:f37492c59a49bd485dd4931bdf8a8b06a07e852b816a2cca5a70cae4ad8877f6",
        ),
        "standard-control-bootstrap-v16": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v16.schema.json",
            "resources/control-plane/standard-control-bootstrap-v16.schema.json",
            "16.0",
            "sha256:622c8819fdac454263208341338b0c2868bfff41f4cd573c018ad85ad156edab",
        ),
        "standard-control-bootstrap-v17": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v17.schema.json",
            "resources/control-plane/standard-control-bootstrap-v17.schema.json",
            "17.0",
            "sha256:d1fddcdb01a9bf2ab6c88b5a6b3ed74c144f96deaf8cb0e0f3a8017ed3edd1f8",
        ),
        "standard-control-bootstrap-v18": ControlSchemaResource(
            "schemas/workflow/control-plane/standard-control-bootstrap-v18.schema.json",
            "resources/control-plane/standard-control-bootstrap-v18.schema.json",
            "18.0",
            "sha256:1b67167c69e9ef704f785b40913fe0783994121a0fb4c829320bde2b8159b183",
        ),
        "instruction-bundle-manifest": ControlSchemaResource(
            "schemas/workflow/control-plane/instruction-bundle-manifest-v1.schema.json",
            "resources/control-plane/instruction-bundle-manifest-v1.schema.json",
            "1.0",
            "sha256:27f7e9bdb6550d95307b35c6887f0b8b227776c3f75ed9f77987bcef9a5470cf",
        ),
        "reference-bundle-manifest": ControlSchemaResource(
            "schemas/workflow/control-plane/reference-bundle-manifest-v1.schema.json",
            "resources/control-plane/reference-bundle-manifest-v1.schema.json",
            "1.0",
            "sha256:2445460316c928661655e250af078533ef46805b73ef4b20bb7415b88be98bfd",
        ),
        "resolved-execution-plan": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v1.schema.json",
            "resources/control-plane/resolved-execution-plan-v1.schema.json",
            "1.0",
            "sha256:9540b950402bf28eaba6d7a489227c5d90dce20d125c9489203cbc4a6d0e9d6d",
        ),
        "resolved-execution-plan-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v2.schema.json",
            "resources/control-plane/resolved-execution-plan-v2.schema.json",
            "2.0",
            "sha256:70a000d38ef80ecf78765744673655b9e261b51ed17dfa6ec189ef277245364e",
        ),
        "resolved-execution-plan-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v3.schema.json",
            "resources/control-plane/resolved-execution-plan-v3.schema.json",
            "3.0",
            "sha256:6cd0700e97c595cb52f9fea40df3f530f11e333a69d167a0b4fc9d2e45767d9b",
        ),
        "resolved-execution-plan-v4": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v4.schema.json",
            "resources/control-plane/resolved-execution-plan-v4.schema.json",
            "4.0",
            "sha256:3ea326016ebba09cd221b0108cb9cd70262ae6e447e484357234b14109529220",
        ),
        "resolved-execution-plan-v5": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v5.schema.json",
            "resources/control-plane/resolved-execution-plan-v5.schema.json",
            "5.0",
            "sha256:78e648052b9837a2ae5ae9d0d99b910f559c7188f274485b56f7c667ae8b7a7f",
        ),
        "resolved-execution-plan-v6": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v6.schema.json",
            "resources/control-plane/resolved-execution-plan-v6.schema.json",
            "6.0",
            "sha256:89a1b022d15e0d62fd5716a40119cb6dd2f15fd36daddc2ffbd80eec231db308",
        ),
        "resolved-execution-plan-v7": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v7.schema.json",
            "resources/control-plane/resolved-execution-plan-v7.schema.json",
            "7.0",
            "sha256:4b382782c736cb1250c2d6ca609a0ff7332b10b7c1c3430c299a0bf095faad3f",
        ),
        "resolved-execution-plan-v8": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v8.schema.json",
            "resources/control-plane/resolved-execution-plan-v8.schema.json",
            "8.0",
            "sha256:29febeb63b65fbbdc029a1deb46d18992e0c04cb7020f38ed288345d82f77b71",
        ),
        "resolved-execution-plan-v9": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v9.schema.json",
            "resources/control-plane/resolved-execution-plan-v9.schema.json",
            "9.0",
            "sha256:cf7cb9c5309d61558a6e5d55f0520d9d6911413382e8e4258f1111240b42f328",
        ),
        "resolved-execution-plan-v29": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v29.schema.json",
            "resources/control-plane/resolved-execution-plan-v29.schema.json",
            "29.0",
            "sha256:584cf6d8a58c291853e95a1047de6530f0cd044258864d0a87aa5036331a2176",
        ),
        "resolved-execution-plan-v10": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v10.schema.json",
            "resources/control-plane/resolved-execution-plan-v10.schema.json",
            "10.0",
            "sha256:95a552e420322d54bcd02dfc9180c407d42dddd9cafab347bccd4abd730e0b53",
        ),
        "resolved-execution-plan-v37": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v37.schema.json",
            "resources/control-plane/resolved-execution-plan-v37.schema.json",
            "37.0",
            "sha256:34f606691274a51db6fe69935f9b60065a22745f70be42f19c243fd586b79cf2",
        ),
        "resolved-execution-plan-v38": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v38.schema.json",
            "resources/control-plane/resolved-execution-plan-v38.schema.json",
            "38.0",
            "sha256:0a77d36f9927873c0c52169d62c3353b272e4b18607cbc7389d514592009437b",
        ),
        "resolved-execution-plan-v39": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v39.schema.json",
            "resources/control-plane/resolved-execution-plan-v39.schema.json",
            "39.0",
            "sha256:43061501a5951773ad29d6ae56f3e659cadcf19578b71169e0bdeb60b6138639",
        ),
        "resolved-execution-plan-v11": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v11.schema.json",
            "resources/control-plane/resolved-execution-plan-v11.schema.json",
            "11.0",
            "sha256:5410e94b098651c08abc30a26a2514800879ca876779d853a5717140d1ab56ea",
        ),
        "resolved-execution-plan-v12": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v12.schema.json",
            "resources/control-plane/resolved-execution-plan-v12.schema.json",
            "12.0",
            "sha256:c2b72c2db90635f7a17bd3efcc083f3b1c8f795f93e4739b54b61de792ed008c",
        ),
        "resolved-execution-plan-v13": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v13.schema.json",
            "resources/control-plane/resolved-execution-plan-v13.schema.json",
            "13.0",
            "sha256:d2b27e8072604383f25038d6b9480637ffe4066ff42da70c539418796d28c40c",
        ),
        "resolved-execution-plan-v14": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v14.schema.json",
            "resources/control-plane/resolved-execution-plan-v14.schema.json",
            "14.0",
            "sha256:ee7400501e8a0c7f2273d68bff4c8b463ad96e6564bd19417fece90b27295a7d",
        ),
        "resolved-execution-plan-v15": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v15.schema.json",
            "resources/control-plane/resolved-execution-plan-v15.schema.json",
            "15.0",
            "sha256:c0275cb355dca9efab082898f9bebdb8702519abfd15cb30e282a50509d9f743",
        ),
        "resolved-execution-plan-v16": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v16.schema.json",
            "resources/control-plane/resolved-execution-plan-v16.schema.json",
            "16.0",
            "sha256:10d3474e3b1c8ce0d54696595948165f232c83a4c20617059e29a628730040f2",
        ),
        "resolved-execution-plan-v17": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v17.schema.json",
            "resources/control-plane/resolved-execution-plan-v17.schema.json",
            "17.0",
            "sha256:16f1abb0ed73d1c4c8b5497c7f825a772cedb9a1f51df6e5f0d2d1de223d5f51",
        ),
        "resolved-execution-plan-v18": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v18.schema.json",
            "resources/control-plane/resolved-execution-plan-v18.schema.json",
            "18.0",
            "sha256:efe3cdce34eb89349b2255af6f73d45f38234ab633f97322fc7a7c14e49b59aa",
        ),
        "resolved-execution-plan-v19": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v19.schema.json",
            "resources/control-plane/resolved-execution-plan-v19.schema.json",
            "19.0",
            "sha256:b8fd5e5f6acc0f97b93d39030b45d7d1084de519e4ee95c193a89ab2171b7421",
        ),
        "resolved-execution-plan-v43": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v43.schema.json",
            "resources/control-plane/resolved-execution-plan-v43.schema.json",
            "43.0",
            "sha256:f00e127cddf4f06383e534de95b094cbc4514ba29af08d3d484641390e4c8b90",
        ),
        "resolved-execution-plan-v20": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v20.schema.json",
            "resources/control-plane/resolved-execution-plan-v20.schema.json",
            "20.0",
            "sha256:f36cab0ec52d1c0f4069f972cb4f793a6b338b7e6470c5885673435da3b9d8f5",
        ),
        "resolved-execution-plan-v21": ControlSchemaResource(
            "schemas/workflow/control-plane/resolved-execution-plan-v21.schema.json",
            "resources/control-plane/resolved-execution-plan-v21.schema.json",
            "21.0",
            "sha256:b61f33da7c85feff248103d54a249c07bd8e6987e45c34dd0c9948a3e569cc2f",
        ),
        "document-review-evidence-validation-receipt": ControlSchemaResource(
            (
                "schemas/workflow/control-plane/"
                "document-review-evidence-validation-receipt-v1.schema.json"
            ),
            "resources/control-plane/document-review-evidence-validation-receipt-v1.schema.json",
            "1.0",
            "sha256:4931061529fb9f3a2bf792c5bf983eaa457ea9da235fb8178cca489c6d387240",
        ),
        "codex-invocation": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-invocation-v1.schema.json",
            "resources/control-plane/codex-invocation-v1.schema.json",
            "1.0",
            "sha256:639f448062f265d4bfe82af6e02237891109827071f701b8825bc556a4b0b7eb",
        ),
        "codex-image-input-manifest": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-image-input-manifest-v1.schema.json",
            "resources/control-plane/codex-image-input-manifest-v1.schema.json",
            "1.0",
            "sha256:40ce920b7e5719b9d0cc56c3034a5e8f24d43e2d5a73e797f294d98be7dcb9dc",
        ),
        "codex-image-input-manifest-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-image-input-manifest-v2.schema.json",
            "resources/control-plane/codex-image-input-manifest-v2.schema.json",
            "2.0",
            "sha256:b11c648682f67884f23c38d76348accfd657a62d5b1cb220405b8580cc3d53c7",
        ),
        "codex-image-input-manifest-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-image-input-manifest-v3.schema.json",
            "resources/control-plane/codex-image-input-manifest-v3.schema.json",
            "3.0",
            "sha256:4e9152149de3899fe85bd75df2e582cd36f821a2f4f8049939bce0db0def6cea",
        ),
        "codex-image-input-manifest-v4": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-image-input-manifest-v4.schema.json",
            "resources/control-plane/codex-image-input-manifest-v4.schema.json",
            "4.0",
            "sha256:2f442ea634cbd3eb9982c230b6fd74ae2d95ed58f90f0efb2b5a3e2583a2dbd5",
        ),
        "codex-auth-health-view": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-health-view-v1.schema.json",
            "resources/control-plane/codex-auth-health-view-v1.schema.json",
            "1.0",
            "sha256:406330f2e44da43f9f559183c2204a2c7ba50796531bfc7886f9c1d1dfaf613c",
        ),
        "codex-auth-enrollment-request": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-enrollment-request-v1.schema.json",
            "resources/control-plane/codex-auth-enrollment-request-v1.schema.json",
            "1.0",
            "sha256:4cc5734efd39d06c06b79f2585811672687629fedbadb51833bae66d97ad3f6e",
        ),
        "codex-auth-enrollment-request-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-enrollment-request-v2.schema.json",
            "resources/control-plane/codex-auth-enrollment-request-v2.schema.json",
            "1.1",
            "sha256:7722fba51d97abe6f74d2a2143ed8931ecc55426e487e5dfbc51b26fb685305b",
        ),
        "codex-auth-enrollment-status": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-enrollment-status-v1.schema.json",
            "resources/control-plane/codex-auth-enrollment-status-v1.schema.json",
            "1.0",
            "sha256:ad4a3e527f547280235d28c80582939533b4409c54f9ed0b58e042961e0055cd",
        ),
        "codex-auth-enrollment-status-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-enrollment-status-v2.schema.json",
            "resources/control-plane/codex-auth-enrollment-status-v2.schema.json",
            "1.1",
            "sha256:90e509651f5440dff9008719b1ea490b45a227da5358d81d8832592c05b3939f",
        ),
        "codex-device-challenge": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-device-challenge-v1.schema.json",
            "resources/control-plane/codex-device-challenge-v1.schema.json",
            "1.0",
            "sha256:d9ef194d5832b4a61fc9ed44f6a7a7faeeea510b5e0bbe4ccbe6825df977ab72",
        ),
        "codex-device-challenge-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-device-challenge-v2.schema.json",
            "resources/control-plane/codex-device-challenge-v2.schema.json",
            "1.1",
            "sha256:ad5839177c86cb98d1e4d07524a7069d7cebf329c6631a84b2ea82ea99ee7367",
        ),
        "codex-device-login-status": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-device-login-status-v1.schema.json",
            "resources/control-plane/codex-device-login-status-v1.schema.json",
            "1.0",
            "sha256:9c0a4893930c7a3355e92a08c1e4b0aee25f216783abb0c6b9fca57d112b3abe",
        ),
        "codex-device-login-status-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-device-login-status-v2.schema.json",
            "resources/control-plane/codex-device-login-status-v2.schema.json",
            "1.1",
            "sha256:f990f7fa5042cf963c1a355c16e57e4d755ef852818fda9b7527097088bb794a",
        ),
        "codex-auth-broker-request": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-broker-request-v1.schema.json",
            "resources/control-plane/codex-auth-broker-request-v1.schema.json",
            "1.0",
            "sha256:59e05f2f7c8e4f6a32909459ca369b6f070ddb1b786a78746a22a086549df492",
        ),
        "codex-auth-broker-request-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-broker-request-v2.schema.json",
            "resources/control-plane/codex-auth-broker-request-v2.schema.json",
            "1.1",
            "sha256:324f395ab714578615a05cc4c7ae536c50c6e5c5b7dddb753caf8468b4f99768",
        ),
        "codex-auth-broker-response": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-broker-response-v1.schema.json",
            "resources/control-plane/codex-auth-broker-response-v1.schema.json",
            "1.0",
            "sha256:46a6e4bae0b5011accf1b1a8a3ae5c21edd99a04ac49bea86b1ef3d51caf3d20",
        ),
        "codex-auth-broker-response-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-auth-broker-response-v2.schema.json",
            "resources/control-plane/codex-auth-broker-response-v2.schema.json",
            "1.1",
            "sha256:c3d67e6006962f6edb6ddf9ac2ecfd1102b3c1c6758c190907bc5c97d088312e",
        ),
        "codex-control-command": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-control-command-v1.schema.json",
            "resources/control-plane/codex-control-command-v1.schema.json",
            "1.0",
            "sha256:76f21384e8c15169d1a8329a717e4bc9b4a73d37004816c22511b27b5a8ce32e",
        ),
        "codex-control-command-result": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-control-command-result-v1.schema.json",
            "resources/control-plane/codex-control-command-result-v1.schema.json",
            "1.0",
            "sha256:d6576027af477c9cfc9c96a578810d31731b3bc8196a430cfc8fccdf28ef76ee",
        ),
        "codex-usage-observation": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-usage-observation-v1.schema.json",
            "resources/control-plane/codex-usage-observation-v1.schema.json",
            "1.0",
            "sha256:d5da6cd6b2787dd0ad84222e942e18c4cc89895fc93e8c17ec8e6cb36b43d25b",
        ),
        "codex-control-command-result-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-control-command-result-v2.schema.json",
            "resources/control-plane/codex-control-command-result-v2.schema.json",
            "1.1",
            "sha256:b85c9fea99884c35a22516e532b774d0f2d0840ed7bed37fb7e228b55b0b140f",
        ),
        "codex-usage-observation-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-usage-observation-v2.schema.json",
            "resources/control-plane/codex-usage-observation-v2.schema.json",
            "1.1",
            "sha256:b59739cbd38475abee173861c2675bd73b5e8b373d8010c4d6a0876cdd775835",
        ),
        "codex-control-command-result-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-control-command-result-v3.schema.json",
            "resources/control-plane/codex-control-command-result-v3.schema.json",
            "1.2",
            "sha256:1237bcf1d3497a3531b222b48ac1417db0249695468cd0ff0ec3aae0a0551f39",
        ),
        "codex-control-command-result-v4": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-control-command-result-v4.schema.json",
            "resources/control-plane/codex-control-command-result-v4.schema.json",
            "1.3",
            "sha256:c8119e1b6eba3d3bb7d113e5a16104912eb19bdc1de2ecd804ec5a2cf03a5c78",
        ),
        "codex-capability-snapshot": ControlSchemaResource(
            "schemas/workflow/control-plane/codex-capability-snapshot-v1.schema.json",
            "resources/control-plane/codex-capability-snapshot-v1.schema.json",
            "1.0",
            "sha256:b6f5c1496f5d8cfbf38ef423aec64bf872f652d425b5de68af76356401f1cb77",
        ),
        "worker-capacity-policy": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v1.schema.json",
            "resources/control-plane/worker-capacity-policy-v1.schema.json",
            "1.0",
            "sha256:c412da0b7ee04a1c90b03db71ad5092577cb22a201ba246ea078242c022abc11",
        ),
        "worker-capacity-policy-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v2.schema.json",
            "resources/control-plane/worker-capacity-policy-v2.schema.json",
            "1.1",
            "sha256:c58e43df5add41e956d13cba9207b4e43a919a9d78c32e7b7da8f85218c465a7",
        ),
        "worker-capacity-policy-v3": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v3.schema.json",
            "resources/control-plane/worker-capacity-policy-v3.schema.json",
            "1.2",
            "sha256:83d8c3f258b0aa5b660c7dd75dda3b486e36564d4736767ca01c7a62cf9ee439",
        ),
        "worker-capacity-policy-v4": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v4.schema.json",
            "resources/control-plane/worker-capacity-policy-v4.schema.json",
            "1.3",
            "sha256:6b0c09522db5c6995468a41cc54fdcab4ea3d9df1a5cdcfc8502d0833b47a3e5",
        ),
        "worker-capacity-policy-v5": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v5.schema.json",
            "resources/control-plane/worker-capacity-policy-v5.schema.json",
            "1.4",
            "sha256:e739d0d4085146919a4dc6eea678b4e6e06ec801cebcfd0796fc2793e530eb04",
        ),
        "worker-capacity-policy-v6": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v6.schema.json",
            "resources/control-plane/worker-capacity-policy-v6.schema.json",
            "1.5",
            "sha256:520468dbb9d3c7baef26102f000a854f64dc8da5aea922a0d578c437b439318a",
        ),
        "worker-capacity-policy-v7": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v7.schema.json",
            "resources/control-plane/worker-capacity-policy-v7.schema.json",
            "1.6",
            "sha256:df363249d573da3fc34acbe1272846fc0f54d60efee8dea98b479d6cc3181462",
        ),
        "worker-capacity-policy-v8": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-capacity-policy-v8.schema.json",
            "resources/control-plane/worker-capacity-policy-v8.schema.json",
            "1.7",
            "sha256:433fb4c5edf70304832996fdb21763b9bdcef826880848445b28c8e19156878b",
        ),
        "worker-slot-inventory-v2": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-slot-inventory-v2.schema.json",
            "resources/control-plane/worker-slot-inventory-v2.schema.json",
            "2.0",
            "sha256:48bdd2c0007d324fb99702e31172379d69e7c3de6fe1a27dfb2f734c482507f2",
        ),
        "worker-lease-view": ControlSchemaResource(
            "schemas/workflow/control-plane/worker-lease-view-v1.schema.json",
            "resources/control-plane/worker-lease-view-v1.schema.json",
            "1.0",
            "sha256:b7a85bd9833b6ce29b238dc1f68a4fd63efa11ed1917f470d58cbbdaa82975f7",
        ),
        "execution-preset-evaluation-report": ControlSchemaResource(
            "schemas/workflow/control-plane/execution-preset-evaluation-report-v1.schema.json",
            "resources/control-plane/execution-preset-evaluation-report-v1.schema.json",
            "1.0",
            "sha256:0f02de7729ab8c87ea4152144c60fe3167920811f90f7678f50655ac66eca8d3",
        ),
    }
)

_RESOURCE_ROOT = resources.files("eom_workflow").joinpath("resources")


class ControlSchemaError(ValueError):
    """Raised when an installed control-plane contract is unavailable or malformed."""


def _distribution_version() -> str:
    try:
        return metadata.version("eom-platform")
    except metadata.PackageNotFoundError:
        return "source"


def _resource_error(name: str, reason: str) -> ControlSchemaError:
    return ControlSchemaError(
        f"control-plane schema resource unavailable: {name} ({reason}; "
        f"package=eom_workflow, distribution=eom-platform@{_distribution_version()})"
    )


def _schema_resource(name: str) -> tuple[ControlSchemaResource, Traversable]:
    try:
        entry = CONTROL_SCHEMA_RESOURCES[name]
    except KeyError as exc:
        raise ControlSchemaError(f"unknown control-plane contract schema: {name}") from exc
    parts = entry.resource_path.split("/")
    if parts[:2] != ["resources", "control-plane"] or any(
        part in {"", ".", ".."} for part in parts
    ):
        raise ControlSchemaError(f"control-plane schema resource path is unsafe: {name}")
    resource: Traversable = _RESOURCE_ROOT
    for part in parts[1:]:
        resource = resource.joinpath(part)
    return entry, resource


@lru_cache(maxsize=len(CONTROL_SCHEMA_RESOURCES))
def load_control_schema(name: str) -> dict[str, Any]:
    entry, resource = _schema_resource(name)
    try:
        raw = resource.read_bytes()
    except OSError as exc:
        raise _resource_error(name, "package resource is missing or unreadable") from exc
    if "sha256:" + hashlib.sha256(raw).hexdigest() != entry.sha256:
        raise _resource_error(name, "package resource hash mismatch")
    try:
        value: object = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise ControlSchemaError(f"control-plane schema is not an object: {name}")
        Draft202012Validator.check_schema(value)
    except (UnicodeError, json.JSONDecodeError, SchemaError) as exc:
        raise _resource_error(name, "package resource is malformed") from exc
    return value


def control_schema_inventory() -> tuple[tuple[str, ControlSchemaResource], ...]:
    """Return the deterministic installed control-plane schema inventory."""

    return tuple(sorted(CONTROL_SCHEMA_RESOURCES.items()))


@lru_cache(maxsize=1)
def _control_schema_registry() -> Registry[Any]:
    installed: list[tuple[str, Resource[Any]]] = []
    for name in CONTROL_SCHEMA_RESOURCES:
        schema = load_control_schema(name)
        identifier = schema.get("$id")
        if not isinstance(identifier, str):
            raise _resource_error(name, "schema identifier is missing")
        installed.append((identifier, Resource.from_contents(schema)))
    # V4 plans reuse the Catalog-owned document-source definition instead of duplicating it.
    from eom_catalog_contracts import load_schema

    for name in (
        "educational-document-knowledge-source-v5",
        "material-learning-types-v1",
        "source-score-v2",
        "material-learning-prepared-v3",
        "material-learning-discovery-work-v1",
        "material-learning-extraction-work-v1",
        "knowledge-types",
        "knowledge-analysis-types-v2",
        "knowledge-analysis-types-v3",
        "knowledge-analysis-types-v4",
        "knowledge-analysis-types-v5",
        "knowledge-analysis-solution-types-v1",
        "knowledge-analysis-solution-types-v2",
        "knowledge-analysis-request-v9",
        "evidence-bundle-manifest-v5",
        "item-origin-types",
        "legacy-assessment-types",
        "legacy-item-extraction-request",
        "external-item-learning-work-input-v1",
        "external-item-learning-work-input-v2",
        "external-item-learning-source-v1",
        "external-item-learning-page-set-v1",
        "external-item-preview-manifest-v1",
        "legacy-item-editorial-compatibility-request",
        "past-exam-variation-request",
        "registered-item-variation-source-v1",
        "educational-retrieval-requirement",
        "educational-retrieval-requirement-v2",
        "educational-retrieval-requirement-v3",
        "item-inference-transfer",
        "item-inference-transfer-experiment",
        "item-inference-transfer-embedding",
        "system-rag-similarity-delivery",
        "system-rag-similarity-context",
        "system-rag-similarity-delivery-v2",
        "public-solution-similarity-v3",
        "public-solution-embedding-entry-v1",
        "public-solution-embedding-index-v3",
        "public-solution-text-v1",
        "public-solution-query-v2",
        "embedding-reference-query",
        "review-textbook-evidence",
        "pdf-document-review-intake-response",
        "evidence-bundle-publication-result-v3",
        "evidence-bundle-publication-result-v4",
    ):
        schema = load_schema(name)
        identifier = schema.get("$id")
        if not isinstance(identifier, str):
            raise _resource_error(name, "Catalog schema identifier is missing")
        installed.append((identifier, Resource.from_contents(schema)))
    return Registry().with_resources(installed)


def validate_control_contract(name: str, value: object) -> None:
    """Validate a value against a closed installed JSON Schema 2020-12 contract."""

    Draft202012Validator(
        load_control_schema(name),
        format_checker=FormatChecker(),
        registry=_control_schema_registry(),
    ).validate(value)
