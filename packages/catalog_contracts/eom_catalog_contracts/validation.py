"""JSON Schema 2020-12 validation backed by package-owned resources."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import metadata
from importlib.resources import files
from importlib.resources.abc import Traversable
from types import MappingProxyType
from typing import Any

from eom_protocol.general_chat_worker_messages import (
    CHAT_WORKER_TICKET_SCHEMA,
    load_chat_worker_ticket_schema,
)
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError
from referencing import Registry, Resource


@dataclass(frozen=True)
class CatalogSchemaResource:
    """Immutable identity for one runtime Catalog Contract schema."""

    canonical_path: str
    resource_path: str
    schema_version: str
    sha256: str


CATALOG_SCHEMA_RESOURCES: Mapping[str, CatalogSchemaResource] = MappingProxyType(
    {
        "catalog-kakao-supervised-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-supervised-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-supervised-v1.schema.json",
            "1.0",
            "sha256:7af0a7702c0b3ded1d096d10309a78d1b45fa56ce8a5c879bc4507457c2a135f",
        ),
        "catalog-kakao-supervised-source-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-supervised-source-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-supervised-source-v1.schema.json",
            "1.0",
            "sha256:94fb51605632f7baa2e9fa68db6cc6f14183eac1a293894b7a9e245233bc1224",
        ),
        "kakao-study-reference-images-v1": CatalogSchemaResource(
            "schemas/kakao-archive/study-reference-images-v1.schema.json",
            "resources/kakao-archive/study-reference-images-v1.schema.json",
            "1.0",
            "sha256:cdfe03bd18773de3a9c854bd2d0981a4fb3781bf80c36942e423bb4caaa285c9",
        ),
        "catalog-kakao-study-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-study-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-study-v1.schema.json",
            "1.0",
            "sha256:3c74e17b21e342dc98908580f0aeb31aa35d494bfba6aabaf52f9ec7e7ac31c0",
        ),
        "kakao-study-export-v1": CatalogSchemaResource(
            "schemas/kakao-archive/study-export-v1.schema.json",
            "resources/kakao-archive/study-export-v1.schema.json",
            "1.0",
            "sha256:8b2e35b043d4414c5252025bc6e57256a6c268a3981f0e7120e0d65cb2b77a7d",
        ),
        "kakao-study-store-v1": CatalogSchemaResource(
            "schemas/kakao-archive/study-store-v1.schema.json",
            "resources/kakao-archive/study-store-v1.schema.json",
            "1.0",
            "sha256:2baa1b8d18839c21367884da9a14999b8748b2f9925cfd520776b3a278eea5ce",
        ),
        "kakao-concept-knowledge-v1": CatalogSchemaResource(
            "schemas/kakao-archive/concept-knowledge-v1.schema.json",
            "resources/kakao-archive/concept-knowledge-v1.schema.json",
            "1.0",
            "sha256:0e538225f8d9967501a5d04e17ce135edee0b78c5817aa06b6b76585bc16e56d",
        ),
        "kakao-concept-authorization-v1": CatalogSchemaResource(
            "schemas/kakao-archive/concept-authorization-v1.schema.json",
            "resources/kakao-archive/concept-authorization-v1.schema.json",
            "1.0",
            "sha256:9d444d554d755f98a650ad981d195218263d52894abbf626696831c077c2e94b",
        ),
        "kakao-report-authorization-v1": CatalogSchemaResource(
            "schemas/kakao-archive/report-authorization-v1.schema.json",
            "resources/kakao-archive/report-authorization-v1.schema.json",
            "1.0",
            "sha256:8675471fa9a64590544a24c6bb12829805caf9f3bd24c9cd4ee586ef6949afff",
        ),
        "kakao-report-group-review-v1": CatalogSchemaResource(
            "schemas/kakao-archive/report-group-review-v1.schema.json",
            "resources/kakao-archive/report-group-review-v1.schema.json",
            "1.0",
            "sha256:6653c154375de6e947f51c9d49d63be4daf3203df953801e245a2acc0f95fc45",
        ),
        "kakao-report-review-receipt-v1": CatalogSchemaResource(
            "schemas/kakao-archive/report-review-receipt-v1.schema.json",
            "resources/kakao-archive/report-review-receipt-v1.schema.json",
            "1.0",
            "sha256:a668b5db1ba3852e1dc62d687d36e27a7ae263cd910405d732882a1eadfe6f1d",
        ),
        "kakao-report-review-links-v1": CatalogSchemaResource(
            "schemas/kakao-archive/report-review-links-v1.schema.json",
            "resources/kakao-archive/report-review-links-v1.schema.json",
            "1.0",
            "sha256:991b871ecd4b4cb1e4a290820df5ccf53c4cc77c942449c5d85e8f09e24d41bf",
        ),
        "kakao-concept-task-store-v1": CatalogSchemaResource(
            "schemas/kakao-archive/concept-task-store-v1.schema.json",
            "resources/kakao-archive/concept-task-store-v1.schema.json",
            "1.0",
            "sha256:3aa2f8cca2d01af138ec82e5869e6c65919cd327d21177113638dc78423c80b8",
        ),
        "kakao-question-edit-context-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-edit-context-v1.schema.json",
            "resources/kakao-archive/question-edit-context-v1.schema.json",
            "1.0",
            "sha256:ac40f4d144960ed6e6ce3da7b61c55b7ec4ad742860d1cbc03b0e8aa9f4578f3",
        ),
        "kakao-question-candidate-page-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-candidate-page-v1.schema.json",
            "resources/kakao-archive/question-candidate-page-v1.schema.json",
            "1.0",
            "sha256:cfd6f3b04a42536dd36ab6327a64ed819777aefcff6eebf6a0bbd20b7bd49d33",
        ),
        "catalog-kakao-capture-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-capture-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-capture-v1.schema.json",
            "1.0",
            "sha256:b32fca6bf3550c852c985fe8edb0acdee632be3a026e5bcc5f6c27648d3e28e5",
        ),
        "catalog-kakao-photo-check-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-photo-check-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-photo-check-v1.schema.json",
            "1.0",
            "sha256:2eded96719157c4aa3122bc01721d5c48d70c02b0340cbfcc048d3b28c1a700e",
        ),
        "kakao-manual-capture-intake-v1": CatalogSchemaResource(
            "schemas/kakao-archive/manual-capture-intake-v1.schema.json",
            "resources/kakao-archive/manual-capture-intake-v1.schema.json",
            "1.0",
            "sha256:145cf20ec4090fe4c91990b1fcc7cd6e0b68761013eb975147dadaffe7c593ac",
        ),
        "kakao-collection-attempt-v1": CatalogSchemaResource(
            "schemas/kakao-archive/collection-attempt-v1.schema.json",
            "resources/kakao-archive/collection-attempt-v1.schema.json",
            "1.0",
            "sha256:556891aa763322c81a9e9dd6cc59ec153e0dc5bbbb434bdcc3a4abf9ca9917bc",
        ),
        "kakao-collection-browser-v1": CatalogSchemaResource(
            "schemas/kakao-archive/collection-browser-v1.schema.json",
            "resources/kakao-archive/collection-browser-v1.schema.json",
            "1.0",
            "sha256:a006b419250b45c55ff41ef1fb80eaeb07b016f5e20ae1cbc470b2c941f16a58",
        ),
        "kakao-collection-intent-v1": CatalogSchemaResource(
            "schemas/kakao-archive/collection-intent-v1.schema.json",
            "resources/kakao-archive/collection-intent-v1.schema.json",
            "1.0",
            "sha256:282199108d668a9cf8f910f231faed4dc636bc3baa07e4ed0ed1a71b04bf8a05",
        ),
        "kakao-periodic-plan-v1": CatalogSchemaResource(
            "schemas/kakao-archive/periodic-plan-v1.schema.json",
            "resources/kakao-archive/periodic-plan-v1.schema.json",
            "1.0",
            "sha256:b6f53c06ec5fc62d6c30bb91d6801b7bff959485901bd260e74d77c30dfd8238",
        ),
        "kakao-periodic-resume-v1": CatalogSchemaResource(
            "schemas/kakao-archive/periodic-resume-v1.schema.json",
            "resources/kakao-archive/periodic-resume-v1.schema.json",
            "1.0",
            "sha256:a14e0d83470a22856a294d3dc422f8aa1b142142f6d8e64755fdb4f70e87439f",
        ),
        "catalog-kakao-collection-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-collection-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-collection-v1.schema.json",
            "1.0",
            "sha256:d2d44e3668767369e5eb532b1316147414b535046368235ba47f6ceb19c9bc26",
        ),
        "catalog-kakao-collection-view-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-collection-view-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-collection-view-v1.schema.json",
            "1.0",
            "sha256:c23180ee7bbd8000a6ca6703660c873b5484bd5967e08260c8d7187ffb78d13b",
        ),
        "catalog-kakao-periodic-recovery-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-periodic-recovery-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-periodic-recovery-v1.schema.json",
            "1.0",
            "sha256:6efb328cfede53b010840480da7a1fb6665d0875711c096af279d90019585a3e",
        ),
        "kakao-roster-schedule-resume-v1": CatalogSchemaResource(
            "schemas/kakao-archive/roster-schedule-resume-v1.schema.json",
            "resources/kakao-archive/roster-schedule-resume-v1.schema.json",
            "1.0",
            "sha256:6bfe1fcc957cedcf6aaeff86e7523a0e62fcd5148c85073e7405eb24e3513939",
        ),
        "catalog-kakao-roster-recovery-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-roster-recovery-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-roster-recovery-v1.schema.json",
            "1.0",
            "sha256:e14354606a364d9b58f89655ebeacdefbf4ca66ac0b9e5d477547de7f6ad3eab",
        ),
        "kakao-manual-room-intake-v1": CatalogSchemaResource(
            "schemas/kakao-archive/manual-room-intake-v1.schema.json",
            "resources/kakao-archive/manual-room-intake-v1.schema.json",
            "1.0",
            "sha256:8f06579610a3c86d2a11e7d7cd4642607f80ab763cc9d4d69432258e24b672ff",
        ),
        "kakao-csv-popup-room-proof-v1": CatalogSchemaResource(
            "schemas/kakao-archive/csv-popup-room-proof-v1.schema.json",
            "resources/kakao-archive/csv-popup-room-proof-v1.schema.json",
            "1.0",
            "sha256:0cecdc0505a595f71ee166d4d8354f437f444d1ad7554bfa0b6c38f5ac8df83a",
        ),
        "catalog-kakao-question-compose-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-question-compose-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-question-compose-v1.schema.json",
            "1.0",
            "sha256:a21d1352fd4218d2954283c69ea873f37da4cce2b0b71d7d212d7110192c6865",
        ),
        "kakao-question-composition-result-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-composition-result-v1.schema.json",
            "resources/kakao-archive/question-composition-result-v1.schema.json",
            "1.0",
            "sha256:eac08490587fbd407852023c200b4a80041fedf8bf028ac60c4409b67d7f5935",
        ),
        "kakao-question-compose-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-compose-v1.schema.json",
            "resources/kakao-archive/question-compose-v1.schema.json",
            "1.0",
            "sha256:2b9695998991261a655a921d3c0789bd23a2cf5b6b33dafee583bfe8f8b47e94",
        ),
        "catalog-kakao-concept-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-concept-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-concept-v1.schema.json",
            "1.0",
            "sha256:edc833881da8be50731d2e13e4fec4d6c33e8660626ab45fc6c19a4cddcbe644",
        ),
        "catalog-kakao-delivery-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-delivery-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-delivery-v1.schema.json",
            "1.0",
            "sha256:5f08e68528420df0526c2a06882030168be6c545998fc821f805765eac7762b7",
        ),
        "catalog-kakao-delivery-v2": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-delivery-v2.schema.json",
            "resources/kakao-archive/catalog-kakao-delivery-v2.schema.json",
            "2.0",
            "sha256:f3962c527fccda6ef672ce669404ec72dab01d49db3794657d5e95acbcf0c052",
        ),
        "catalog-kakao-question-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-question-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-question-v1.schema.json",
            "1.0",
            "sha256:352b540ddbe7a2da58cd5aa9565e730bb703b3ca78fc72abab39b892ab465182",
        ),
        "kakao-export-store-v1": CatalogSchemaResource(
            "schemas/kakao-archive/export-store-v1.schema.json",
            "resources/kakao-archive/export-store-v1.schema.json",
            "1.0",
            "sha256:99bed83e003cb46b523ae00ca710b73f23fa079594cc66ce3e91c03466debd8c",
        ),
        "kakao-export-store-v2": CatalogSchemaResource(
            "schemas/kakao-archive/export-store-v2.schema.json",
            "resources/kakao-archive/export-store-v2.schema.json",
            "2.0",
            "sha256:f02c5fd52c8680362c04811577aecee90ada6aeb638abc2a286281bd9eb0ed61",
        ),
        "kakao-packet-store-v1": CatalogSchemaResource(
            "schemas/kakao-archive/packet-store-v1.schema.json",
            "resources/kakao-archive/packet-store-v1.schema.json",
            "1.0",
            "sha256:89dc944ad449339d7aa8a56a8f63189bd257cf8912ce81dca632a0efd4559939",
        ),
        "kakao-question-store-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-store-v1.schema.json",
            "resources/kakao-archive/question-store-v1.schema.json",
            "1.0",
            "sha256:99a822a3fb39ff4eb9171514b9fa9828cc94fe59b270f39e0c01690a2017273c",
        ),
        "kakao-question-source-refresh-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-source-refresh-v1.schema.json",
            "resources/kakao-archive/question-source-refresh-v1.schema.json",
            "1.0",
            "sha256:41f1090fe8832eefd39cf512c332e874b6c8e949890bb0d01e214cf7010236e7",
        ),
        "kakao-media-blob-v1": CatalogSchemaResource(
            "schemas/kakao-archive/media-blob-v1.schema.json",
            "resources/kakao-archive/media-blob-v1.schema.json",
            "1.0",
            "sha256:afb0665d3562b23294e36561961876b79f578ea7104b33c744d6474afc3bd369",
        ),
        "catalog-kakao-manual-request-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-manual-request-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-manual-request-v1.schema.json",
            "1.0",
            "sha256:e9ee71fe6fc3482420bd3d00477c7d939a354a7e686ccc3e8821547e4f141fd9",
        ),
        "catalog-kakao-manual-response-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-manual-response-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-manual-response-v1.schema.json",
            "1.0",
            "sha256:fe425dc596b6b5ea1e7c584c981a142f8269ee184a559000595866b165defc1d",
        ),
        "kakao-manual-window-v1": CatalogSchemaResource(
            "schemas/kakao-archive/manual-window-v1.schema.json",
            "resources/kakao-archive/manual-window-v1.schema.json",
            "1.0",
            "sha256:2db33aaeab77a6c6dfaceb0648848812f9c74b60eaf02cf2f1686c52cda90e1d",
        ),
        "catalog-kakao-manual-window-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-manual-window-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-manual-window-v1.schema.json",
            "1.0",
            "sha256:4b2e2eb239d1f9dfce98c318a984d1a3fc7744ae07aa245bead21c0fb069581f",
        ),
        "catalog-kakao-room-request-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-room-request-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-room-request-v1.schema.json",
            "1.0",
            "sha256:9c5c26bb544f32c29cc3cb14f78a762c58e9a2ff1728ce21b7dce87b7d73a4f2",
        ),
        "catalog-kakao-room-response-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-room-response-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-room-response-v1.schema.json",
            "1.0",
            "sha256:b8de7dfc59b706d31116415fc560f867b2f66047b864fcad6dd001875ff25139",
        ),
        "kakao-source-admission-v1": CatalogSchemaResource(
            "schemas/kakao-archive/source-admission-v1.schema.json",
            "resources/kakao-archive/source-admission-v1.schema.json",
            "1.0",
            "sha256:b4a7737b89f5d5290bd7876c7c76d679398a30c326a8f9bdaed2c849a15e089c",
        ),
        "kakao-source-resolution-v1": CatalogSchemaResource(
            "schemas/kakao-archive/source-resolution-v1.schema.json",
            "resources/kakao-archive/source-resolution-v1.schema.json",
            "1.0",
            "sha256:d16ba6932eb0943c209e19486bae3913a829a8edd5d842f15ed9453efcae3600",
        ),
        "kakao-source-admission-v2": CatalogSchemaResource(
            "schemas/kakao-archive/source-admission-v2.schema.json",
            "resources/kakao-archive/source-admission-v2.schema.json",
            "2.0",
            "sha256:3bd9818454b9c8c94fe7c27a2a2fed766422e2c3997b5e45d2c02f9f7f77ccc0",
        ),
        "kakao-source-resolution-v2": CatalogSchemaResource(
            "schemas/kakao-archive/source-resolution-v2.schema.json",
            "resources/kakao-archive/source-resolution-v2.schema.json",
            "2.0",
            "sha256:1922f1b0894df5bd45f183c8667ba8acb20c3ca516c8a9a7c520bd4e8572400d",
        ),
        "kakao-supervised-source-proof-v1": CatalogSchemaResource(
            "schemas/kakao-archive/supervised-source-proof-v1.schema.json",
            "resources/kakao-archive/supervised-source-proof-v1.schema.json",
            "1.0",
            "sha256:13d6bc73faf5bdbbc6c390c636fc6387e6cb46a5f1be640ba35a83f2a632bc05",
        ),
        "kakao-student-archive-manifest-v1": CatalogSchemaResource(
            "schemas/kakao-archive/student-archive-manifest-v1.schema.json",
            "resources/kakao-archive/student-archive-manifest-v1.schema.json",
            "1.0",
            "sha256:ead6f1ca8c7396a973af5426452dd1ef937a005082984175fabb4172980f7d19",
        ),
        "kakao-capture-review-photos-v1": CatalogSchemaResource(
            "schemas/kakao-archive/capture-review-photos-v1.schema.json",
            "resources/kakao-archive/capture-review-photos-v1.schema.json",
            "1.0",
            "sha256:65d2aafa8616abf46f0055833fbbaeb8e5b6920817566c9bdc77c318ff7acaf2",
        ),
        "kakao-report-batch-create-v1": CatalogSchemaResource(
            "schemas/kakao-archive/report-batch-create-v1.schema.json",
            "resources/kakao-archive/report-batch-create-v1.schema.json",
            "1.0",
            "sha256:2f050c86bd5a76c3944d496d6c1ee604730d7d63b3f036555c6794b7db8ab26a",
        ),
        "kakao-report-batch-state-v1": CatalogSchemaResource(
            "schemas/kakao-archive/report-batch-state-v1.schema.json",
            "resources/kakao-archive/report-batch-state-v1.schema.json",
            "1.0",
            "sha256:f36f82f8a795f1b8380a79ff617a8c481bdf481cf84ce805732ccf094896cc8d",
        ),
        "catalog-kakao-report-workspace-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-report-workspace-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-report-workspace-v1.schema.json",
            "1.0",
            "sha256:5f85a759445721c1cb0cde36726a89a70fd22b9698eb3f6b79631bc0340d2383",
        ),
        "catalog-kakao-report-workspace-v2": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-report-workspace-v2.schema.json",
            "resources/kakao-archive/catalog-kakao-report-workspace-v2.schema.json",
            "2.0",
            "sha256:199164e850e7cba0f9677728311705cd129235c905e2e1c3578b6669efea923e",
        ),
        "kakao-report-evidence-index-v1": CatalogSchemaResource(
            "schemas/kakao-archive/report-evidence-index-v1.schema.json",
            "resources/kakao-archive/report-evidence-index-v1.schema.json",
            "1.0",
            "sha256:05ac1bc35a7c2519ca84969d7b50f48ff1c69b1b370d4aa6614f02c46db891fa",
        ),
        "kakao-student-roster-v1": CatalogSchemaResource(
            "schemas/kakao-archive/student-roster-v1.schema.json",
            "resources/kakao-archive/student-roster-v1.schema.json",
            "1.0",
            "sha256:b62f7c3839538b9b501fa44c36711c99068e5105c7da9a89cea5a52225342d62",
        ),
        "catalog-kakao-roster-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-roster-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-roster-v1.schema.json",
            "1.0",
            "sha256:7b35b78747b2e966b5ef67085e83da19f67725994acf63774aa3fb27ca81738f",
        ),
        "kakao-capability-verification-v1": CatalogSchemaResource(
            "schemas/kakao-archive/capability-verification-v1.schema.json",
            "resources/kakao-archive/capability-verification-v1.schema.json",
            "1.0",
            "sha256:41af0786f103cbf0735ca808df3448d5b5743959272a7902e1bf1d57c0b42dda",
        ),
        "kakao-roster-room-capability-v1": CatalogSchemaResource(
            "schemas/kakao-archive/roster-room-capability-v1.schema.json",
            "resources/kakao-archive/roster-room-capability-v1.schema.json",
            "1.0",
            "sha256:6590569a1c80175acb6bf716f123474210d9b98cd03b1f22d4b5e03f15195484",
        ),
        "kakao-roster-room-capability-v2": CatalogSchemaResource(
            "schemas/kakao-archive/roster-room-capability-v2.schema.json",
            "resources/kakao-archive/roster-room-capability-v2.schema.json",
            "2.0",
            "sha256:57db1ef2f599388e015cee8dd667d32a09db93b48f4ac0e4e0beb661174e7236",
        ),
        "kakao-roster-coverage-approval-v1": CatalogSchemaResource(
            "schemas/kakao-archive/roster-coverage-approval-v1.schema.json",
            "resources/kakao-archive/roster-coverage-approval-v1.schema.json",
            "1.0",
            "sha256:bb1b3bd2120c70f3c0a3cc1f9407d61608f86b5ca6d021e8cc0a2f23ca6df73d",
        ),
        "kakao-room-directory-v1": CatalogSchemaResource(
            "schemas/kakao-archive/room-directory-v1.schema.json",
            "resources/kakao-archive/room-directory-v1.schema.json",
            "1.0",
            "sha256:645346cd90cb882eed807d86f9dc4fe2683ad90a285cf6df657d7534237796df",
        ),
        "kakao-manual-session-v1": CatalogSchemaResource(
            "schemas/kakao-archive/manual-session-v1.schema.json",
            "resources/kakao-archive/manual-session-v1.schema.json",
            "1.0",
            "sha256:4152358de7c3bc97d430d72e8327b432707261ecdfa8e9a2e914181fdcdc704e",
        ),
        "kakao-manual-execution-v1": CatalogSchemaResource(
            "schemas/kakao-archive/manual-execution-v1.schema.json",
            "resources/kakao-archive/manual-execution-v1.schema.json",
            "1.0",
            "sha256:876b6a28a8947772efe3e47cb29b405e0271a90449f2196d4c29a6813cc372bf",
        ),
        "catalog-kakao-student-request-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-student-request-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-student-request-v1.schema.json",
            "1.0",
            "sha256:8795e17941ac9efb2e801b139b70a3a5b54b1a10f2a72b028a1192a536ee02bb",
        ),
        "catalog-kakao-student-response-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-student-response-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-student-response-v1.schema.json",
            "1.0",
            "sha256:b040e86b94c7097fef8a4d74838ad6ee3bf5c16dd35cfd50885aa8c5834054e2",
        ),
        "kakao-question-manifest-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-manifest-v1.schema.json",
            "resources/kakao-archive/question-manifest-v1.schema.json",
            "1.0",
            "sha256:052eb028ec65583d3a3048630af5c29589c5ab2c48f636d703630a510be9f6aa",
        ),
        "kakao-question-edit-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-edit-v1.schema.json",
            "resources/kakao-archive/question-edit-v1.schema.json",
            "1.0",
            "sha256:e2d743cdf0edbe73e63ab47e9747ff9cae44456beae7cdaa5a1595e12e39a7c1",
        ),
        "kakao-question-packet-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-packet-v1.schema.json",
            "resources/kakao-archive/question-packet-v1.schema.json",
            "1.0",
            "sha256:be9699e9cc007280865d4af6a697d83c7bfa81206b48f3010f39954ece464387",
        ),
        "kakao-student-directory-v1": CatalogSchemaResource(
            "schemas/kakao-archive/student-directory-v1.schema.json",
            "resources/kakao-archive/student-directory-v1.schema.json",
            "1.0",
            "sha256:59ef3b6fda1fdc8c4e495ff7d887bb684caddfb422468e4b85a052d1c90b45ac",
        ),
        "catalog-kakao-binding-request-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-binding-request-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-binding-request-v1.schema.json",
            "1.0",
            "sha256:12afabd2c79dc7c2eb59aeaca017d74c6ce6765500f543b32fd2f5c45a3485d2",
        ),
        "catalog-kakao-binding-response-v1": CatalogSchemaResource(
            "schemas/kakao-archive/catalog-kakao-binding-response-v1.schema.json",
            "resources/kakao-archive/catalog-kakao-binding-response-v1.schema.json",
            "1.0",
            "sha256:b7e8dda075ec90ec956fbe16b3fdc333e813d1c7b7b813a8c89a1a93884a6433",
        ),
        "kakao-source-binding-v1": CatalogSchemaResource(
            "schemas/kakao-archive/source-binding-v1.schema.json",
            "resources/kakao-archive/source-binding-v1.schema.json",
            "1.0",
            "sha256:189c6ed074c89db5aa8cd8689e0e35dcfe710e5ca43c92073b64ea4157e27d0a",
        ),
        "kakao-source-binding-create-v1": CatalogSchemaResource(
            "schemas/kakao-archive/source-binding-create-v1.schema.json",
            "resources/kakao-archive/source-binding-create-v1.schema.json",
            "1.0",
            "sha256:c6cab7536dd8faace45261ac511f54dcea9e76cb94dc9f82fe9846e9dff81f6c",
        ),
        "kakao-source-binding-command-v1": CatalogSchemaResource(
            "schemas/kakao-archive/source-binding-command-v1.schema.json",
            "resources/kakao-archive/source-binding-command-v1.schema.json",
            "1.0",
            "sha256:e337c1282267b6ff4299440fb7637bd7614d9c93b4e0ce4d173ef0eb0d94e95e",
        ),
        "kakao-room-snapshot-v1": CatalogSchemaResource(
            "schemas/kakao-archive/room-snapshot-v1.schema.json",
            "resources/kakao-archive/room-snapshot-v1.schema.json",
            "1.0",
            "sha256:7757f7e013832743599d6591585bed63aaff731a175863633bbbb67bff4343dd",
        ),
        "kakao-message-normalization-v1": CatalogSchemaResource(
            "schemas/kakao-archive/message-normalization-v1.schema.json",
            "resources/kakao-archive/message-normalization-v1.schema.json",
            "1.0",
            "sha256:e22806579fabb51a682f49747a8b1eff5e7508b08aa53480134444e01c3da407",
        ),
        "kakao-question-candidates-v1": CatalogSchemaResource(
            "schemas/kakao-archive/question-candidates-v1.schema.json",
            "resources/kakao-archive/question-candidates-v1.schema.json",
            "1.0",
            "sha256:dee998b3993cf327abf26911835ac278439818a2df97dc859009b051ac51f288",
        ),
        "source-score-v2": CatalogSchemaResource(
            "schemas/external-item/source-score-v2.schema.json",
            "resources/external-item/source-score-v2.schema.json",
            "2.0",
            "sha256:37cdf2444f45ccf30fc8c09d84075447c3c111ff687a6152407f59ff4d25e4b1",
        ),
        "material-learning-role-receipt-v3": CatalogSchemaResource(
            "schemas/material-learning/material-learning-role-receipt-v3.schema.json",
            "resources/material-learning/material-learning-role-receipt-v3.schema.json",
            "3.0",
            "sha256:a6790646499011eeb2e458e2cd6bafbb02f27011a7c431b5912bd1e0ffc9dc2d",
        ),
        "material-learning-role-receipt-v2": CatalogSchemaResource(
            "schemas/material-learning/material-learning-role-receipt-v2.schema.json",
            "resources/material-learning/material-learning-role-receipt-v2.schema.json",
            "2.0",
            "sha256:e0e6a589b0d38dcfcc4766bebba090594c8e9ed60915c1eda6e8de234c646cc5",
        ),
        "material-native-score-reanalysis-v1": CatalogSchemaResource(
            "schemas/material-learning/native-score-reanalysis-v1.schema.json",
            "resources/material-learning/native-score-reanalysis-v1.schema.json",
            "1.0",
            "sha256:eed28fc4b48f30c39afd70c6c32fe523987202c6fb4efe7a9c69575b4fa1a805",
        ),
        "material-learning-item-lineage-v4": CatalogSchemaResource(
            "schemas/material-learning/item-lineage-v4.schema.json",
            "resources/material-learning/item-lineage-v4.schema.json",
            "4.0",
            "sha256:d92ba7670fb4647af4361181fa07417ffffb4d5c3b4197686b70c229ac9b2fdc",
        ),
        "material-learning-item-lineage-v3": CatalogSchemaResource(
            "schemas/material-learning/item-lineage-v3.schema.json",
            "resources/material-learning/item-lineage-v3.schema.json",
            "3.0",
            "sha256:bd5210b25f0021fda103ca458a535f6a1e84ff63bd4c6ce99792d548ea9aad86",
        ),
        "material-learning-item-lineage-v2": CatalogSchemaResource(
            "schemas/material-learning/item-lineage-v2.schema.json",
            "resources/material-learning/item-lineage-v2.schema.json",
            "2.0",
            "sha256:56b7b14d3d5b3c1ef3cdc434799b8eeb2aebfd257e771441f7821c48feb1b6ca",
        ),
        "material-native-visual-correction-command-v1": CatalogSchemaResource(
            "schemas/material-learning/material-native-visual-correction-command-v1.schema.json",
            "resources/material-learning/material-native-visual-correction-command-v1.schema.json",
            "1.0",
            "sha256:9091863de2a2186f254bfad1bd4f810823fc02b9f9f9412a0d8e9fbdd22d5713",
        ),
        "material-native-visual-correction-prepared-v1": CatalogSchemaResource(
            "schemas/material-learning/material-native-visual-correction-prepared-v1.schema.json",
            "resources/material-learning/material-native-visual-correction-prepared-v1.schema.json",
            "1.0",
            "sha256:f2a57e52abfd67521a3e4de76bdeddb21a4b640395f98123fc8bc8971e2e9eb3",
        ),
        "material-native-visual-correction-result-v1": CatalogSchemaResource(
            "schemas/material-learning/material-native-visual-correction-result-v1.schema.json",
            "resources/material-learning/material-native-visual-correction-result-v1.schema.json",
            "1.0",
            "sha256:02bfe8cf705c2873a257cda827e11a02fba9b8c81749c2c53db2e7244c6d8665",
        ),
        "material-native-visual-coverage-v1": CatalogSchemaResource(
            "schemas/material-learning/material-native-visual-coverage-v1.schema.json",
            "resources/material-learning/material-native-visual-coverage-v1.schema.json",
            "1.0",
            "sha256:347a2267af33619d6622854e2532b6fe0afeb8a86b0a0f9b0e9d34adbe2b13ca",
        ),
        "material-learning-db-entry-v2": CatalogSchemaResource(
            "schemas/material-learning/db-entry-v2.schema.json",
            "resources/material-learning/db-entry-v2.schema.json",
            "2.0",
            "sha256:3dd82d3b33c99bfc0309d2ab866c57a53dcd09a129f58a08698c00e79e0faa15",
        ),
        "material-learning-db-entry-v3": CatalogSchemaResource(
            "schemas/material-learning/db-entry-v3.schema.json",
            "resources/material-learning/db-entry-v3.schema.json",
            "3.0",
            "sha256:28d9537074ad081a2228eb5074e276ac91a1fb9c2f7f5eed25658acdd49fdf06",
        ),
        "material-native-item-read-request-v1": CatalogSchemaResource(
            "schemas/material-learning/native-item-read-request-v1.schema.json",
            "resources/material-learning/native-item-read-request-v1.schema.json",
            "1.0",
            "sha256:28263119096697bb0c875df7ec12e9544ca7c781fc670776fa240a2404dc8290",
        ),
        "material-native-item-read-response-v1": CatalogSchemaResource(
            "schemas/material-learning/native-item-read-response-v1.schema.json",
            "resources/material-learning/native-item-read-response-v1.schema.json",
            "1.0",
            "sha256:d0a080c16cdd949d63506703cf2177c25e64c471b1db00a12adb8d977d5e1af8",
        ),
        "material-native-exam-prepare-v1": CatalogSchemaResource(
            "schemas/material-learning/native-exam-prepare-v1.schema.json",
            "resources/material-learning/native-exam-prepare-v1.schema.json",
            "1.0",
            "sha256:63664ceda40e6f6b1576180ac0a1176cf580ed47b89d46b88b3cf9209aaf424c",
        ),
        "material-native-exam-upload-v1": CatalogSchemaResource(
            "schemas/material-learning/native-exam-upload-v1.schema.json",
            "resources/material-learning/native-exam-upload-v1.schema.json",
            "1.0",
            "sha256:faa8a61739d44e7af3bdef97c67e13a2f9d632e5b88e1e633199ee716fe06f90",
        ),
        "material-native-exam-bundle-v1": CatalogSchemaResource(
            "schemas/material-learning/native-exam-bundle-v1.schema.json",
            "resources/material-learning/native-exam-bundle-v1.schema.json",
            "1.0",
            "sha256:544599f2208f590470c7a1bf46ec0a99137fa3f5a30d0f676c88dd6976e7bb4a",
        ),
        "material-learning-create-v2": CatalogSchemaResource(
            "schemas/material-learning/material-learning-create-v2.schema.json",
            "resources/material-learning/material-learning-create-v2.schema.json",
            "2.0",
            "sha256:410f3d1f6b770d418c82c7e79a2423566bd967e306d44a3e783da6938e85ff94",
        ),
        "material-learning-intake-v2": CatalogSchemaResource(
            "schemas/material-learning/material-learning-intake-v2.schema.json",
            "resources/material-learning/material-learning-intake-v2.schema.json",
            "2.0",
            "sha256:91686af5cdf2feaccbe65b30b656b839984194593bbc28867fac1820b129b1e0",
        ),
        "material-learning-preparation-input-v2": CatalogSchemaResource(
            "schemas/material-learning/material-learning-preparation-input-v2.schema.json",
            "resources/material-learning/material-learning-preparation-input-v2.schema.json",
            "2.0",
            "sha256:9618699adbe9756b7ec1db317806be633c365767d4b49a22a4c6a9ab1f9213b7",
        ),
        "material-learning-prepared-v2": CatalogSchemaResource(
            "schemas/material-learning/material-learning-prepared-v2.schema.json",
            "resources/material-learning/material-learning-prepared-v2.schema.json",
            "2.0",
            "sha256:926808ff406e4aadd31ae03b59d4fda9c623645de72f3615e6c5cb2d8d38d06f",
        ),
        "material-learning-prepared-v3": CatalogSchemaResource(
            "schemas/material-learning/material-learning-prepared-v3.schema.json",
            "resources/material-learning/material-learning-prepared-v3.schema.json",
            "3.0",
            "sha256:f4cc10d9f600078c505720e71d8a44500c1c01390b175889fa2e18db868c9c40",
        ),
        "material-native-item-binding-v1": CatalogSchemaResource(
            "schemas/material-learning/native-item-binding-v1.schema.json",
            "resources/material-learning/native-item-binding-v1.schema.json",
            "1.0",
            "sha256:b793d18c7cab6b5c5ac73267aa82065c29c0170d498c150fda7a56359eb0cddf",
        ),
        "material-learning-item-metadata-v2": CatalogSchemaResource(
            "schemas/material-learning/item-metadata-v2.schema.json",
            "resources/material-learning/item-metadata-v2.schema.json",
            "2.0",
            "sha256:372ecb9e212e410364f30ec321115d6dce18bebd1ff34fdf7fe4bb2095c4efcf",
        ),
        "material-native-exam-v1": CatalogSchemaResource(
            "schemas/material-learning/material-native-exam-v1.schema.json",
            "resources/material-learning/material-native-exam-v1.schema.json",
            "1.0",
            "sha256:b23f0649c464da71166053a90720cd4316fa34932ba5a05d3afbed06e228d70b",
        ),
        "content-workbook-document-v1": CatalogSchemaResource(
            "schemas/content-planning/content-workbook-document-v1.schema.json",
            "resources/content-planning/content-workbook-document-v1.schema.json",
            "1.0",
            "sha256:710f4a14885282c0bd6ce683e65819e2b119a8a24c6c953354d313664d9e9c2a",
        ),
        "content-workbook-proposal-v1": CatalogSchemaResource(
            "schemas/content-planning/content-workbook-proposal-v1.schema.json",
            "resources/content-planning/content-workbook-proposal-v1.schema.json",
            "1.0",
            "sha256:203efbaec3c70d527014310addae963efec5c1fe75dc338e5040312be280d95c",
        ),
        "content-workbook-preview-v1": CatalogSchemaResource(
            "schemas/content-planning/content-workbook-preview-v1.schema.json",
            "resources/content-planning/content-workbook-preview-v1.schema.json",
            "1.0",
            "sha256:adad458a2284a2da4ca2d8c348e988b98cccb8db25b48979525c0a43f29bd89e",
        ),
        "content-workbook-import-result-v1": CatalogSchemaResource(
            "schemas/content-planning/content-workbook-import-result-v1.schema.json",
            "resources/content-planning/content-workbook-import-result-v1.schema.json",
            "1.0",
            "sha256:ab43c3c1423fd4e2fb18555dafb13ba9d008cf799e9f22c8529a31f54c55dec3",
        ),
        "content-workbook-error-v1": CatalogSchemaResource(
            "schemas/content-planning/content-workbook-error-v1.schema.json",
            "resources/content-planning/content-workbook-error-v1.schema.json",
            "1.0",
            "sha256:bb6d74e107c3443aa221c89b08afbbbf43e8aa9cee8bafab7581811149df05f0",
        ),
        "content-workbook-request-v1": CatalogSchemaResource(
            "schemas/content-planning/content-workbook-request-v1.schema.json",
            "resources/content-planning/content-workbook-request-v1.schema.json",
            "1.0",
            "sha256:731c5b1e16477fc59fb1b0cc98d0b122f1d7b5c9c314a0e778a568a66e4f9305",
        ),
        "content-workbook-reply-v1": CatalogSchemaResource(
            "schemas/content-planning/content-workbook-reply-v1.schema.json",
            "resources/content-planning/content-workbook-reply-v1.schema.json",
            "1.0",
            "sha256:99e92e002bb19886ab7307a87c1ce375332b6ba3ae0903948e1d0d718ecf5068",
        ),
        "content-prior-usage-v1": CatalogSchemaResource(
            "schemas/content-planning/content-prior-usage-v1.schema.json",
            "resources/content-planning/content-prior-usage-v1.schema.json",
            "1.0",
            "sha256:12596fac0e9f49c107314ae68a574e859581bf8ed4d3bbe13782aa2a55470888",
        ),
        "content-usage-filter-v1": CatalogSchemaResource(
            "schemas/content-planning/content-usage-filter-v1.schema.json",
            "resources/content-planning/content-usage-filter-v1.schema.json",
            "1.0",
            "sha256:c19869af389f65a2d5ae0f1a084e44eb078bb65d0662517cba6770c74dd0675e",
        ),
        "catalog-curated-document-delivery-response-v2": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-delivery-response-v2.schema.json",
            "resources/catalog-application/catalog-curated-document-delivery-response-v2.schema.json",
            "2.0",
            "sha256:fab2a813a8473fb34c9a32624a55087b642b82fc1f9f321308b4a92209915ea4",
        ),
        "catalog-curated-document-delivery-request-v2": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-delivery-request-v2.schema.json",
            "resources/catalog-application/catalog-curated-document-delivery-request-v2.schema.json",
            "2.0",
            "sha256:b776c794ed0b0ecf55cdcc6e98dc08f21ff48f986e4ddf3f3232aec3964b2f73",
        ),
        "content-delivery-command-v1": CatalogSchemaResource(
            "schemas/content-planning/content-delivery-command-v1.schema.json",
            "resources/content-planning/content-delivery-command-v1.schema.json",
            "1.0",
            "sha256:522a123f05f27aa6e41e23ee279be0fd2c3b0984c453e09901e022de0c621173",
        ),
        "content-delivery-prepared-v1": CatalogSchemaResource(
            "schemas/content-planning/content-delivery-prepared-v1.schema.json",
            "resources/content-planning/content-delivery-prepared-v1.schema.json",
            "1.0",
            "sha256:fd4a00bba05b5941b80067b2aeafe6c28abfa9b9793704226af74f47a9b42e0f",
        ),
        "material-learning-retry-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-retry-v1.schema.json",
            "resources/material-learning/material-learning-retry-v1.schema.json",
            "1.0",
            "sha256:4c58e96d5e10ff285d562d254b4c7097e4aca3af0b0e9a52f5ca18d7dcced477",
        ),
        "material-learning-preparation-recovery-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-preparation-recovery-v1.schema.json",
            "resources/material-learning/material-learning-preparation-recovery-v1.schema.json",
            "1.0",
            "sha256:90ead9f1d9ecbe569062b95f910144519ceed544849291670c886d952f5d12a0",
        ),
        "material-learning-preparation-recovery-result-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-preparation-recovery-result-v1.schema.json",
            "resources/material-learning/material-learning-preparation-recovery-result-v1.schema.json",
            "1.0",
            "sha256:971a2d3723ff18a37ee5a8657bc5d8a739db06d88d8a3c875a240788e9b93eaf",
        ),
        "material-native-discovery-finalization-recovery-v1": CatalogSchemaResource(
            "schemas/material-learning/material-native-discovery-finalization-recovery-v1.schema.json",
            "resources/material-learning/material-native-discovery-finalization-recovery-v1.schema.json",
            "1.0",
            "sha256:f977d7cc420fdaa1df2ce0223b7d3360832200450e50ddbe8b26002a3b391df1",
        ),
        "material-native-discovery-finalization-recovery-result-v1": CatalogSchemaResource(
            "schemas/material-learning/material-native-discovery-finalization-recovery-result-v1.schema.json",
            "resources/material-learning/material-native-discovery-finalization-recovery-result-v1.schema.json",
            "1.0",
            "sha256:f9b923c6d8fdd613d4256eaa960aec93b6671b78879f69bbc40aaf908a5cd65a",
        ),
        "material-learning-retry-result-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-retry-result-v1.schema.json",
            "resources/material-learning/material-learning-retry-result-v1.schema.json",
            "1.0",
            "sha256:7b095e325aa98b43017712fed363365f2b7d6bcdd933f8eb44395fc7b4fe4466",
        ),
        "material-learning-task-query-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-task-query-v1.schema.json",
            "resources/material-learning/material-learning-task-query-v1.schema.json",
            "1.0",
            "sha256:18dd61408d69b34d7c58e7e9135e56370fad530b247f5f8b9d7bd7346d7a3f61",
        ),
        "material-learning-task-detail-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-task-detail-v1.schema.json",
            "resources/material-learning/material-learning-task-detail-v1.schema.json",
            "1.0",
            "sha256:c8068664b9d9edce2fc87e18ce097137149afd9aa392195483783350563d07c3",
        ),
        "material-learning-control-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-control-v1.schema.json",
            "resources/material-learning/material-learning-control-v1.schema.json",
            "1.0",
            "sha256:38c7cc698c75675bec4fd8eb3211016b9564976cce7850b5a4be1368e9412fca",
        ),
        "material-learning-control-result-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-control-result-v1.schema.json",
            "resources/material-learning/material-learning-control-result-v1.schema.json",
            "1.0",
            "sha256:923ebe869da804985cd163390963eb7d182e738d38b777575f3cf43d5f94e049",
        ),
        "material-learning-office-command-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-office-command-v1.schema.json",
            "resources/material-learning/material-learning-office-command-v1.schema.json",
            "1.0",
            "sha256:5d7e9ad71983265ee1066ce9ab4c767939b84b7f001e3869f4f611da82ed9275",
        ),
        "material-learning-office-reply-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-office-reply-v1.schema.json",
            "resources/material-learning/material-learning-office-reply-v1.schema.json",
            "1.0",
            "sha256:2b541c51ccd6f8d54383d4621c1514f30fe42edd9972fc5b089ccde8efef7da1",
        ),
        "educational-document-knowledge-source-v5": CatalogSchemaResource(
            "schemas/knowledge/educational-document-knowledge-source-v5.schema.json",
            "resources/knowledge/educational-document-knowledge-source-v5.schema.json",
            "5.0",
            "sha256:2bf9be2f4ac6788ffe19c0bbb059e0b493ab3cca17458284b6db007f6467b0cb",
        ),
        "knowledge-analysis-request-v12": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v12.schema.json",
            "resources/knowledge/knowledge-analysis-request-v12.schema.json",
            "12.0",
            "sha256:0c64bc97fe2fc5a4e9b88373f0eae7160ada4da931ace5ddf4d4b280f78fbbf8",
        ),
        "knowledge-analysis-proposal-receipt-v11": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v11.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v11.schema.json",
            "11.0",
            "sha256:225a4bca29cb788238251473aeaed26fc8fd74eff0eb09e741a0bc4d17ba5150",
        ),
        "knowledge-analysis-result-v12": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v12.schema.json",
            "resources/knowledge/knowledge-analysis-result-v12.schema.json",
            "12.0",
            "sha256:28ff34500558deb0696e60e29c01a68e7d993fdc79ec049ed59680349151e512",
        ),
        "material-learning-authorization-request-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-authorization-request-v1.schema.json",
            "resources/material-learning/material-learning-authorization-request-v1.schema.json",
            "1.0",
            "sha256:8b626922d873ee2c0df89dfad6579808b1b5665866caf71518092cbb0b2b3e5a",
        ),
        "material-learning-item-metadata-v1": CatalogSchemaResource(
            "schemas/material-learning/item-metadata-v1.schema.json",
            "resources/material-learning/item-metadata-v1.schema.json",
            "1.0",
            "sha256:5037eed61b0f796f43f387c31549ab1417ac0a148cf5e98ecea873a5bcd4f04b",
        ),
        "material-learning-db-entry-v1": CatalogSchemaResource(
            "schemas/material-learning/db-entry-v1.schema.json",
            "resources/material-learning/db-entry-v1.schema.json",
            "1.0",
            "sha256:ce1c06a87a643a542571d0def9a10477924492358a4d06da0cf383f7b98175d8",
        ),
        "material-learning-authorization-reply-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-authorization-reply-v1.schema.json",
            "resources/material-learning/material-learning-authorization-reply-v1.schema.json",
            "1.0",
            "sha256:29892fd14545e0a32b7f478e754d440ac4d52e64375f15bfef255bbc85f3f66b",
        ),
        "material-learning-preparation-types-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-preparation-types-v1.schema.json",
            "resources/material-learning/material-learning-preparation-types-v1.schema.json",
            "1.0",
            "sha256:4181b4a58f91afc374f95188657518ae652035407f1a5e7716e3da8c8aa81cc3",
        ),
        "material-learning-preparation-input-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-preparation-input-v1.schema.json",
            "resources/material-learning/material-learning-preparation-input-v1.schema.json",
            "1.0",
            "sha256:17e0aec904154d20ae1891335370c7768fb8a0a37e83ec99dfeef8b9bb266cb6",
        ),
        "material-learning-pdf-projection-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-pdf-projection-v1.schema.json",
            "resources/material-learning/material-learning-pdf-projection-v1.schema.json",
            "1.0",
            "sha256:c2f5a472dbf1df5033a9d805d445e302c63b4e04d83ee9da399f54968cc3cf09",
        ),
        "material-learning-page-chunk-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-page-chunk-v1.schema.json",
            "resources/material-learning/material-learning-page-chunk-v1.schema.json",
            "1.0",
            "sha256:ed84d789188d4a930bb1b6771d9a297b4d63960180903af09bfbdff7bcf9ae00",
        ),
        "material-learning-page-bundle-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-page-bundle-v1.schema.json",
            "resources/material-learning/material-learning-page-bundle-v1.schema.json",
            "1.0",
            "sha256:28fbb8d394d068bc12de6cf146fd56e4c61d1f0d48722eaccc602eb8e102dba0",
        ),
        "material-learning-document-revision-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-document-revision-v1.schema.json",
            "resources/material-learning/material-learning-document-revision-v1.schema.json",
            "1.0",
            "sha256:fb5edd26cdb6a229848fb3ab9b9bf7d5448a89417bdb10325f5939933e7ff880",
        ),
        "material-learning-document-receipt-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-document-receipt-v1.schema.json",
            "resources/material-learning/material-learning-document-receipt-v1.schema.json",
            "1.0",
            "sha256:1cd775f1d02452e195b50dbf93166bb97dc3a45a11ae475a6f86c5ac40bc3b4f",
        ),
        "material-learning-prepared-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-prepared-v1.schema.json",
            "resources/material-learning/material-learning-prepared-v1.schema.json",
            "1.0",
            "sha256:d7d4e1042dce6990cb0254e2dd3c9e83ec9cfcfb2022a9f59166fd7a97d9e327",
        ),
        "material-learning-intake-types-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-intake-types-v1.schema.json",
            "resources/material-learning/material-learning-intake-types-v1.schema.json",
            "1.0",
            "sha256:7304084507d21a86fa943dbbe4a33fefe90d380096bda89cfdbc37287d006ac8",
        ),
        "material-learning-source-upload-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-source-upload-v1.schema.json",
            "resources/material-learning/material-learning-source-upload-v1.schema.json",
            "1.0",
            "sha256:4017242c833b1a8d6c32bb0e55a3c38d701456a8a65ffbd25200e96d67a84e3d",
        ),
        "material-learning-source-manifest-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-source-manifest-v1.schema.json",
            "resources/material-learning/material-learning-source-manifest-v1.schema.json",
            "1.0",
            "sha256:0b09bdd907404f06687d0d35beab8131bab910980b37a3cafb84f243ce1c9e40",
        ),
        "material-learning-source-receipt-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-source-receipt-v1.schema.json",
            "resources/material-learning/material-learning-source-receipt-v1.schema.json",
            "1.0",
            "sha256:c209178e8f3cd1f18bcbf4baf39487972defb777eca242a016c1ca8f5ca78110",
        ),
        "material-learning-create-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-create-v1.schema.json",
            "resources/material-learning/material-learning-create-v1.schema.json",
            "1.0",
            "sha256:eb6ee4bec2d682c958e9829e330a1f7eefeded43f7d608e528c4facecc3981d7",
        ),
        "material-learning-intake-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-intake-v1.schema.json",
            "resources/material-learning/material-learning-intake-v1.schema.json",
            "1.0",
            "sha256:bdcc42215dd2b2b107e0aa7206073496f1f79875086d93594ef217bc55a77b5a",
        ),
        "material-learning-acceptance-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-acceptance-v1.schema.json",
            "resources/material-learning/material-learning-acceptance-v1.schema.json",
            "1.0",
            "sha256:b9ac41b67d66f739898dd20da20d0bdfeac965d2b957bc2e4a1695fb70432022",
        ),
        "material-learning-error-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-error-v1.schema.json",
            "resources/material-learning/material-learning-error-v1.schema.json",
            "1.0",
            "sha256:6dd4724773570e27386e89fbeb6ab41f73058d481bef62fd151bede8d9ca8ab6",
        ),
        "material-learning-run-query-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-run-query-v1.schema.json",
            "resources/material-learning/material-learning-run-query-v1.schema.json",
            "1.0",
            "sha256:c60c211a5a75185b1dd5ede27b146ac1a01416310d6f3ce67e860144a0b24547",
        ),
        "material-learning-run-list-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-run-list-v1.schema.json",
            "resources/material-learning/material-learning-run-list-v1.schema.json",
            "1.0",
            "sha256:613d9cf901a659b894d871f4787c1db72fa642301f2e6d80763a93d91779f37b",
        ),
        "material-learning-run-detail-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-run-detail-v1.schema.json",
            "resources/material-learning/material-learning-run-detail-v1.schema.json",
            "1.0",
            "sha256:6818f880a3abb84de2f526386e0fc45ed00164b2b4462332bf4d5933aa1b710c",
        ),
        "material-learning-types-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-types-v1.schema.json",
            "resources/material-learning/material-learning-types-v1.schema.json",
            "1.0",
            "sha256:9733e1237d5b7f5873224b34114b8c7091e7708cff2fdd35fcfd614ee72c1db3",
        ),
        "material-learning-upload-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-upload-v1.schema.json",
            "resources/material-learning/material-learning-upload-v1.schema.json",
            "1.0",
            "sha256:56444d1d7a3c5f93b2e0ed6b8322c99b68218127443304415eff1f0db789d88c",
        ),
        "material-learning-role-receipt-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-role-receipt-v1.schema.json",
            "resources/material-learning/material-learning-role-receipt-v1.schema.json",
            "1.0",
            "sha256:627dcc7b6e21e82ca6b6e212577e7c391b60f765306d0c53dd603f33a45ca044",
        ),
        "material-learning-rights-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-rights-v1.schema.json",
            "resources/material-learning/material-learning-rights-v1.schema.json",
            "1.0",
            "sha256:3f49a95a0b317ef5bca305cd7ed406c61716d72b13b2f6419fbe0db3d6dba5c8",
        ),
        "material-learning-discovery-work-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-discovery-work-v1.schema.json",
            "resources/material-learning/material-learning-discovery-work-v1.schema.json",
            "1.0",
            "sha256:8cd9017b99c259895e884290fda41594952f747683b45514a454d443acd4f278",
        ),
        "material-learning-discovery-result-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-discovery-result-v1.schema.json",
            "resources/material-learning/material-learning-discovery-result-v1.schema.json",
            "1.0",
            "sha256:c7eaa850c19b0158b49d2248e9285ec44cfdf276d0280da355803ceefd4f0b58",
        ),
        "material-learning-extraction-work-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-extraction-work-v1.schema.json",
            "resources/material-learning/material-learning-extraction-work-v1.schema.json",
            "1.0",
            "sha256:5df41437aab399a06417bdfb2c2987b7d05c8f9ec1450cf1bbdaabc92a471c53",
        ),
        "material-learning-extraction-result-v2": CatalogSchemaResource(
            "schemas/material-learning/material-learning-extraction-result-v2.schema.json",
            "resources/material-learning/material-learning-extraction-result-v2.schema.json",
            "2.0",
            "sha256:50f77461134763e03d6a0fa051ede52bbbe837a4e66ceb029ecacabd3b0bee20",
        ),
        "material-learning-extraction-result-v1": CatalogSchemaResource(
            "schemas/material-learning/material-learning-extraction-result-v1.schema.json",
            "resources/material-learning/material-learning-extraction-result-v1.schema.json",
            "1.0",
            "sha256:70ebbfde34ee6892b75f0906ec1b7b2e2938d9e021374b91cb9677fdd764d7ad",
        ),
        "knowledge-map-view-v1": CatalogSchemaResource(
            "schemas/knowledge/knowledge-map-view-v1.schema.json",
            "resources/knowledge/knowledge-map-view-v1.schema.json",
            "1.0",
            "sha256:e841e27aa2e4eb6cc32568313fa0059a6557624e1d86b3bddf124333915af2f8",
        ),
        "knowledge-map-view-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-map-view-v2.schema.json",
            "resources/knowledge/knowledge-map-view-v2.schema.json",
            "2.0",
            "sha256:f6ad4be191364b7cbb6405c6d255b3c2c0581d74f6d989cbbcb1900b5c5b89e0",
        ),
        "creative-learning-cohort-v2": CatalogSchemaResource(
            "schemas/external-item/creative-learning-cohort-v2.schema.json",
            "resources/external-item/creative-learning-cohort-v2.schema.json",
            "2.0",
            "sha256:29a683abfe1b2ca22d9a9550ce51646ac10d0eb50a3a46ffc2104e00cddd3f0e",
        ),
        "office-visual-bindings-v1": CatalogSchemaResource(
            "schemas/external-item/office-visual-bindings-v1.schema.json",
            "resources/external-item/office-visual-bindings-v1.schema.json",
            "1.0",
            "sha256:51d172dd763837a4e02436bfbeee31ffb0dbe697201c6699859da2b1a16021fd",
        ),
        "external-item-learning-work-input-v2": CatalogSchemaResource(
            "schemas/external-item/external-item-learning-work-input-v2.schema.json",
            "resources/external-item/external-item-learning-work-input-v2.schema.json",
            "2.0",
            "sha256:04cddba506e1f035ec9a57873b7cbdf5583bcf95dc3d51dd2fcf72e5b2460c86",
        ),
        "creative-visual-presentation-v1-1": CatalogSchemaResource(
            "schemas/external-item/creative-visual-presentation-v1-1.schema.json",
            "resources/external-item/creative-visual-presentation-v1-1.schema.json",
            "1.1",
            "sha256:ae233d02554db5616045ec98a01f85c19a162b522226f3e09e1af28c36d2a6ac",
        ),
        "creative-visual-presentation-v1": CatalogSchemaResource(
            "schemas/external-item/creative-visual-presentation-v1.schema.json",
            "resources/external-item/creative-visual-presentation-v1.schema.json",
            "1.0",
            "sha256:732b287e9d212bc1da1301f990d9d5f7fb8089fce4fad10290030517b4a6afc0",
        ),
        "catalog-item-visual-presentation-request-v1": CatalogSchemaResource(
            "schemas/item-registry/catalog-item-visual-presentation-request-v1.schema.json",
            "resources/item-registry/catalog-item-visual-presentation-request-v1.schema.json",
            "1.0",
            "sha256:5855cb596e7d3e63f8b201d4646ee0bbbcde23d89ac2821b7a43b4e1d2ab302e",
        ),
        "catalog-item-visual-presentation-response-v2": CatalogSchemaResource(
            "schemas/item-registry/catalog-item-visual-presentation-response-v2.schema.json",
            "resources/item-registry/catalog-item-visual-presentation-response-v2.schema.json",
            "2.0",
            "sha256:d8b4a0906793fd72b6d708ecf7ef03bc5234612821a397c4488724349ab327e0",
        ),
        "catalog-item-visual-presentation-response-v1": CatalogSchemaResource(
            "schemas/item-registry/catalog-item-visual-presentation-response-v1.schema.json",
            "resources/item-registry/catalog-item-visual-presentation-response-v1.schema.json",
            "1.0",
            "sha256:7f3e369f90cc8e361a879e55d0d7322cff4eda78579350820567b19804f874a9",
        ),
        "system-rag-workflow-similarity-read-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-workflow-similarity-read-v2.schema.json",
            "resources/knowledge/system-rag-workflow-similarity-read-v2.schema.json",
            "2.0",
            "sha256:785758337e710c430536720ea4326ad93046d35785d63ec04fd1712e2504dfee",
        ),
        "public-solution-similarity-v4": CatalogSchemaResource(
            "schemas/knowledge/public-solution-similarity-v4.schema.json",
            "resources/knowledge/public-solution-similarity-v4.schema.json",
            "4.0",
            "sha256:93fac5a050d43c7343318cae4cd691e961f60dfd364f9bb823e306cc84e84a73",
        ),
        "creative-preview-preparation-result-v1": CatalogSchemaResource(
            "schemas/external-item/creative-preview-preparation-result-v1.schema.json",
            "resources/external-item/creative-preview-preparation-result-v1.schema.json",
            "1.0",
            "sha256:9de4f07ab5520f85525c6daa2f2d59e874ce669d3d2fe56314549fc7c75a2ac0",
        ),
        "item-db-similarity-selection-v1": CatalogSchemaResource(
            "schemas/knowledge/item-db-similarity-selection-v1.schema.json",
            "resources/knowledge/item-db-similarity-selection-v1.schema.json",
            "1.0",
            "sha256:e07c5eaa6df31dbd0025b8441aad13bdc67eb4922a354b87b37a9d261353d3c4",
        ),
        "registered-item-variation-source-v1": CatalogSchemaResource(
            "schemas/knowledge/registered-item-variation-source-v1.schema.json",
            "resources/knowledge/registered-item-variation-source-v1.schema.json",
            "1.0",
            "sha256:2ba64d46f99dd91aeceabd94e9e7371457a7c73076761e65ea19f1e01a13ef56",
        ),
        "registered-item-variation-selection-v1": CatalogSchemaResource(
            "schemas/knowledge/registered-item-variation-selection-v1.schema.json",
            "resources/knowledge/registered-item-variation-selection-v1.schema.json",
            "1.0",
            "sha256:23cd6a2be54b16c819dd374ce903eb94c9e640c0b4042f28553eba99f6b1be52",
        ),
        "item-db-similarity-selection-v2": CatalogSchemaResource(
            "schemas/knowledge/item-db-similarity-selection-v2.schema.json",
            "resources/knowledge/item-db-similarity-selection-v2.schema.json",
            "2.0",
            "sha256:971519ca14146227ef632a2214b09589419a81e77494e1bac9a3cbd220b8a898",
        ),
        "public-solution-work-batch-input-v2": CatalogSchemaResource(
            "schemas/knowledge/public-solution-work-batch-input-v2.schema.json",
            "resources/knowledge/public-solution-work-batch-input-v2.schema.json",
            "2.0",
            "sha256:1f5fca20f403d338045f66802a582db80134ec10525fea59c9aba1ee9ba8f381",
        ),
        "public-solution-work-batch-result-v2": CatalogSchemaResource(
            "schemas/knowledge/public-solution-work-batch-result-v2.schema.json",
            "resources/knowledge/public-solution-work-batch-result-v2.schema.json",
            "2.0",
            "sha256:c386497bcdaab67c3fb4476033bf5b8e6f3dc94cf3f77b4e35d81d8cf2c899e1",
        ),
        "private-chat-work-batch-input-v3": CatalogSchemaResource(
            "schemas/knowledge/private-chat-work-batch-input-v3.schema.json",
            "resources/knowledge/private-chat-work-batch-input-v3.schema.json",
            "3.0",
            "sha256:38a31dd7027ae2989dafc81450026bce74461749f124e4320ac9bad51392ab2b",
        ),
        "private-chat-work-batch-result-v3": CatalogSchemaResource(
            "schemas/knowledge/private-chat-work-batch-result-v3.schema.json",
            "resources/knowledge/private-chat-work-batch-result-v3.schema.json",
            "3.0",
            "sha256:ef0ff8bd3584df05b95b2272529814c71a2abff051c7aa811ab148f6f318df1e",
        ),
        "create-material-knowledge-analysis-v1": CatalogSchemaResource(
            "schemas/knowledge/create-material-knowledge-analysis-v1.schema.json",
            "resources/knowledge/create-material-knowledge-analysis-v1.schema.json",
            "1.0",
            "sha256:20c9d1683d1ef9b78abe2f8bace83ee99b3596988fca78ab29a298fc4cda7e58",
        ),
        "material-learning-item-lineage-v1": CatalogSchemaResource(
            "schemas/material-learning/item-lineage-v1.schema.json",
            "resources/material-learning/item-lineage-v1.schema.json",
            "1.0",
            "sha256:854591eeba9d663576ad69386d1938a05f651f3d183e370116a4d7953d4ecbe8",
        ),
        "material-learning-visual-set-v2": CatalogSchemaResource(
            "schemas/material-learning/visual-set-v2.schema.json",
            "resources/material-learning/visual-set-v2.schema.json",
            "2.0",
            "sha256:b7bfce7a224b5e1e30673e6a99ec8faabd6975336cdd7413d83c69c6a4d6b2c7",
        ),
        "material-learning-visual-set-v1": CatalogSchemaResource(
            "schemas/material-learning/visual-set-v1.schema.json",
            "resources/material-learning/visual-set-v1.schema.json",
            "1.0",
            "sha256:92446cbcc68dc528ea34346dcb56dcd70092cd4c6744f545c8e4c6f2cb5ee6c1",
        ),
        "evidence-bundle-manifest-v6": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-manifest-v6.schema.json",
            "resources/knowledge/evidence-bundle-manifest-v6.schema.json",
            "6.0",
            "sha256:7d04cfb239dae1745146328e5fff4fee5217c261f5aa3854093acbf41347bb5f",
        ),
        "evidence-bundle-publication-result-v6": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-publication-result-v6.schema.json",
            "resources/knowledge/evidence-bundle-publication-result-v6.schema.json",
            "6.0",
            "sha256:3b1d36ec534fdbc7ead8b3b88cc31ff062cc2fd5e0ccab55d3ec77868638d91e",
        ),
        "knowledge-graph-snapshot-manifest-v10": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v10.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v10.schema.json",
            "10.0",
            "sha256:305f60cd49cc85ce558b4478fdd178bade8132130058868197bf9d744a16b6a6",
        ),
        "public-solution-similarity-v3": CatalogSchemaResource(
            "schemas/knowledge/public-solution-similarity-v3.schema.json",
            "resources/knowledge/public-solution-similarity-v3.schema.json",
            "3.0",
            "sha256:3a19bca7baeaebba895ddac13cd35bd5b9c8d374065dc03cc6a232cfba05d673",
        ),
        "public-solution-query-v2": CatalogSchemaResource(
            "schemas/knowledge/public-solution-query-v2.schema.json",
            "resources/knowledge/public-solution-query-v2.schema.json",
            "2.0",
            "sha256:9632da6fa2d7458761c3262430c2843a41f2d70042c26bef57ba8f7a13964769",
        ),
        "education-retrieval-access-policy-v1.4": CatalogSchemaResource(
            "schemas/knowledge/education-retrieval-access-policy-v1.4.schema.json",
            "resources/knowledge/education-retrieval-access-policy-v1.4.schema.json",
            "1.4",
            "sha256:3d44f5b533173533fc16ea71cc2b1132988a78a1625906f24f4df6a6fc6ee1c7",
        ),
        "public-solution-embedding-registry-v4": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-registry-v4.schema.json",
            "resources/knowledge/public-solution-embedding-registry-v4.schema.json",
            "4.0",
            "sha256:13a78226ebc630d010e98c12b0c32200a4fbd13baf1be7696cc004cf2e4a2ba0",
        ),
        "public-solution-embedding-registry-v3": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-registry-v3.schema.json",
            "resources/knowledge/public-solution-embedding-registry-v3.schema.json",
            "3.0",
            "sha256:a7097861a77dfa1b012c9f22088a97dfed47e0a3df4cdcd7137aecd828f4ee68",
        ),
        "system-rag-similarity-read-v5": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-read-v5.schema.json",
            "resources/knowledge/system-rag-similarity-read-v5.schema.json",
            "5.0",
            "sha256:0b0aa1c61dbd1ee632916d26386f0bbf574c6a55e370ddf33a909ba2afa21f23",
        ),
        "public-solution-embedding-entry-v3": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-entry-v3.schema.json",
            "resources/knowledge/public-solution-embedding-entry-v3.schema.json",
            "3.0",
            "sha256:4b713bb884319aef4d4a48d1ddfa9c258f16ad9e7e62d6c5a0cf436a41e7038c",
        ),
        "public-solution-embedding-index-v5": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-index-v5.schema.json",
            "resources/knowledge/public-solution-embedding-index-v5.schema.json",
            "5.0",
            "sha256:c44aa93c88a1dbc3454e85d53bae624884182b625bdb4c0b2aea8a4b93d79eab",
        ),
        "public-solution-embedding-registry-v5": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-registry-v5.schema.json",
            "resources/knowledge/public-solution-embedding-registry-v5.schema.json",
            "5.0",
            "sha256:f7a3fd5fe995f3a7d53aea9fcaf72e68690edb7cd383d8048259136455215c10",
        ),
        "public-solution-similarity-v5": CatalogSchemaResource(
            "schemas/knowledge/public-solution-similarity-v5.schema.json",
            "resources/knowledge/public-solution-similarity-v5.schema.json",
            "5.0",
            "sha256:6253b87380a97ebcb113bfa659db107133e001ef7eb4bc58401ac917c97c1711",
        ),
        "completed-public-similarity-ranking-v1": CatalogSchemaResource(
            "schemas/knowledge/completed-public-similarity-ranking-v1.schema.json",
            "resources/knowledge/completed-public-similarity-ranking-v1.schema.json",
            "1.0",
            "sha256:ecdc52a0a76f93c00733be4568c0ca7004596e44796225cebee623e9d62e3684",
        ),
        "system-rag-similarity-materials-v4": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-materials-v4.schema.json",
            "resources/knowledge/system-rag-similarity-materials-v4.schema.json",
            "4.0",
            "sha256:7bcb6fff45e5994e155976522c6664471c2a2db3a2057178ec29685f47b9ac7f",
        ),
        "public-solution-embedding-index-v4": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-index-v4.schema.json",
            "resources/knowledge/public-solution-embedding-index-v4.schema.json",
            "4.0",
            "sha256:935d449fa01349fffde339a3d776b287e3f09d1d048ccaf113fe4c11c14816c8",
        ),
        "public-solution-embedding-index-v3": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-index-v3.schema.json",
            "resources/knowledge/public-solution-embedding-index-v3.schema.json",
            "3.0",
            "sha256:14e9e60a74abcee7cfff24fac62a3a9e841dd8d28eedc04196c11ea997db8c06",
        ),
        "public-solution-embedding-entry-v2": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-entry-v2.schema.json",
            "resources/knowledge/public-solution-embedding-entry-v2.schema.json",
            "2.0",
            "sha256:9ecd9c5a7a34bf3bbab637e37aef627c762fdd55016d6a1b7e379c44b5dd00dc",
        ),
        "public-solution-embedding-entry-v1": CatalogSchemaResource(
            "schemas/knowledge/public-solution-embedding-entry-v1.schema.json",
            "resources/knowledge/public-solution-embedding-entry-v1.schema.json",
            "1.0",
            "sha256:1daa230e38e0ce21ab164c4263a2cd2975145e1e6ab736a9af43330e4ada3535",
        ),
        "creative-execution-recovery-v1": CatalogSchemaResource(
            "schemas/external-item/creative-execution-recovery-v1.schema.json",
            "resources/external-item/creative-execution-recovery-v1.schema.json",
            "1.0",
            "sha256:a72ad7bcf33d37da49f53f131654e9214b7c412e23db3519a2dc0cc930a8d3a7",
        ),
        "creative-launch-recovery-v1": CatalogSchemaResource(
            "schemas/external-item/creative-launch-recovery-v1.schema.json",
            "resources/external-item/creative-launch-recovery-v1.schema.json",
            "1.0",
            "sha256:aac85b8e85c6e19e910ad3fa770cb654b375cc0b2aeffce8878055da0c1c3206",
        ),
        "creative-result-recovery-v1": CatalogSchemaResource(
            "schemas/external-item/creative-result-recovery-v1.schema.json",
            "resources/external-item/creative-result-recovery-v1.schema.json",
            "1.0",
            "sha256:9ff006edd99bf1263bfd6ce27711f27cfc38d6a63e1b38cc60b6d3556fb542e5",
        ),
        "creative-preexecution-recovery-v1": CatalogSchemaResource(
            "schemas/external-item/creative-preexecution-recovery-v1.schema.json",
            "resources/external-item/creative-preexecution-recovery-v1.schema.json",
            "1.0",
            "sha256:9c2bdeab41c1bac93b6d2de66d4fb08ecaab559d35386f270062c8215c22f031",
        ),
        "public-solution-text-v1": CatalogSchemaResource(
            "schemas/knowledge/public-solution-text-v1.schema.json",
            "resources/knowledge/public-solution-text-v1.schema.json",
            "1.0",
            "sha256:df36fb8e5e4af556726200068e037d6e60bacd6e0ea1df4671007745543395c7",
        ),
        "external-item-learning-result-v2": CatalogSchemaResource(
            "schemas/external-item/external-item-learning-result-v2.schema.json",
            "resources/external-item/external-item-learning-result-v2.schema.json",
            "2.0",
            "sha256:e764978731c408c5dcd03ab9c78c2dc918aa9e5edd4b0b2f78419d41a9989e26",
        ),
        "creative-source-item-draft-v2": CatalogSchemaResource(
            "schemas/external-item/creative-source-item-draft-v2.schema.json",
            "resources/external-item/creative-source-item-draft-v2.schema.json",
            "2.0",
            "sha256:04133dff2bbae48c281c6df8d0f291bff3b7220b653ca95bd0ae927ae72fd0ba",
        ),
        "creative-source-item-draft-v1": CatalogSchemaResource(
            "schemas/external-item/creative-source-item-draft-v1.schema.json",
            "resources/external-item/creative-source-item-draft-v1.schema.json",
            "1.0",
            "sha256:5dfcfd09fd7674b78d554591d11ebca79b6745901dd38296fb6ae131c752aba7",
        ),
        "creative-source-visual-set-v1": CatalogSchemaResource(
            "schemas/external-item/creative-source-visual-set-v1.schema.json",
            "resources/external-item/creative-source-visual-set-v1.schema.json",
            "1.0",
            "sha256:76051114c799884a4cf78612dd7561f242971d36465ecfe1b0f5834ff0aa9f32",
        ),
        "creative-source-lineage-v1": CatalogSchemaResource(
            "schemas/external-item/creative-source-lineage-v1.schema.json",
            "resources/external-item/creative-source-lineage-v1.schema.json",
            "1.0",
            "sha256:7fa73f570a1791cbf0f19c6a020b50cba82e3a085031ab3a2cbbadbe943dac35",
        ),
        "creative-learning-continuation-v1": CatalogSchemaResource(
            "schemas/external-item/creative-learning-continuation-v1.schema.json",
            "resources/external-item/creative-learning-continuation-v1.schema.json",
            "1.0",
            "sha256:b6849b0872634dfb07c0463b3e9bf40af542deefde8a2ba0b81e258be85aba2e",
        ),
        "creative-learning-parallel-continuation-v1": CatalogSchemaResource(
            "schemas/external-item/creative-learning-parallel-continuation-v1.schema.json",
            "resources/external-item/creative-learning-parallel-continuation-v1.schema.json",
            "1.1",
            "sha256:e11d8e4a0e012e3e3900eb3b142aaf2323160f0d3e2c39bbe6d372d64b20bf39",
        ),
        "creative-learning-office-continuation-v1": CatalogSchemaResource(
            "schemas/external-item/creative-learning-office-continuation-v1.schema.json",
            "resources/external-item/creative-learning-office-continuation-v1.schema.json",
            "1.2",
            "sha256:ba34560e90fb5abc11fb8e304a6543fdcf1dac7c0cd1b355c03f87bc7c4d2347",
        ),
        "creative-learning-cohort-v1": CatalogSchemaResource(
            "schemas/external-item/creative-learning-cohort-v1.schema.json",
            "resources/external-item/creative-learning-cohort-v1.schema.json",
            "1.0",
            "sha256:fdecc9a422dbf580070751264a4bf1baf1aa9e7bc49884fbf5d90713163158d3",
        ),
        "catalog-content-planning-request-v1": CatalogSchemaResource(
            "schemas/content-planning/catalog-content-planning-request-v1.schema.json",
            "resources/content-planning/catalog-content-planning-request-v1.schema.json",
            "1.0",
            "sha256:99f7c85c212a0f04d9b6840089d0e81496cb6ee6532d9deca22448d2b5e7779e",
        ),
        "catalog-content-planning-response-v1": CatalogSchemaResource(
            "schemas/content-planning/catalog-content-planning-response-v1.schema.json",
            "resources/content-planning/catalog-content-planning-response-v1.schema.json",
            "1.0",
            "sha256:f03e9115e3bff987d1f28293a494f87e2377bae5a6b1226c87f8708971709d33",
        ),
        "content-planning-query-v1": CatalogSchemaResource(
            "schemas/content-planning/content-planning-query-v1.schema.json",
            "resources/content-planning/content-planning-query-v1.schema.json",
            "1.0",
            "sha256:414cf6d6610ce2dc4257d70ac1467c36a62bc8561dcd6a78fb46dbab6d5e9341",
        ),
        "content-planning-query-result-v1": CatalogSchemaResource(
            "schemas/content-planning/content-planning-query-result-v1.schema.json",
            "resources/content-planning/content-planning-query-result-v1.schema.json",
            "1.0",
            "sha256:acca4aaf9581041d8e2f43d11e7e2bf7644211c6e2c389b7ac2d52a7ca98e4f8",
        ),
        "content-planning-command-v1": CatalogSchemaResource(
            "schemas/content-planning/content-planning-command-v1.schema.json",
            "resources/content-planning/content-planning-command-v1.schema.json",
            "1.0",
            "sha256:0214ecd1e41e17f7cde89985daec7462c07807f81e32f30a2693d336ef99dda1",
        ),
        "content-planning-write-result-v1": CatalogSchemaResource(
            "schemas/content-planning/content-planning-write-result-v1.schema.json",
            "resources/content-planning/content-planning-write-result-v1.schema.json",
            "1.0",
            "sha256:e73fef63d7236dcc4ca2e3d3d133160788384a4d615d90aad98c816c609d148d",
        ),
        "content-usage-v1": CatalogSchemaResource(
            "schemas/content-planning/content-usage-v1.schema.json",
            "resources/content-planning/content-usage-v1.schema.json",
            "1.0",
            "sha256:1a1ac73af513139539c11d46bb64d3730ed6564941bc6410aef7e6187d6fdfaa",
        ),
        "content-print-list-v1": CatalogSchemaResource(
            "schemas/content-planning/content-print-list-v1.schema.json",
            "resources/content-planning/content-print-list-v1.schema.json",
            "1.0",
            "sha256:ff611fa2faae17645aa096a14cfe66c9d50f8d2250a84808f7fcb2156cef702e",
        ),
        "content-print-command-v2": CatalogSchemaResource(
            "schemas/content-planning/content-print-command-v2.schema.json",
            "resources/content-planning/content-print-command-v2.schema.json",
            "2.0",
            "sha256:d21c6227066f00727339bf2a4fd209b6bf2aa553cd2aa884169eb5077c26f3e4",
        ),
        "catalog-content-planning-request-v2": CatalogSchemaResource(
            "schemas/content-planning/catalog-content-planning-request-v2.schema.json",
            "resources/content-planning/catalog-content-planning-request-v2.schema.json",
            "2.0",
            "sha256:dc88d8c58607e1dfb7a92c094708ce7810a44ce8fcd3c3fd4ac66b57d6585051",
        ),
        "catalog-content-planning-response-v2": CatalogSchemaResource(
            "schemas/content-planning/catalog-content-planning-response-v2.schema.json",
            "resources/content-planning/catalog-content-planning-response-v2.schema.json",
            "2.0",
            "sha256:d4fd887abfc67eed274bd578fd995b8e4c8adc17eee1ced4b40f4e5d2a227021",
        ),
        "content-lifecycle-action-v1": CatalogSchemaResource(
            "schemas/content-planning/content-lifecycle-action-v1.schema.json",
            "resources/content-planning/content-lifecycle-action-v1.schema.json",
            "1.0",
            "sha256:3c4110b20173455412be5b799e256da620702b62dfd524266e5c07d932f115a1",
        ),
        "content-lifecycle-result-v1": CatalogSchemaResource(
            "schemas/content-planning/content-lifecycle-result-v1.schema.json",
            "resources/content-planning/content-lifecycle-result-v1.schema.json",
            "1.0",
            "sha256:891d4af63b77d64b8ee4003e894151cff81378242f6bb0f02e3fc6ed0734fdd9",
        ),
        "content-lifecycle-values-v1": CatalogSchemaResource(
            "schemas/content-planning/content-lifecycle-values-v1.schema.json",
            "resources/content-planning/content-lifecycle-values-v1.schema.json",
            "1.0",
            "sha256:a2a1c61f9ec9753299cfdf110fcc26f25dfef02e00b48d74bc3a4f2308b6420c",
        ),
        "content-print-command-v1": CatalogSchemaResource(
            "schemas/content-planning/content-print-command-v1.schema.json",
            "resources/content-planning/content-print-command-v1.schema.json",
            "1.0",
            "sha256:fd037c6aeab9880e6b77286c9c883d224079e7a4220c0a4f2f878aadeeb3a827",
        ),
        "content-print-result-v1": CatalogSchemaResource(
            "schemas/content-planning/content-print-result-v1.schema.json",
            "resources/content-planning/content-print-result-v1.schema.json",
            "1.0",
            "sha256:291322ea60c86bb15b32bf31bd21dbed1071202db3eb74194a7d544f7d570ff0",
        ),
        "content-print-record-v1": CatalogSchemaResource(
            "schemas/content-planning/content-print-record-v1.schema.json",
            "resources/content-planning/content-print-record-v1.schema.json",
            "1.0",
            "sha256:6b83f609c171566841dc58fd55b305f055753f1c6fc246508b7b782bc1660ea2",
        ),
        "content-planning-edit-v1": CatalogSchemaResource(
            "schemas/content-planning/content-planning-edit-v1.schema.json",
            "resources/content-planning/content-planning-edit-v1.schema.json",
            "1.0",
            "sha256:af05d85205d9b6fae7a72d9e112fabb34bfba69f18223f168939817100768924",
        ),
        "curated-slot-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/curated-slot-v2.schema.json",
            "resources/assessment-assembly/curated-slot-v2.schema.json",
            "2.0",
            "sha256:fa5c6cce261c08e5d492d846cd59e56ae54ddeafc35ba42c64fb44955cc3c461",
        ),
        "curated-document-assembly-draft-v3": CatalogSchemaResource(
            "schemas/api/v1/curated-document-assembly-draft-v3.schema.json",
            "resources/api/curated-document-assembly-draft-v3.schema.json",
            "3.0",
            "sha256:fc00d3031fc309f48f0a9fc45719d7216852c670a3d9d364ef220dcb0147f0b2",
        ),
        "curated-document-assembly-manifest-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/curated-document-assembly-manifest-v2.schema.json",
            "resources/assessment-assembly/curated-document-assembly-manifest-v2.schema.json",
            "2.0",
            "sha256:d119b10e8ead9df3fb71147981faaf6804b5e67dc6080fa4cc2ff408f71d6225",
        ),
        "content-edition-composition-v1": CatalogSchemaResource(
            "schemas/content-planning/content-edition-composition-v1.schema.json",
            "resources/content-planning/content-edition-composition-v1.schema.json",
            "1.0",
            "sha256:3d58448526ff5495a81c7d08623614c5b102a19b56cb01d1e59c47eef92c4b06",
        ),
        "content-print-scope-v1": CatalogSchemaResource(
            "schemas/content-planning/content-print-scope-v1.schema.json",
            "resources/content-planning/content-print-scope-v1.schema.json",
            "1.0",
            "sha256:bc92536974acba0d9fb46103eec559c5def4894b3319d6621ec5304f73d08426",
        ),
        "curated-document-assembly-draft-v1": CatalogSchemaResource(
            "schemas/api/v1/curated-document-assembly-draft-v1.schema.json",
            "resources/api/curated-document-assembly-draft-v1.schema.json",
            "1.0",
            "sha256:25c13bee6b22bdc4cd63285f62090c0fa193e7ca897de0b9284cb0aeffeb1f41",
        ),
        "curated-document-assembly-draft-v2": CatalogSchemaResource(
            "schemas/api/v1/curated-document-assembly-draft-v2.schema.json",
            "resources/api/curated-document-assembly-draft-v2.schema.json",
            "2.0",
            "sha256:a3721b42c9f593416adca4bd0a4714a6bf768257155e1404b76b3bd87dd48a09",
        ),
        "external-item-db-filter-options-v1": CatalogSchemaResource(
            "schemas/api/v1/external-item-db-filter-options-v1.schema.json",
            "resources/api/external-item-db-filter-options-v1.schema.json",
            "1.0",
            "sha256:cf1df0d48180072a932c7f535ff96e4798dac162d30594d45b97861028246051",
        ),
        "catalog-curated-document-assembly-library-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-assembly-library-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-assembly-library-v1.schema.json",
            "1.0",
            "sha256:4585f02668a3291a2227b20bc40b69bc79503a9f88228d1ae5837223f00e99cc",
        ),
        "catalog-curated-document-assembly-create-request-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-assembly-create-request-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-assembly-create-request-v1.schema.json",
            "1.0",
            "sha256:7425ae3c48fce3c9de7dedcc285d4895ee4458df1a644718514a6ffad9007a02",
        ),
        "catalog-curated-document-assembly-create-response-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-assembly-create-response-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-assembly-create-response-v1.schema.json",
            "1.0",
            "sha256:73c25291cf6e5d5a32c1a8326cb586757f18ef4d73594c99391e5b8c9c9d045e",
        ),
        "external-item-learning-authorization-v1": CatalogSchemaResource(
            "schemas/catalog-application/external-item-learning-authorization-v1.schema.json",
            "resources/catalog-application/external-item-learning-authorization-v1.schema.json",
            "1.0",
            "sha256:f1f392cce903c2de516e4b5dd79ea3ddd563cbe799b49909d0d3dbfe92f6286a",
        ),
        "catalog-curated-document-assembly-read-request-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-assembly-read-request-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-assembly-read-request-v1.schema.json",
            "1.0",
            "sha256:87c66631c2bc6474ec1a58f24b76d8b46764b201a75e91fc217c137d38a0d680",
        ),
        "catalog-curated-document-delivery-request-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-delivery-request-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-delivery-request-v1.schema.json",
            "1.0",
            "sha256:6f52f298965d797a624bc4dd28bd0cd1dbc352e684d7f2f8d847ec59fc653f9b",
        ),
        "catalog-curated-document-delivery-response-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-delivery-response-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-delivery-response-v1.schema.json",
            "1.0",
            "sha256:c1398657c32010b9665134c635c825e6945cecc216506af892b0f2d9120cd6cf",
        ),
        "catalog-curated-document-assembly-read-response-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-assembly-read-response-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-assembly-read-response-v1.schema.json",
            "1.0",
            "sha256:af810d88781206215dc0b200c576069f598b446488ecca5b82d54c9ee2d14d32",
        ),
        "catalog-curated-document-assembly-list-request-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-assembly-list-request-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-assembly-list-request-v1.schema.json",
            "1.0",
            "sha256:f778cac8b5a089df0dd0452615d3352e76d6259aced8e83e37888029b8f0071b",
        ),
        "catalog-curated-document-assembly-list-response-v1": CatalogSchemaResource(
            "schemas/catalog-application/catalog-curated-document-assembly-list-response-v1.schema.json",
            "resources/catalog-application/catalog-curated-document-assembly-list-response-v1.schema.json",
            "1.0",
            "sha256:11fe1543f0a1e0ac7a4c45f900ed137c0b2e5fddc3f0a02d07d138f2cbef2419",
        ),
        "curated-document-assembly-manifest-v1": CatalogSchemaResource(
            "schemas/assessment-assembly/curated-document-assembly-manifest-v1.schema.json",
            "resources/assessment-assembly/curated-document-assembly-manifest-v1.schema.json",
            "1.0",
            "sha256:8958aeb33d16902745cca44b13e39743c939f0eb3ee255dec931e8b5440afd04",
        ),
        "external-item-learning-work-input-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-learning-work-input-v1.schema.json",
            "resources/external-item/external-item-learning-work-input-v1.schema.json",
            "1.0",
            "sha256:053dedf291d12494a97ec279c8bf5dff398971257cf54eb117a01622e76b104b",
        ),
        "external-item-learning-page-set-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-learning-page-set-v1.schema.json",
            "resources/external-item/external-item-learning-page-set-v1.schema.json",
            "1.0",
            "sha256:b75f998d4c9b312a54c8a6be1ea5aafb8df800571278dfbf69c4cd4147d227a5",
        ),
        "external-item-learning-result-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-learning-result-v1.schema.json",
            "resources/external-item/external-item-learning-result-v1.schema.json",
            "1.0",
            "sha256:6678f0853973c99090b7530544bdd93b08252615bbe787a523f6d8cceec1f2fe",
        ),
        "external-item-learning-source-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-learning-source-v1.schema.json",
            "resources/external-item/external-item-learning-source-v1.schema.json",
            "1.0",
            "sha256:cc6455097efebeadd422cd9f42f117fa7cb907f0dbb5908dc4ed51975c5dddd5",
        ),
        "external-item-preview-manifest-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-preview-manifest-v1.schema.json",
            "resources/external-item/external-item-preview-manifest-v1.schema.json",
            "1.0",
            "sha256:2dda918d6d7571c52470c6236971dc2120959d49c427cbcca5df95c892c1bbf4",
        ),
        "external-item-archive-stage-index-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-archive-stage-index-v1.schema.json",
            "resources/external-item/external-item-archive-stage-index-v1.schema.json",
            "1.0",
            "sha256:b712d79b50b4731e17ba444a03d476496b29ae5e78a0b91f3745b157c7c76e60",
        ),
        "external-item-import-manifest-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-import-manifest-v1.schema.json",
            "resources/external-item/external-item-import-manifest-v1.schema.json",
            "1.0",
            "sha256:5c305cf7d42948a1c83bf7a5edb086b6121d332bd4e5a8a974c1957d3b61faab",
        ),
        "external-item-row-observation-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-row-observation-v1.schema.json",
            "resources/external-item/external-item-row-observation-v1.schema.json",
            "1.0",
            "sha256:e4de782ebf4f69bd99dec7fe058503214267f69e6f43c38ebbd10743270e9210",
        ),
        "external-item-workbook-mapping-v1": CatalogSchemaResource(
            "schemas/external-item/external-item-workbook-mapping-v1.schema.json",
            "resources/external-item/external-item-workbook-mapping-v1.schema.json",
            "1.0",
            "sha256:81ab18dd8045599811d5656e605a769c5581d2ef266b04c161fd0e28d7cf6ea9",
        ),
        "document-review-pdf-annotation-request-v7": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-pdf-annotation-request-v7.schema.json",
            "resources/catalog-application/document-review-pdf-annotation-request-v7.schema.json",
            "7.0",
            "sha256:547f66da3fdcf660abb171b0663add7dcb8001bda84ed9791b53bf81dceb7efe",
        ),
        "document-review-pdf-annotation-request-v6": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-pdf-annotation-request-v6.schema.json",
            "resources/catalog-application/document-review-pdf-annotation-request-v6.schema.json",
            "6.0",
            "sha256:c9608883c2d2f4981dde3209fb8644bf4b05df9d2cf368ca1eb15a5b8c94641f",
        ),
        "document-review-hwpx-correction-request-v3": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-hwpx-correction-request-v3.schema.json",
            "resources/catalog-application/document-review-hwpx-correction-request-v3.schema.json",
            "3.0",
            "sha256:fedc6963be0f4565c5e229a21965e75292e77adfcd51cac5a96450949206a70a",
        ),
        "document-review-hwpx-correction-plan-v3": CatalogSchemaResource(
            "schemas/document-review/document-review-hwpx-correction-plan-v3.schema.json",
            "resources/document-review/document-review-hwpx-correction-plan-v3.schema.json",
            "3.0",
            "sha256:365e71d09f53924a10bcccb0d0768bcf98c891d8275f2ee29ae76e540e6c7b12",
        ),
        "embedding-gpu-failed-retirement": CatalogSchemaResource(
            "schemas/knowledge/embedding-gpu-failed-retirement-v1.schema.json",
            "resources/knowledge/embedding-gpu-failed-retirement-v1.schema.json",
            "1.0",
            "sha256:4e23e5b8438c5c9389d5061a5598c323e7873f93f02079fa41176377fb74c7ca",
        ),
        "embedding-gpu-allocation-control": CatalogSchemaResource(
            "schemas/knowledge/embedding-gpu-allocation-control-v1.schema.json",
            "resources/knowledge/embedding-gpu-allocation-control-v1.schema.json",
            "1.0",
            "sha256:df9b7d472b337d89c0f06dad49b0ca31c886bdc7b9f63664453dd6330975922b",
        ),
        "embedding-work-batch-result": CatalogSchemaResource(
            "schemas/knowledge/embedding-work-batch-result-v1.schema.json",
            "resources/knowledge/embedding-work-batch-result-v1.schema.json",
            "1.0",
            "sha256:552d31aec38a905623ea608a7b0006d4c706f21a73fad3948abe71c5e4886c18",
        ),
        "embedding-work-batch-input": CatalogSchemaResource(
            "schemas/knowledge/embedding-work-batch-input-v1.schema.json",
            "resources/knowledge/embedding-work-batch-input-v1.schema.json",
            "1.0",
            "sha256:feecd2bebde435773b715c9dc3af0d6a77cb7ef74768165359e13e2f82935005",
        ),
        "embedding-benchmark-failed-attempt": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-failed-attempt-v1.schema.json",
            "resources/knowledge/embedding-benchmark-failed-attempt-v1.schema.json",
            "1.0",
            "sha256:2437de9ac5fafea4b2e3096d918fcdeac396bd529b117aa239138e9fdc287067",
        ),
        "embedding-benchmark-preack-recovery": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-preack-recovery-v1.schema.json",
            "resources/knowledge/embedding-benchmark-preack-recovery-v1.schema.json",
            "1.0",
            "sha256:037849171b58d5cf85d216735b393029e0d326426a3a128eed2afeb829c863ce",
        ),
        "embedding-benchmark-poststart-failure": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-poststart-failure-v1.schema.json",
            "resources/knowledge/embedding-benchmark-poststart-failure-v1.schema.json",
            "1.0",
            "sha256:e8ac0a6b5d06f1376f871ad6c42966f9ae5ffc3ae97381e213a9a1bf950950e0",
        ),
        "embedding-benchmark-poststart-failure-v1.1": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-poststart-failure-v1.1.schema.json",
            "resources/knowledge/embedding-benchmark-poststart-failure-v1.1.schema.json",
            "1.1",
            "sha256:da020334f6a7ad88ea3f12308f0f357e821bb2a04ab6e8ef4f9d55180aedc52a",
        ),
        "embedding-benchmark-poststart-failure-v1.2": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-poststart-failure-v1.2.schema.json",
            "resources/knowledge/embedding-benchmark-poststart-failure-v1.2.schema.json",
            "1.2",
            "sha256:33547b07d145e231cf9acc7ec9eff1ed940069e880dd09ef1b60d5e76eba39c3",
        ),
        "embedding-benchmark-poststart-failure-v1.3": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-poststart-failure-v1.3.schema.json",
            "resources/knowledge/embedding-benchmark-poststart-failure-v1.3.schema.json",
            "1.3",
            "sha256:fbf4f8ca7b80f3d03c297822048289e8c2270164db2987e98cef7de69423343f",
        ),
        "embedding-benchmark-prelaunch-failure": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-prelaunch-failure-v1.schema.json",
            "resources/knowledge/embedding-benchmark-prelaunch-failure-v1.schema.json",
            "1.0",
            "sha256:c339b904046a528d2868c2598049de4e8a6b29036c14ee272176bce3abc459bb",
        ),
        "embedding-registry-v2": CatalogSchemaResource(
            "schemas/knowledge/embedding-registry-v2.schema.json",
            "resources/knowledge/embedding-registry-v2.schema.json",
            "2.0",
            "sha256:088f2981115a8d866e3d720c00c233cba134d3f141c58279b4abcb4f4b348e66",
        ),
        "mixed-embedding-index-v2": CatalogSchemaResource(
            "schemas/knowledge/mixed-embedding-index-v2.schema.json",
            "resources/knowledge/mixed-embedding-index-v2.schema.json",
            "2.0",
            "sha256:3fbd7d4222bab9a4c91080d0015693879615ff09a299076b9233df8733ddc859",
        ),
        "segmented-embedding-index-v1": CatalogSchemaResource(
            "schemas/knowledge/segmented-embedding-index-v1.schema.json",
            "resources/knowledge/segmented-embedding-index-v1.schema.json",
            "1.0",
            "sha256:e0163499ab5b7d970bf173eed0c040604d79d43cc89ac55f4406cb3fc552ee5b",
        ),
        "ordinary-item-graph-publication-command": CatalogSchemaResource(
            "schemas/knowledge/ordinary-item-graph-publication-command-v1.schema.json",
            "resources/knowledge/ordinary-item-graph-publication-command-v1.schema.json",
            "1.0",
            "sha256:2b0f8291ebd0fc4939f6b541cef7e048d0e7b2d23a3005fd64ee4ba5bc974555",
        ),
        "ordinary-item-graph-publication-result": CatalogSchemaResource(
            "schemas/knowledge/ordinary-item-graph-publication-result-v1.schema.json",
            "resources/knowledge/ordinary-item-graph-publication-result-v1.schema.json",
            "1.0",
            "sha256:ff1ec3b956f5e797e5d4caf6e764e4b66e641b297cee9a19087fdbf4dfd39e7b",
        ),
        "item-inference-transfer-v2": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-v2.schema.json",
            "resources/knowledge/item-inference-transfer-v2.schema.json",
            "2.0",
            "sha256:0d43afea255a7ecaac1877f2108ca075ef868622e037e81faf2f95c5c4017d54",
        ),
        "registered-item-review-solution-evidence": CatalogSchemaResource(
            "schemas/knowledge/registered-item-review-solution-evidence-v1.schema.json",
            "resources/knowledge/registered-item-review-solution-evidence-v1.schema.json",
            "1.0",
            "sha256:db934703765b4462f3ff4e8bbf9cff27f1f2900e2851b311cd5b2297a5cd24d5",
        ),
        "general-chat-similarity-observation": CatalogSchemaResource(
            "schemas/knowledge/general-chat-similarity-observation-v1.schema.json",
            "resources/knowledge/general-chat-similarity-observation-v1.schema.json",
            "1.0",
            "sha256:34df201d300b9abe70a0e1c389f889ba526c4a6fea6b2b2316c78b3ff702c195",
        ),
        "chat-ranked-candidate-read": CatalogSchemaResource(
            "schemas/knowledge/chat-ranked-candidate-read-v1.schema.json",
            "resources/knowledge/chat-ranked-candidate-read-v1.schema.json",
            "1.0",
            "sha256:100b2f8bdabf426655bad774748a3fd3e2afd593564893c8438810e886e39b40",
        ),
        "general-chat-similarity-provenance": CatalogSchemaResource(
            "schemas/knowledge/general-chat-similarity-provenance-v1.schema.json",
            "resources/knowledge/general-chat-similarity-provenance-v1.schema.json",
            "1.0",
            "sha256:5832a534f919bdb55e75978c46b888295486da31ed026d1c725008e7e76bcd62",
        ),
        "chat-private-query-scope": CatalogSchemaResource(
            "schemas/knowledge/chat-private-query-scope-v1.schema.json",
            "resources/knowledge/chat-private-query-scope-v1.schema.json",
            "1.0",
            "sha256:096505224a270455ecb603e0aed693d00e0d67ebbef8c458a922490edee4862c",
        ),
        "system-rag-private-chat-query-prepare": CatalogSchemaResource(
            "schemas/knowledge/system-rag-private-chat-query-prepare-v1.schema.json",
            "resources/knowledge/system-rag-private-chat-query-prepare-v1.schema.json",
            "1.0",
            "sha256:9af37ac1dab5062183336016d1522a0e167fe165b592abfc244ee8b689487656",
        ),
        "system-rag-private-chat-query-prepare-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-private-chat-query-prepare-v2.schema.json",
            "resources/knowledge/system-rag-private-chat-query-prepare-v2.schema.json",
            "2.0",
            "sha256:574a074a1b8fb135fe5490300bc10bf4953262747fb81bc6d64667191757d939",
        ),
        "general-chat-private-query-read": CatalogSchemaResource(
            "schemas/knowledge/general-chat-private-query-read-v1.schema.json",
            "resources/knowledge/general-chat-private-query-read-v1.schema.json",
            "1.0",
            "sha256:f0424e012ffcbe663678a83e817a44984a6eae61e8fc18e021421d9a81b116ef",
        ),
        "embedding-native-cuda-index-owner-binding": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-cuda-index-owner-binding-v1.schema.json",
            "resources/knowledge/embedding-native-cuda-index-owner-binding-v1.schema.json",
            "1.0",
            "sha256:67f7be299facf02d9564b214819e86b5be283b116c2b390464b98552efb3a21b",
        ),
        "embedding-native-cuda-index-ready": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-cuda-index-ready-v1.schema.json",
            "resources/knowledge/embedding-native-cuda-index-ready-v1.schema.json",
            "1.0",
            "sha256:f2f33a3e515f5ef4c9e81aebcb940212453cc418c929434b2af3cf77726fae4e",
        ),
        "embedding-benchmark-cuda-ready": CatalogSchemaResource(
            "schemas/knowledge/embedding-benchmark-cuda-ready-v1.schema.json",
            "resources/knowledge/embedding-benchmark-cuda-ready-v1.schema.json",
            "1.0",
            "sha256:c902ead02b103dcff6304cf9fbb9c9e47fcd5db1e23f6e158a7c2660d3913a10",
        ),
        "system-rag-exam-observation-read": CatalogSchemaResource(
            "schemas/knowledge/system-rag-exam-observation-read-v1.schema.json",
            "resources/knowledge/system-rag-exam-observation-read-v1.schema.json",
            "1.0",
            "sha256:78426f9b22d5f6e0b75d4d7fbb36e181265fb890aa1ce29c52db9c9f9bf261b1",
        ),
        "system-rag-exam-observation": CatalogSchemaResource(
            "schemas/knowledge/system-rag-exam-observation-v1.schema.json",
            "resources/knowledge/system-rag-exam-observation-v1.schema.json",
            "1.0",
            "sha256:4eb128c0d2b38f785b00366dc8213f419adb06ae125fa147c29bc4c950db0c46",
        ),
        "embedding-native-runtime-config-v1.3": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-runtime-config-v1.3.schema.json",
            "resources/knowledge/embedding-native-runtime-config-v1.3.schema.json",
            "1.3",
            "sha256:f581d4fdef31dee77a9e9885cb9a009f7658ff3a647b12f867813158cd6dfaae",
        ),
        "embedding-prefix-audit-input-v1.3": CatalogSchemaResource(
            "schemas/knowledge/embedding-prefix-audit-input-v1.3.schema.json",
            "resources/knowledge/embedding-prefix-audit-input-v1.3.schema.json",
            "1.3",
            "sha256:3ed485e0324becea46cfdd88fc3ebd71f8a016b679d10c0a1ca7242b3f959dca",
        ),
        "embedding-native-runtime-config-v1.2": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-runtime-config-v1.2.schema.json",
            "resources/knowledge/embedding-native-runtime-config-v1.2.schema.json",
            "1.2",
            "sha256:d6d837969d4b40deeec8a4e03f4e5597852bc9df3ad71c87fa4fcf7768ac47fb",
        ),
        "embedding-prefix-audit-input-v1.2": CatalogSchemaResource(
            "schemas/knowledge/embedding-prefix-audit-input-v1.2.schema.json",
            "resources/knowledge/embedding-prefix-audit-input-v1.2.schema.json",
            "1.2",
            "sha256:c4b8baa130c032a7ef3513c37df849bf28fd20d500b767bf8eb7bf4e4c89cb9a",
        ),
        "embedding-cuda-host-extension-v1.1": CatalogSchemaResource(
            "schemas/knowledge/embedding-cuda-host-extension-v1.1.schema.json",
            "resources/knowledge/embedding-cuda-host-extension-v1.1.schema.json",
            "1.1",
            "sha256:b6362bdf94c1a7bd32afa252a5acdb3dca04e73b16bdca1ff9937e0a9aa68d0f",
        ),
        "embedding-cuda-host-extension": CatalogSchemaResource(
            "schemas/knowledge/embedding-cuda-host-extension-v1.schema.json",
            "resources/knowledge/embedding-cuda-host-extension-v1.schema.json",
            "1.0",
            "sha256:19aa197a54a7bf8e50164094655522dd8c19dbcebe4dec922912634f9043da0b",
        ),
        "system-rag-private-chat-similarity": CatalogSchemaResource(
            "schemas/knowledge/system-rag-private-chat-similarity-v1.schema.json",
            "resources/knowledge/system-rag-private-chat-similarity-v1.schema.json",
            "1.0",
            "sha256:884bc8b9d873746ffea5cfb5042859a61eaa5942a8f488f4fc3d2d76db14d586",
        ),
        "system-rag-private-chat-similarity-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-private-chat-similarity-v2.schema.json",
            "resources/knowledge/system-rag-private-chat-similarity-v2.schema.json",
            "2.0",
            "sha256:1cd60d0df32bd5b08d72211d5aab4fd5be53e5fe4a2550c3ed0f79002671326b",
        ),
        "embedding-private-chat-query": CatalogSchemaResource(
            "schemas/knowledge/embedding-private-chat-query-v1.schema.json",
            "resources/knowledge/embedding-private-chat-query-v1.schema.json",
            "1.0",
            "sha256:50feda7efee0617663def17ab3684afba2580769c1a6454518d042520f75b75b",
        ),
        "system-rag-private-chat-query-basis": CatalogSchemaResource(
            "schemas/knowledge/system-rag-private-chat-query-basis-v1.schema.json",
            "resources/knowledge/system-rag-private-chat-query-basis-v1.schema.json",
            "1.0",
            "sha256:589521cd1ed918569c41f149eb224376172c493a97b00b256c39cbfa5367b145",
        ),
        "embedding-host-configuration-snapshot": CatalogSchemaResource(
            "schemas/knowledge/embedding-host-configuration-snapshot-v1.schema.json",
            "resources/knowledge/embedding-host-configuration-snapshot-v1.schema.json",
            "1.0",
            "sha256:68db10c1af89fbc95ce977e9a6d4c6c1e10fb3fc543d927e04f2f18a73588221",
        ),
        "system-rag-authoring-reference": CatalogSchemaResource(
            "schemas/knowledge/system-rag-authoring-reference-v1.schema.json",
            "resources/knowledge/system-rag-authoring-reference-v1.schema.json",
            "1.0",
            "sha256:fc2bee449016d3fb3de84be22b6a22f1cee55aa88aa2f79f085b661d2a4e9215",
        ),
        "system-rag-reference-query-prepare-v1.1": CatalogSchemaResource(
            "schemas/knowledge/system-rag-reference-query-prepare-v1_1.schema.json",
            "resources/knowledge/system-rag-reference-query-prepare-v1_1.schema.json",
            "1.1",
            "sha256:d6a9e8f99ecd8173497d6283f8a8f58e9124a1890cee00fed795b2fc86d8cb0f",
        ),
        "system-rag-reference-query-prepare": CatalogSchemaResource(
            "schemas/knowledge/system-rag-reference-query-prepare-v1.schema.json",
            "resources/knowledge/system-rag-reference-query-prepare-v1.schema.json",
            "1.0",
            "sha256:ebc804f035eae57c9b4a649316cd63471203218ecb04603454eb08f2bfa15720",
        ),
        "system-rag-item-similarity-publication": CatalogSchemaResource(
            "schemas/knowledge/system-rag-item-similarity-publication-v1.schema.json",
            "resources/knowledge/system-rag-item-similarity-publication-v1.schema.json",
            "1.0",
            "sha256:38eeb30316421482d0770dc5e97cf014738a967277ed5c662dab0fd044ae001a",
        ),
        "system-rag-workflow-similarity-read": CatalogSchemaResource(
            "schemas/knowledge/system-rag-workflow-similarity-read-v1.schema.json",
            "resources/knowledge/system-rag-workflow-similarity-read-v1.schema.json",
            "1.0",
            "sha256:4173690a974ae475f4dcaca9404003a16d644b37b8d970eb798515c72ad6a384",
        ),
        "system-rag-similarity-reader-configuration": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-reader-configuration-v1.schema.json",
            "resources/knowledge/system-rag-similarity-reader-configuration-v1.schema.json",
            "1.0",
            "sha256:56e414955beda6fd1c9abf05e7acc77175c60c0374caf0e615496a5c73cec2a9",
        ),
        "system-rag-similarity-reader-configuration-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-reader-configuration-v2.schema.json",
            "resources/knowledge/system-rag-similarity-reader-configuration-v2.schema.json",
            "2.0",
            "sha256:17df91dd0e3c3437f61479c03a13428c1cf63f09eb2768e04988fe672f18b9b2",
        ),
        "system-rag-similarity-reader-configuration-v3": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-reader-configuration-v3.schema.json",
            "resources/knowledge/system-rag-similarity-reader-configuration-v3.schema.json",
            "3.0",
            "sha256:b3cb23f75186fbc219bf0c5c11bcda218197e954e2a541e73205f2ffc2307f53",
        ),
        "system-rag-reference-query-prepare-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-reference-query-prepare-v2.schema.json",
            "resources/knowledge/system-rag-reference-query-prepare-v2.schema.json",
            "2.0",
            "sha256:b1bb18afe2fd0d3b302f38f565ef612d8f27505587e83e2678d6300813e3cf32",
        ),
        "system-rag-reference-query-prepare-v3": CatalogSchemaResource(
            "schemas/knowledge/system-rag-reference-query-prepare-v3.schema.json",
            "resources/knowledge/system-rag-reference-query-prepare-v3.schema.json",
            "3.0",
            "sha256:b9f6c62b7b1d778fc11a5bcecb17d8af7ac95208744ee80c603f1c4e7587d3e0",
        ),
        "system-rag-reference-query-prepare-v4": CatalogSchemaResource(
            "schemas/knowledge/system-rag-reference-query-prepare-v4.schema.json",
            "resources/knowledge/system-rag-reference-query-prepare-v4.schema.json",
            "4.0",
            "sha256:fdd2cd340ef9bab72ea95452484a9a4cd4f2308a70acdaa373072db642682418",
        ),
        "system-rag-reference-query-prepare-v6": CatalogSchemaResource(
            "schemas/knowledge/system-rag-reference-query-prepare-v6.schema.json",
            "resources/knowledge/system-rag-reference-query-prepare-v6.schema.json",
            "6.0",
            "sha256:c306392c2ebdfd8d090b096b2fc036d6995ed26014f2cafcc3ad756eef31761d",
        ),
        "system-rag-reference-query-prepare-v5": CatalogSchemaResource(
            "schemas/knowledge/system-rag-reference-query-prepare-v5.schema.json",
            "resources/knowledge/system-rag-reference-query-prepare-v5.schema.json",
            "5.0",
            "sha256:e9ab148e0459c514ff53bada6ee79b681f574d9bb6679dd399cbdabbe5c54681",
        ),
        "system-rag-similarity-context-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-context-v2.schema.json",
            "resources/knowledge/system-rag-similarity-context-v2.schema.json",
            "2.0",
            "sha256:1d40e17c596afe6a421dd7789728bd6741334874595241cb79dab7f292da79e4",
        ),
        "system-rag-similarity-materials-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-materials-v2.schema.json",
            "resources/knowledge/system-rag-similarity-materials-v2.schema.json",
            "2.0",
            "sha256:c22b5907a5b4d9be22b710da89973e445485a89c858a6758d9c568301daaaf40",
        ),
        "system-rag-similarity-materials-v3": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-materials-v3.schema.json",
            "resources/knowledge/system-rag-similarity-materials-v3.schema.json",
            "3.0",
            "sha256:3d7b20af32890a02aeada3bb5727bfa1b7db15365d0c6021e848dc1e73ab5780",
        ),
        "system-rag-similarity-read-v4": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-read-v4.schema.json",
            "resources/knowledge/system-rag-similarity-read-v4.schema.json",
            "4.0",
            "sha256:27b0001939579083763a4af2f987bbfd6c6a4f66b52ee22cf40d1a55a7790561",
        ),
        "system-rag-similarity-read-v3": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-read-v3.schema.json",
            "resources/knowledge/system-rag-similarity-read-v3.schema.json",
            "3.0",
            "sha256:75a8f5f54a2f41ef62e90779cd342fe4bd72b5dc4296b129018517c7125a374d",
        ),
        "system-rag-similarity-read-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-read-v2.schema.json",
            "resources/knowledge/system-rag-similarity-read-v2.schema.json",
            "2.0",
            "sha256:d7beac0fa677e54e3dd2377c9124547378d141b1be95465d51a6af2995c38665",
        ),
        "system-rag-similarity-read": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-read-v1.schema.json",
            "resources/knowledge/system-rag-similarity-read-v1.schema.json",
            "1.0",
            "sha256:6cdf5bf757b524968f7ffa5fe7dae093f7ca01cf28bd5fc20708c27e4e687dbe",
        ),
        "system-rag-similarity-materials": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-materials-v1.schema.json",
            "resources/knowledge/system-rag-similarity-materials-v1.schema.json",
            "1.0",
            "sha256:a81f556811c74a93faf8635e492ec92a5791948428f9995179b27dea77bc640b",
        ),
        "embedding-native-cuda-probe-lease-ready": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-cuda-probe-lease-ready-v1.schema.json",
            "resources/knowledge/embedding-native-cuda-probe-lease-ready-v1.schema.json",
            "1.0",
            "sha256:f2d741a420707cc5fcf686fd379f089558faf339c36c505ef720cf977f409744",
        ),
        "embedding-native-cuda-probe": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-cuda-probe-v1.schema.json",
            "resources/knowledge/embedding-native-cuda-probe-v1.schema.json",
            "1.0",
            "sha256:ee3b8ad46c92cf88995f351b63072fdccc0283457b49d614626bc3dab633cd8c",
        ),
        "embedding-native-cpu-probe": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-cpu-probe-v1.schema.json",
            "resources/knowledge/embedding-native-cpu-probe-v1.schema.json",
            "1.0",
            "sha256:133d5989acda16ec9f63fc10cbd5f57b114c4c816214c01bcb2e064eab2e14b3",
        ),
        "embedding-reference-query-input-v1.1": CatalogSchemaResource(
            "schemas/knowledge/embedding-reference-query-input-v1_1.schema.json",
            "resources/knowledge/embedding-reference-query-input-v1_1.schema.json",
            "1.1",
            "sha256:03a2d1332fefef201d30baae59597dda49a46f5650c45bf1384cf20a1f08c81d",
        ),
        "system-rag-similarity-context": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-context-v1.schema.json",
            "resources/knowledge/system-rag-similarity-context-v1.schema.json",
            "1.0",
            "sha256:7d1d4bb07964060143acacb32a3dad8ccbc41519d5847742ffe5deb739b57b20",
        ),
        "system-rag-similarity-delivery": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-delivery-v1.schema.json",
            "resources/knowledge/system-rag-similarity-delivery-v1.schema.json",
            "1.0",
            "sha256:c403071c18e44cdad39d96ccb7e6c6454ac27fd76c83d7ac6e98e4b938c3fa65",
        ),
        "system-rag-similarity-delivery-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-similarity-delivery-v2.schema.json",
            "resources/knowledge/system-rag-similarity-delivery-v2.schema.json",
            "2.0",
            "sha256:2d92734f5a97a305ed9a9cb73a77beac631b4b57fbbb75af54d34406a2aaf5f6",
        ),
        "system-rag-item-similarity-publication-v2": CatalogSchemaResource(
            "schemas/knowledge/system-rag-item-similarity-publication-v2.schema.json",
            "resources/knowledge/system-rag-item-similarity-publication-v2.schema.json",
            "2.0",
            "sha256:2e7be3215c382a501f2640d5fb4efd33d9ef6a70efd821bb577b56cce8d2baff",
        ),
        "embedding-reference-query": CatalogSchemaResource(
            "schemas/knowledge/embedding-reference-query-v1.schema.json",
            "resources/knowledge/embedding-reference-query-v1.schema.json",
            "1.0",
            "sha256:51c563a0b329c3cb81ac3e2a2ca8d53db1019099c10f447c9019f770303daf44",
        ),
        "embedding-native-runtime-config": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-runtime-config-v1.schema.json",
            "resources/knowledge/embedding-native-runtime-config-v1.schema.json",
            "1.0",
            "sha256:f48da8820d2452fe62cfaa8b3401f42abac2f43b94eaf1a18968e5f8492bef5e",
        ),
        "embedding-native-runtime-config-v1.1": CatalogSchemaResource(
            "schemas/knowledge/embedding-native-runtime-config-v1.1.schema.json",
            "resources/knowledge/embedding-native-runtime-config-v1.1.schema.json",
            "1.1",
            "sha256:2dbd806065e6d9d9d852bd4fcc073d7d3bd8851fe7eeeb92d68a3469880b3a1c",
        ),
        "embedding-prefix-audit-input-v1.1": CatalogSchemaResource(
            "schemas/knowledge/embedding-prefix-audit-input-v1.1.schema.json",
            "resources/knowledge/embedding-prefix-audit-input-v1.1.schema.json",
            "1.1",
            "sha256:cddd8cc3911a99a13614c95dde3e5cf697fc11d5b00c6416c82780a23b73d538",
        ),
        "embedding-device-benchmark": CatalogSchemaResource(
            "schemas/knowledge/embedding-device-benchmark-v1.schema.json",
            "resources/knowledge/embedding-device-benchmark-v1.schema.json",
            "1.0",
            "sha256:c8105987d684f6a276fe92361b830663487bdaa5df47c1eb47b6407dd1ee07ad",
        ),
        "embedding-device-benchmark-v1.1": CatalogSchemaResource(
            "schemas/knowledge/embedding-device-benchmark-v1.1.schema.json",
            "resources/knowledge/embedding-device-benchmark-v1.1.schema.json",
            "1.1",
            "sha256:6837c3abe6de51e00e149331422f144223f5b67579ddc41d269d9cdd2f01e690",
        ),
        "embedding-device-benchmark-v1.2": CatalogSchemaResource(
            "schemas/knowledge/embedding-device-benchmark-v1.2.schema.json",
            "resources/knowledge/embedding-device-benchmark-v1.2.schema.json",
            "1.2",
            "sha256:df59b77de1e2dce88431396be3c01d1ac89700f18c899775fcb43de1189334e3",
        ),
        "embedding-installed-runtime-proof": CatalogSchemaResource(
            "schemas/knowledge/embedding-installed-runtime-proof-v1.schema.json",
            "resources/knowledge/embedding-installed-runtime-proof-v1.schema.json",
            "1.0",
            "sha256:303342c0815c0aadb569d90c8f2106587e9bcbb04b1c1cf5d3d50c9a80fbe5c9",
        ),
        "embedding-runtime-bundle": CatalogSchemaResource(
            "schemas/knowledge/embedding-runtime-bundle-v1.schema.json",
            "resources/knowledge/embedding-runtime-bundle-v1.schema.json",
            "1.0",
            "sha256:221d99c694efd24224b69ae8de31df72b21057683cdc4dc05fff072d754da932",
        ),
        "embedding-registry": CatalogSchemaResource(
            "schemas/knowledge/embedding-registry-v1.schema.json",
            "resources/knowledge/embedding-registry-v1.schema.json",
            "1.0",
            "sha256:443d6c2bac150de275c8d69bf7bc3e01bf720002115564fae1002c77e3fb47a5",
        ),
        "item-inference-transfer-embedding": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-embedding-v1.schema.json",
            "resources/knowledge/item-inference-transfer-embedding-v1.schema.json",
            "1.0",
            "sha256:36495b830932ac0f7afdaca7a0909652c61dc16a13d01488651cf84978d83b52",
        ),
        "item-inference-transfer-retry": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-retry-v1.schema.json",
            "resources/knowledge/item-inference-transfer-retry-v1.schema.json",
            "1.0",
            "sha256:1198bbd9071ec67b4e7a0a60f47149b7496ebbaba3686117c4420e58646f7f1b",
        ),
        "item-inference-transfer-invocation-v1.1": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-invocation-v1_1.schema.json",
            "resources/knowledge/item-inference-transfer-invocation-v1_1.schema.json",
            "1.1",
            "sha256:2f42643229b653368415855eaa06121f3f99e28b221f21aca4db8c25eb566e56",
        ),
        "item-inference-transfer-workflow-binding-v1.1": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-workflow-binding-v1_1.schema.json",
            "resources/knowledge/item-inference-transfer-workflow-binding-v1_1.schema.json",
            "1.1",
            "sha256:33aa41423e63ad3d9ba56761029df72c2be9c637c38a784d4b499d4f5930b302",
        ),
        "item-inference-transfer-pair-result-v1.1": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-pair-result-v1_1.schema.json",
            "resources/knowledge/item-inference-transfer-pair-result-v1_1.schema.json",
            "1.1",
            "sha256:5dd12768a41eef7d91edfbeb9effc399f2ad7525306f213bb945c3c7a3ec1451",
        ),
        "item-inference-transfer-human-review": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-human-review-v1.schema.json",
            "resources/knowledge/item-inference-transfer-human-review-v1.schema.json",
            "1.0",
            "sha256:ca7d29dcaa926641e714fe50c08f30819d31ed0c6fd50318161bced08198a975",
        ),
        "item-inference-transfer-metadata": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-metadata-v1.schema.json",
            "resources/knowledge/item-inference-transfer-metadata-v1.schema.json",
            "1.0",
            "sha256:6cbbb35c2b433ac55642eddc9a66adaa3dd2e8320a00260ec621d3a234a5afe1",
        ),
        "item-inference-transfer-invocation": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-invocation-v1.schema.json",
            "resources/knowledge/item-inference-transfer-invocation-v1.schema.json",
            "1.0",
            "sha256:92d3bca3591f54242be1d10d5b467ed6f1734f7417c523ce63d3a24c04e888cd",
        ),
        "item-inference-transfer-workflow-binding": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-workflow-binding-v1.schema.json",
            "resources/knowledge/item-inference-transfer-workflow-binding-v1.schema.json",
            "1.0",
            "sha256:626ff58c2644e46749c0c5e36a36c9ed45f3fc68491e38cfbc24d91843274b96",
        ),
        "item-inference-transfer-snapshot-binding": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-snapshot-binding-v1.schema.json",
            "resources/knowledge/item-inference-transfer-snapshot-binding-v1.schema.json",
            "1.0",
            "sha256:b185c1d186f6aecbaae7bea976311430496e0b2e353aefe5c36e4afd7b8ac204",
        ),
        "item-inference-transfer-snapshot": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-snapshot-v1.schema.json",
            "resources/knowledge/item-inference-transfer-snapshot-v1.schema.json",
            "1.0",
            "sha256:f19f63a5b9b16f3eaebbf6b7ac5296a79f5d97cf535389566194e8b3d8867850",
        ),
        "item-inference-transfer-experiment": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-experiment-v1.schema.json",
            "resources/knowledge/item-inference-transfer-experiment-v1.schema.json",
            "1.0",
            "sha256:becaa7e8281f429267ba9cdcfb03129a5f51ecf53f06b4fcfdf7b9b0789df91b",
        ),
        "item-inference-transfer": CatalogSchemaResource(
            "schemas/knowledge/item-inference-transfer-v1.schema.json",
            "resources/knowledge/item-inference-transfer-v1.schema.json",
            "1.0",
            "sha256:79e197f598d5fadea0ef757208bd01f05783e83499317680ee804f43600fdff2",
        ),
        "mock-exam-assembly-cohort": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-assembly-cohort-v1.schema.json",
            "resources/assessment-assembly/mock-exam-assembly-cohort-v1.schema.json",
            "1.0",
            "sha256:4e6e7b74f44dfe42cf392ebefe07d7ffbdcd6d5bbf2d7a29b9ba7aeda225530b",
        ),
        "mock-exam-item-review-publication-command": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-item-review-publication-command-v1.schema.json",
            "resources/assessment-assembly/"
            "mock-exam-item-review-publication-command-v1.schema.json",
            "1.0",
            "sha256:272512348fd2a8d199d93e0de1fc067dfd761d1387040b9e7fb6e26ca1a1b893",
        ),
        "mock-exam-item-review-publication-result": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-item-review-publication-result-v1.schema.json",
            "resources/assessment-assembly/mock-exam-item-review-publication-result-v1.schema.json",
            "1.0",
            "sha256:7c5925cea23b97b882ed12776c993db611fabac35b5056c41833f727eb989061",
        ),
        "mock-exam-item-review-publication-result-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-item-review-publication-result-v2.schema.json",
            "resources/assessment-assembly/mock-exam-item-review-publication-result-v2.schema.json",
            "2.0",
            "sha256:50dddba5c0167a0edb6993825d7ad62abb6c56bb6c707e2d103e7a2adedaa065",
        ),
        "mock-exam-item-review-publication-result-v3": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-item-review-publication-result-v3.schema.json",
            "resources/assessment-assembly/mock-exam-item-review-publication-result-v3.schema.json",
            "3.0",
            "sha256:b1069f0b2acdd340382cad71ae212117d45525921c61b93c1f2cdb11a29069ee",
        ),
        "mock-exam-item-review-decision": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-item-review-decision-v1.schema.json",
            "resources/assessment-assembly/mock-exam-item-review-decision-v1.schema.json",
            "1.0",
            "sha256:5f0934dfb60d8daf03f32aee080ea0f75b5930553e7bc697a592954552e9fd80",
        ),
        "mock-exam-item-review-decision-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-item-review-decision-v2.schema.json",
            "resources/assessment-assembly/mock-exam-item-review-decision-v2.schema.json",
            "2.0",
            "sha256:7cb83fc19ce124f49bdd9829e3a846c318f85dfa6f3578d69594404fd414bf76",
        ),
        "mock-exam-item-review-decision-v3": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-item-review-decision-v3.schema.json",
            "resources/assessment-assembly/mock-exam-item-review-decision-v3.schema.json",
            "3.0",
            "sha256:e5195f0f76997f8b458ea85e4f3eff1c18aaeb1fbbb023214f6653c3ad5e2ddc",
        ),
        "mock-exam-review-eligibility-query": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-review-eligibility-query-v1.schema.json",
            "resources/assessment-assembly/mock-exam-review-eligibility-query-v1.schema.json",
            "1.0",
            "sha256:92c0a88776f37443c599c298edde768270957e40f0f1135cbd5cc5f519d32715",
        ),
        "mock-exam-review-eligibility-result": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-review-eligibility-result-v1.schema.json",
            "resources/assessment-assembly/mock-exam-review-eligibility-result-v1.schema.json",
            "1.0",
            "sha256:5d8ce21540dbda8f38cda3f008e3379646e06505c6435e95b16095f1a6e8f7c2",
        ),
        "mock-exam-review-eligibility-result-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-review-eligibility-result-v2.schema.json",
            "resources/assessment-assembly/mock-exam-review-eligibility-result-v2.schema.json",
            "2.0",
            "sha256:d1de598f3f8d754df44aff968199eb532eb0bb3ba0c00a72a04ac09a5f5e1557",
        ),
        "mock-exam-review-eligibility-result-v3": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-review-eligibility-result-v3.schema.json",
            "resources/assessment-assembly/mock-exam-review-eligibility-result-v3.schema.json",
            "3.0",
            "sha256:a5023d968ad7346f342bf0f9e79dafb5cd46d2b0d49c06cec673ff5e39f89f27",
        ),
        "mock-exam-production-plan": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-production-plan-v1.schema.json",
            "resources/assessment-assembly/mock-exam-production-plan-v1.schema.json",
            "1.0",
            "sha256:9f0cd769669d7394c59a8683f467bcc93a0846f6e6620a64d374f17802099f41",
        ),
        "mock-exam-production-plan-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-production-plan-v2.schema.json",
            "resources/assessment-assembly/mock-exam-production-plan-v2.schema.json",
            "2.0",
            "sha256:d3bddcbbb236cbfba595587ea373445224de9d02bfa2e975a7dd5010ca48483f",
        ),
        "mock-exam-production-plan-v3": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-production-plan-v3.schema.json",
            "resources/assessment-assembly/mock-exam-production-plan-v3.schema.json",
            "3.0",
            "sha256:687b663f099310209301d1931eb27368cfd8873a38c77b3ee5d3c05b2106523f",
        ),
        "mock-exam-production-plan-v4": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-production-plan-v4.schema.json",
            "resources/assessment-assembly/mock-exam-production-plan-v4.schema.json",
            "4.0",
            "sha256:45d60126e2faaa91f4cd923d4d5230ba53c7bd8f1b4d35c3805728c9ca860094",
        ),
        "mock-exam-production-plan-v5": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-production-plan-v5.schema.json",
            "resources/assessment-assembly/mock-exam-production-plan-v5.schema.json",
            "5.0",
            "sha256:19ac3236bbe655179aec6050353a037985900bd7905e3ce1ad8aa327ab25d30c",
        ),
        "mock-exam-assembly-manifest": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-assembly-manifest-v1.schema.json",
            "resources/assessment-assembly/mock-exam-assembly-manifest-v1.schema.json",
            "1.0",
            "sha256:979d81c600eb8a1242c96bc3c5ade26792f6ac9c89ec22851fe1b10419808ab2",
        ),
        "mock-exam-assembly-manifest-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-assembly-manifest-v2.schema.json",
            "resources/assessment-assembly/mock-exam-assembly-manifest-v2.schema.json",
            "2.0",
            "sha256:4c6e6788af06d6d11e146bc740c81c89659a250207d23257f4f346512752418a",
        ),
        "mock-exam-assembly-manifest-v3": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-assembly-manifest-v3.schema.json",
            "resources/assessment-assembly/mock-exam-assembly-manifest-v3.schema.json",
            "3.0",
            "sha256:fed79f9105f6ea8cd5f2d9bfa53a5c26114c5b880be3ece3befec51f48155c9e",
        ),
        "mock-exam-assembly-plan": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-assembly-plan-v1.schema.json",
            "resources/assessment-assembly/mock-exam-assembly-plan-v1.schema.json",
            "1.0",
            "sha256:b962682195f8b5496fbcce89eed9b4f3daf9a3f27ba07c37307f1a78bce1cd56",
        ),
        "mock-exam-assembly-plan-v2": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-assembly-plan-v2.schema.json",
            "resources/assessment-assembly/mock-exam-assembly-plan-v2.schema.json",
            "2.0",
            "sha256:6b349f47507b2cb81a0e7e8a210efe63df6f55a96fd41d7bd3a86486f50cf891",
        ),
        "mock-exam-layout-policy": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-layout-policy-v1.schema.json",
            "resources/assessment-assembly/mock-exam-layout-policy-v1.schema.json",
            "1.0",
            "sha256:5841b8770b3baab7440c27e39303a1e27fd06513cfcc1093f6fbf73dbcd0428c",
        ),
        "mock-exam-rating-policy": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-rating-policy-v1.schema.json",
            "resources/assessment-assembly/mock-exam-rating-policy-v1.schema.json",
            "1.0",
            "sha256:e5b0bd19c72c85c93a3de83641e255dd61b3ab20b1af49244bdcb206e859be9c",
        ),
        "mock-exam-assembly-policy": CatalogSchemaResource(
            "schemas/assessment-assembly/mock-exam-assembly-policy-v1.schema.json",
            "resources/assessment-assembly/mock-exam-assembly-policy-v1.schema.json",
            "1.0",
            "sha256:85b1ec2e031452d1a514b7eb530c603d2f25fa258adde662dc10b8152d3ba0ba",
        ),
        "assessment-assembly-manifest": CatalogSchemaResource(
            "schemas/legacy-usage/assessment-assembly-manifest-v1.schema.json",
            "resources/legacy-usage/assessment-assembly-manifest-v1.schema.json",
            "1.0",
            "sha256:785d470fceff548e4d6d01a4b5c964bd1193f659d66c4844bce07fb7a3ee62c6",
        ),
        "intake-manifest": CatalogSchemaResource(
            "schemas/content-intake/intake-manifest-v1.schema.json",
            "resources/content-intake/intake-manifest-v1.schema.json",
            "1.0",
            "sha256:5f3b9dcd459988143491557ccf5f220a53c0467d461235ba22de587d0c8b63f0",
        ),
        "pdf-document-review-intake-manifest": CatalogSchemaResource(
            "schemas/document-review/pdf-document-review-intake-manifest-v1.schema.json",
            "resources/document-review/pdf-document-review-intake-manifest-v1.schema.json",
            "1.0",
            "sha256:32c2ccf98930d6e865aaeefe31abbf37e5749f21851bfbf9446d64ecb70683d6",
        ),
        "document-review-evidence-plan": CatalogSchemaResource(
            "schemas/document-review/document-review-evidence-plan-v1.schema.json",
            "resources/document-review/document-review-evidence-plan-v1.schema.json",
            "1.0",
            "sha256:62cc57bec58327da8ab18d83a42307bea34bd8bb09f9a365d35d005d91ccede0",
        ),
        "review-textbook-evidence": CatalogSchemaResource(
            "schemas/knowledge/review-textbook-evidence-v1.schema.json",
            "resources/knowledge/review-textbook-evidence-v1.schema.json",
            "1.0",
            "sha256:8e402808b0dcea6a6358cd0cacf9a7e479518ce9da6d34abd85fa27e684955ae",
        ),
        "review-textbook-usage": CatalogSchemaResource(
            "schemas/knowledge/review-textbook-usage-v1.schema.json",
            "resources/knowledge/review-textbook-usage-v1.schema.json",
            "1.0",
            "sha256:e9f284c672230c6fa701b967490d8c731c2c5cd0f2f0c46228a6e8875b8e8a56",
        ),
        "document-review-textbook-evidence-request": CatalogSchemaResource(
            "schemas/catalog-application/document-review-textbook-evidence-request-v1.schema.json",
            "resources/catalog-application/document-review-textbook-evidence-request-v1.schema.json",
            "1.0",
            "sha256:291d403c17d44975de0f91a5cc96f53d94b50cc932a35d0d791ad3aaa5eaa146",
        ),
        "document-review-textbook-evidence-response": CatalogSchemaResource(
            "schemas/catalog-application/document-review-textbook-evidence-response-v1.schema.json",
            "resources/catalog-application/document-review-textbook-evidence-response-v1.schema.json",
            "1.0",
            "sha256:e6e7eb7bd0fb037b1dc8a094a58a63e88d40f7bfe41e27c08fc8409cfc786da6",
        ),
        "document-review-evidence-request": CatalogSchemaResource(
            "schemas/catalog-application/document-review-evidence-request-v1.schema.json",
            "resources/catalog-application/document-review-evidence-request-v1.schema.json",
            "1.0",
            "sha256:c9b8d219761ead1f8630809bb29513ee730fae35a947ada0093ae1dd71bc98c1",
        ),
        "document-review-evidence-response": CatalogSchemaResource(
            "schemas/catalog-application/document-review-evidence-response-v1.schema.json",
            "resources/catalog-application/document-review-evidence-response-v1.schema.json",
            "1.0",
            "sha256:b30460358b6c7e83973cb5f85bbd52382f5f07fa05afaf20a35a90a4e45ac793",
        ),
        "pdf-document-review-intake-request": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "pdf-document-review-intake-request-v1.schema.json"
            ),
            ("resources/catalog-application/pdf-document-review-intake-request-v1.schema.json"),
            "1.0",
            "sha256:c9bc0a613b321ad7a4e1b6f5f4deba19f86615841af9de8c6ab28a30b0f5b390",
        ),
        "pdf-document-review-intake-response": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "pdf-document-review-intake-response-v1.schema.json"
            ),
            ("resources/catalog-application/pdf-document-review-intake-response-v1.schema.json"),
            "1.0",
            "sha256:78901a218555b0f9de62f4bf9ac303032cfa7ded812e63c804d33a69775da24a",
        ),
        "document-review-intake-manifest-v2": CatalogSchemaResource(
            "schemas/document-review/document-review-intake-manifest-v2.schema.json",
            "resources/document-review/document-review-intake-manifest-v2.schema.json",
            "2.0",
            "sha256:2db5aec370f13028383de3d68f2713828b84c2107331cd7f520894b5509d3169",
        ),
        "document-review-intake-request-v2": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-intake-request-v2.schema.json",
            "resources/catalog-application/document-review-intake-request-v2.schema.json",
            "2.0",
            "sha256:acf9bc93b25318cf304c85cbb63598a619956f3d7207ab66eb6127128c082977",
        ),
        "document-review-intake-response-v2": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-intake-response-v2.schema.json",
            "resources/catalog-application/document-review-intake-response-v2.schema.json",
            "2.0",
            "sha256:982cbba5d9ce69f95cbda32a5fe5a7dfedf4d828d49b4e0c2228a6a1f4b435e5",
        ),
        "document-review-source-upload-manifest-v1": CatalogSchemaResource(
            "schemas/document-review/document-review-source-upload-manifest-v1.schema.json",
            "resources/document-review/document-review-source-upload-manifest-v1.schema.json",
            "1.0",
            "sha256:3c9c3fed9c98d655e96c4372f6e4f0f68fdde094ff5289ff6985f12e7cbec60f",
        ),
        "document-review-intake-manifest-v3": CatalogSchemaResource(
            "schemas/document-review/document-review-intake-manifest-v3.schema.json",
            "resources/document-review/document-review-intake-manifest-v3.schema.json",
            "3.0",
            "sha256:31a48720f4d1802435c1f59a9b79b30392e230dd8d2311fb35c1542ef5ae1677",
        ),
        "office-document-conversion-outcome-v1": CatalogSchemaResource(
            "schemas/document-review/office-document-conversion-outcome-v1.schema.json",
            "resources/document-review/office-document-conversion-outcome-v1.schema.json",
            "1.0",
            "sha256:f20ee93d89d590b2885b2d19dcd64e6158df3f016611a17cc2d534f244dca007",
        ),
        "document-review-intake-request-v3": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-intake-request-v3.schema.json",
            "resources/catalog-application/document-review-intake-request-v3.schema.json",
            "3.0",
            "sha256:0447ce890ffb482fa967c55e5652a66fe57023fd376fcc54250a2bd92503ae32",
        ),
        "document-review-intake-response-v3": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-intake-response-v3.schema.json",
            "resources/catalog-application/document-review-intake-response-v3.schema.json",
            "3.0",
            "sha256:bda9770d17f7ce31199dab195c37ed3b6242f45f9af834fdaf632eb060e4b859",
        ),
        "document-review-hwpx-correction-request-v2": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-hwpx-correction-request-v2.schema.json",
            "resources/catalog-application/document-review-hwpx-correction-request-v2.schema.json",
            "2.0",
            "sha256:10280c29dd927a3c3b49aa0ff3fb0542c63eabbc6a6a99a72b7fc7522cdc1035",
        ),
        "document-review-pdf-annotation-request-v4": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-pdf-annotation-request-v4.schema.json",
            "resources/catalog-application/document-review-pdf-annotation-request-v4.schema.json",
            "4.0",
            "sha256:074ea17cf18f8360f83e4d1cf2b06a28ae8f8ca4b03761e00f63bd1c30b357c8",
        ),
        "document-review-pdf-annotation-request-v5": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-pdf-annotation-request-v5.schema.json",
            "resources/catalog-application/document-review-pdf-annotation-request-v5.schema.json",
            "5.0",
            "sha256:1267fa7757b3d340566f5d100e52f20d77e5b6748b3688a0e5314c88638a00e0",
        ),
        "document-review-hwpx-correction-plan-v2": CatalogSchemaResource(
            "schemas/document-review/document-review-hwpx-correction-plan-v2.schema.json",
            "resources/document-review/document-review-hwpx-correction-plan-v2.schema.json",
            "2.0",
            "sha256:528e65ef165c2247e556b5ccd916c5b26f446c8edb78fb3f3f26cce0985aae2a",
        ),
        "document-review-hwpx-correction-request": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-hwpx-correction-request-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-hwpx-correction-request-v1.schema.json"
            ),
            "1.0",
            "sha256:62212d93d6ce15223a60e775b6eb901cc9c4e228256a6e56ee183f98573c7019",
        ),
        "document-review-hwpx-correction-response": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-hwpx-correction-response-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-hwpx-correction-response-v1.schema.json"
            ),
            "1.0",
            "sha256:571956d3b6e4f0c34e75f3a5e59603a1df28ec4113e52824b459513ba7af6582",
        ),
        "document-review-hwpx-correction-media-request": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-hwpx-correction-media-request-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-hwpx-correction-media-request-v1.schema.json"
            ),
            "1.0",
            "sha256:1970162089fc2d5648295c10adc5e51aba58f2929009ef3cefad326617e85bbe",
        ),
        "document-review-hwpx-correction-media-response": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-hwpx-correction-media-response-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-hwpx-correction-media-response-v1.schema.json"
            ),
            "1.0",
            "sha256:3167d799d8142a1dd0bbeb0f27c9d7471bafee1755aca3a080c4396364ba7cec",
        ),
        "document-review-hwpx-correction-plan": CatalogSchemaResource(
            "schemas/document-review/document-review-hwpx-correction-plan-v1.schema.json",
            "resources/document-review/document-review-hwpx-correction-plan-v1.schema.json",
            "1.0",
            "sha256:26992284f11810a230c6d77b702a41c8064beb38ea7d381ec7f01ea923ec0058",
        ),
        "document-review-hwpx-correction-result": CatalogSchemaResource(
            "schemas/document-review/document-review-hwpx-correction-result-v1.schema.json",
            "resources/document-review/document-review-hwpx-correction-result-v1.schema.json",
            "1.0",
            "sha256:a99384585c6d6d9b42082733bd4a3d482fad15b166582d688366442696ff0dd2",
        ),
        "document-review-pdf-annotation-request": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-pdf-annotation-request-v1.schema.json"
            ),
            ("resources/catalog-application/document-review-pdf-annotation-request-v1.schema.json"),
            "1.0",
            "sha256:bf4bffe7f5ce2030d7403000fc9f354a25a4d03cc86a211cd5ae80bf941c16d8",
        ),
        "document-review-pdf-annotation-request-v2": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-pdf-annotation-request-v2.schema.json"
            ),
            ("resources/catalog-application/document-review-pdf-annotation-request-v2.schema.json"),
            "2.0",
            "sha256:7be6dab92977290406b82fed25c597b97f93b5b6606bddccca3b1f81dbc3eed8",
        ),
        "document-review-pdf-annotation-request-v3": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-pdf-annotation-request-v3.schema.json"
            ),
            ("resources/catalog-application/document-review-pdf-annotation-request-v3.schema.json"),
            "3.0",
            "sha256:f192409e3bfcc8a5eaadda013cf7560abd676e19930780bc060a27f374adec6b",
        ),
        "document-review-pdf-annotation-response": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-pdf-annotation-response-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-pdf-annotation-response-v1.schema.json"
            ),
            "1.0",
            "sha256:688036a8101999d62414ebee4445f48d4acf8c78f9f46dbaaf38ceba52b662fe",
        ),
        "document-review-pdf-annotation-response-v2": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-pdf-annotation-response-v2.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-pdf-annotation-response-v2.schema.json"
            ),
            "2.0",
            "sha256:746458392aa78bdfec02d6edc45b4edd51c421743c2816ba219f89bb40be03a4",
        ),
        "document-review-pdf-annotation-response-v3": CatalogSchemaResource(
            "schemas/catalog/catalog-application/document-review-pdf-annotation-response-v3.schema.json",
            "resources/catalog-application/document-review-pdf-annotation-response-v3.schema.json",
            "3.0",
            "sha256:8b7c468dfc2daae44b252b4a039e12821e4f3c433e759f9a6666c33a3905d256",
        ),
        "document-review-pdf-annotation-media-request": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-pdf-annotation-media-request-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-pdf-annotation-media-request-v1.schema.json"
            ),
            "1.0",
            "sha256:64ebdb48209bd3021c3f80335cddd811897569ba299b04f12398a2a4c09f9f50",
        ),
        "document-review-pdf-annotation-media-response": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "document-review-pdf-annotation-media-response-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "document-review-pdf-annotation-media-response-v1.schema.json"
            ),
            "1.0",
            "sha256:437cbe2367c7e58dff5ee0c695890faefedd5484ad7c8b342f42c394fef48f9f",
        ),
        "document-review-pdf-annotation-manifest": CatalogSchemaResource(
            "schemas/document-review/document-review-pdf-annotation-manifest-v1.schema.json",
            "resources/document-review/document-review-pdf-annotation-manifest-v1.schema.json",
            "1.0",
            "sha256:442e77ce1bcebc0306d020c7cffcf288074799a32bb4798d5a1f212ba815e083",
        ),
        "document-review-pdf-annotation-manifest-v2": CatalogSchemaResource(
            "schemas/document-review/document-review-pdf-annotation-manifest-v2.schema.json",
            "resources/document-review/document-review-pdf-annotation-manifest-v2.schema.json",
            "2.0",
            "sha256:81e1647a71f138424f87d2401527759f197228386862ff8228800f1e6a1b9bd9",
        ),
        "document-review-pdf-annotation-manifest-v3": CatalogSchemaResource(
            "schemas/document-review/document-review-pdf-annotation-manifest-v3.schema.json",
            "resources/document-review/document-review-pdf-annotation-manifest-v3.schema.json",
            "3.0",
            "sha256:b77d190b78a61388c76fa818536a1a6cdb7a5074920a3a41c5cebc1e88ab4fe3",
        ),
        "document-review-pdf-annotation-result": CatalogSchemaResource(
            "schemas/document-review/document-review-pdf-annotation-result-v1.schema.json",
            "resources/document-review/document-review-pdf-annotation-result-v1.schema.json",
            "1.0",
            "sha256:426be96da09053ef3b716f19f64e2d87e7ff5c178d63ce39f88cabf710232567",
        ),
        "document-review-pdf-annotation-result-v2": CatalogSchemaResource(
            "schemas/document-review/document-review-pdf-annotation-result-v2.schema.json",
            "resources/document-review/document-review-pdf-annotation-result-v2.schema.json",
            "2.0",
            "sha256:81b4e95d1be0988ffe6f3ef9d72c9b9ed432e868a60615e72e0156edf1fcf983",
        ),
        "document-review-pdf-annotation-result-v3": CatalogSchemaResource(
            "schemas/document-review/document-review-pdf-annotation-result-v3.schema.json",
            "resources/document-review/document-review-pdf-annotation-result-v3.schema.json",
            "3.0",
            "sha256:ae81d99626100823f91b5f1d95e3dae909fa8716ed9c07987cfaa8ab36c88c0f",
        ),
        "mapping-proposal": CatalogSchemaResource(
            "schemas/content-intake/mapping-proposal-v1.schema.json",
            "resources/content-intake/mapping-proposal-v1.schema.json",
            "1.0",
            "sha256:4e2699ca42b8fe0c4ecb0993ce4119110cbebf273eecb135d57414c7e1e40a83",
        ),
        "legacy-usage-import-manifest": CatalogSchemaResource(
            "schemas/legacy-usage/legacy-usage-import-manifest-v1.schema.json",
            "resources/legacy-usage/legacy-usage-import-manifest-v1.schema.json",
            "1.0",
            "sha256:c25893647ebab2969b8f403f409a52c3fa78d169277d1cc00db483f2ee21c3a0",
        ),
        "legacy-usage-mapping-contract": CatalogSchemaResource(
            "schemas/legacy-usage/legacy-usage-mapping-contract-v1.schema.json",
            "resources/legacy-usage/legacy-usage-mapping-contract-v1.schema.json",
            "1.0",
            "sha256:9e697413fe059e3041b6e828d5ec280f27b9cf83466969625a45d1066d9f8548",
        ),
        "legacy-usage-row-proposal": CatalogSchemaResource(
            "schemas/legacy-usage/legacy-usage-row-proposal-v1.schema.json",
            "resources/legacy-usage/legacy-usage-row-proposal-v1.schema.json",
            "1.0",
            "sha256:60824ea6e061eeb56e447af4312e15296d9a88abee42a70ef45808af5049957f",
        ),
        "legacy-source-inventory": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-inventory-v1.schema.json",
            "resources/legacy-knowledge/legacy-source-inventory-v1.schema.json",
            "1.0",
            "sha256:7fdce3b0bfeab4248c546d3eb6404fc9ddc8a5f340b31d48d3e4f3ac70954411",
        ),
        "legacy-source-inventory-policy": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-inventory-policy-v1.schema.json",
            "resources/legacy-knowledge/legacy-source-inventory-policy-v1.schema.json",
            "1.0",
            "sha256:a48a917eeeb5460404c58f8ca12bdf6bcf0b70a15cbec88fa7398442bd79c742",
        ),
        "legacy-source-inventory-v2": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-inventory-v2.schema.json",
            "resources/legacy-knowledge/legacy-source-inventory-v2.schema.json",
            "2.0",
            "sha256:ecb02a261d523e640cda1d11118b988c1d5038e020429e959856eb08c65979e7",
        ),
        "legacy-source-relation-manifest": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-relation-manifest-v1.schema.json",
            "resources/legacy-knowledge/legacy-source-relation-manifest-v1.schema.json",
            "1.0",
            "sha256:0f4c5b0e67243e5b6686d1d7bff8871a0f31f895a3b8e8ecfd888294a8605c26",
        ),
        "legacy-source-rights-review": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-rights-review-v1.schema.json",
            "resources/legacy-knowledge/legacy-source-rights-review-v1.schema.json",
            "1.0",
            "sha256:0ab0b051ca3bb4830fbc0d8c35af38bd809e617e6edc3e270e8103e23487c7c7",
        ),
        "legacy-source-rights-review-v2": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-rights-review-v2.schema.json",
            "resources/legacy-knowledge/legacy-source-rights-review-v2.schema.json",
            "2.0",
            "sha256:de8a98565ffb8b6d326cd716ff8245778a0ea11702838bf6dd5475b7fecef3f5",
        ),
        "legacy-source-selection": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-selection-v1.schema.json",
            "resources/legacy-knowledge/legacy-source-selection-v1.schema.json",
            "1.0",
            "sha256:89acd96ec4f08ec7aa11da34370db02666fdccb289e0574b5c21065f43940111",
        ),
        "legacy-source-selection-v2": CatalogSchemaResource(
            "schemas/legacy-knowledge/legacy-source-selection-v2.schema.json",
            "resources/legacy-knowledge/legacy-source-selection-v2.schema.json",
            "2.0",
            "sha256:0c25bfa3c8732f85306b7077199e0f222aab65203c468a8ecb813f6092407775",
        ),
        "pdf-page-range-materialization-manifest": CatalogSchemaResource(
            "schemas/legacy-knowledge/pdf-page-range-materialization-manifest-v1.schema.json",
            "resources/legacy-knowledge/pdf-page-range-materialization-manifest-v1.schema.json",
            "1.0",
            "sha256:08bf76c009dadebce705bf667cee8364a23b378ee57427aa754fdb968876d6aa",
        ),
        "textbook-analysis-bundle-manifest": CatalogSchemaResource(
            "schemas/legacy-knowledge/textbook-analysis-bundle-manifest-v1.schema.json",
            "resources/legacy-knowledge/textbook-analysis-bundle-manifest-v1.schema.json",
            "1.0",
            "sha256:9c53d4f99b37d229899f367351bb50433d1bb67a4eb79c9a0c50706cabad0133",
        ),
        "textbook-analysis-bundle-manifest-v2": CatalogSchemaResource(
            "schemas/legacy-knowledge/textbook-analysis-bundle-manifest-v2.schema.json",
            "resources/legacy-knowledge/textbook-analysis-bundle-manifest-v2.schema.json",
            "2.0",
            "sha256:250d76be4267a1dbf92884811af7b6e616bd4978a0b2c2fbd593c92e4f1e541a",
        ),
        "item-origin-types": CatalogSchemaResource(
            "schemas/item-origin/item-origin-types-v1.schema.json",
            "resources/item-origin/item-origin-types-v1.schema.json",
            "1.0",
            "sha256:51f25418d08cbc2c26848a6db129fee3e7b88e19dc9228ee149cfea05d040b0c",
        ),
        "organization-revision": CatalogSchemaResource(
            "schemas/item-origin/organization-revision-v1.schema.json",
            "resources/item-origin/organization-revision-v1.schema.json",
            "1.0",
            "sha256:62cabab12bac346efef23c352c8eaeb95e0ca012682e802f8a43e83d15178a8b",
        ),
        "assessment-occurrence-revision": CatalogSchemaResource(
            "schemas/item-origin/assessment-occurrence-revision-v1.schema.json",
            "resources/item-origin/assessment-occurrence-revision-v1.schema.json",
            "1.0",
            "sha256:0ae2cdc2ddce804dbdec22a175847061ed096be561f07a5ffda0ac0167e1f722",
        ),
        "assessment-occurrence-revision-v2": CatalogSchemaResource(
            "schemas/item-origin/assessment-occurrence-revision-v2.schema.json",
            "resources/item-origin/assessment-occurrence-revision-v2.schema.json",
            "2.0",
            "sha256:169ed9def9fa8500abee2b23a99824bcb00cffe79ad3420294d3af5480dadb4d",
        ),
        "item-origin-profile": CatalogSchemaResource(
            "schemas/item-origin/item-origin-profile-v1.schema.json",
            "resources/item-origin/item-origin-profile-v1.schema.json",
            "1.0",
            "sha256:38059059f8b2d95854ac14c969a2661d83dea3de9529e282386a3faaff2dd9e6",
        ),
        "legacy-assessment-types": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-assessment-types-v1.schema.json",
            "resources/legacy-assessment/legacy-assessment-types-v1.schema.json",
            "1.0",
            "sha256:6bfa999200ba29d50a7da4aa1daecabe7bedd0c0adcb7b48beac0bb8b5c963b5",
        ),
        "assessment-source-bundle-proposal": CatalogSchemaResource(
            "schemas/legacy-assessment/assessment-source-bundle-proposal-v1.schema.json",
            "resources/legacy-assessment/assessment-source-bundle-proposal-v1.schema.json",
            "1.0",
            "sha256:84308332c21aeef93ffec4e17c7ffb23dbd41634bf0357d632aa1a18311825e6",
        ),
        "assessment-source-bundle": CatalogSchemaResource(
            "schemas/legacy-assessment/assessment-source-bundle-v1.schema.json",
            "resources/legacy-assessment/assessment-source-bundle-v1.schema.json",
            "1.0",
            "sha256:9fc91febb16de433b077ba61fd6f52015e7ff5dcac9cd85b5a08fcc89bab5592",
        ),
        "assessment-layout-observation": CatalogSchemaResource(
            "schemas/legacy-assessment/assessment-layout-observation-v1.schema.json",
            "resources/legacy-assessment/assessment-layout-observation-v1.schema.json",
            "1.0",
            "sha256:ce10b60ff6ca4e94191ac9d23a512af94f364df82e713c171433b038ba51396c",
        ),
        "legacy-item-extraction-request": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-extraction-request-v1.schema.json",
            "resources/legacy-assessment/legacy-item-extraction-request-v1.schema.json",
            "1.0",
            "sha256:c7345e533aa51b0cf6dece535d89b4848a5b6452fc29b2f31ec96cd77b0c4bf0",
        ),
        "legacy-item-extraction-batch": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-extraction-batch-v1.schema.json",
            "resources/legacy-assessment/legacy-item-extraction-batch-v1.schema.json",
            "1.0",
            "sha256:f3507d450aa77c8f90d8d500de185b9091e92ae556d1f3b4b075c13f75245180",
        ),
        "science-assessment-web-acquisition": CatalogSchemaResource(
            "schemas/legacy-assessment/science-assessment-web-acquisition-v1.schema.json",
            "resources/legacy-assessment/science-assessment-web-acquisition-v1.schema.json",
            "1.0",
            "sha256:28493d454739761c352c3459c3a09adc4f1786b63e6e72eb3d5b5b0a89ddeec5",
        ),
        "science-assessment-metadata-resolution": CatalogSchemaResource(
            ("schemas/legacy-assessment/science-assessment-metadata-resolution-v1.schema.json"),
            ("resources/legacy-assessment/science-assessment-metadata-resolution-v1.schema.json"),
            "1.0",
            "sha256:71cbe3b3233d09be184568a6468fc72dcd76922ac152445b4cbdd0ff9768e4e4",
        ),
        "science-assessment-web-corpus-plan": CatalogSchemaResource(
            "schemas/legacy-assessment/science-assessment-web-corpus-plan-v1.schema.json",
            "resources/legacy-assessment/science-assessment-web-corpus-plan-v1.schema.json",
            "1.0",
            "sha256:2ad0dc68ec23e27d7bab4f4b097370b6bfe1c35c4c8539e34213a8f100b77e18",
        ),
        "science-assessment-web-corpus-manifest": CatalogSchemaResource(
            "schemas/legacy-assessment/science-assessment-web-corpus-manifest-v1.schema.json",
            "resources/legacy-assessment/science-assessment-web-corpus-manifest-v1.schema.json",
            "1.0",
            "sha256:50bfa4ece78b249ff2fc2da7c187a97a116c6689710c05d5068f427abd98d54d",
        ),
        "science-assessment-web-corpus-manifest-v2": CatalogSchemaResource(
            ("schemas/legacy-assessment/science-assessment-web-corpus-manifest-v2.schema.json"),
            ("resources/legacy-assessment/science-assessment-web-corpus-manifest-v2.schema.json"),
            "2.0",
            "sha256:dd57a020106016a54a08712f065fb80231697abc9c0a03464117d227560dab64",
        ),
        "legacy-item-extraction-batch-v2": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-extraction-batch-v2.schema.json",
            "resources/legacy-assessment/legacy-item-extraction-batch-v2.schema.json",
            "1.1",
            "sha256:712855481c549fd52432282e92880cfd387fb9709f8123cc3a4b78756aafc500",
        ),
        "legacy-item-extraction-validation-recovery": CatalogSchemaResource(
            ("schemas/legacy-assessment/legacy-item-extraction-validation-recovery-v1.schema.json"),
            (
                "resources/legacy-assessment/"
                "legacy-item-extraction-validation-recovery-v1.schema.json"
            ),
            "1.0",
            "sha256:9cdbbc056f0919bc84e73040986d913c5ecbf664760c7ecc2f7a7398138a77f0",
        ),
        "legacy-extraction-result-identity-collisions": CatalogSchemaResource(
            (
                "schemas/legacy-assessment/"
                "legacy-extraction-result-identity-collisions-v1.schema.json"
            ),
            (
                "resources/legacy-assessment/"
                "legacy-extraction-result-identity-collisions-v1.schema.json"
            ),
            "1.0",
            "sha256:aa5434934b2c14e0517f7cf3bda65b58a691d28a5f672dcaab1778c798a2119b",
        ),
        "legacy-item-corpus-completion-command": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-corpus-completion-command-v1.schema.json",
            "resources/legacy-assessment/legacy-item-corpus-completion-command-v1.schema.json",
            "1.0",
            "sha256:44aa4e6b1c7a77d932de1806e34f783e014e427755aac99318fed7d1726c8169",
        ),
        "legacy-item-corpus-completion-command-v2": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-corpus-completion-command-v2.schema.json",
            "resources/legacy-assessment/legacy-item-corpus-completion-command-v2.schema.json",
            "1.1",
            "sha256:a1e6ac8f54119f68f7664098103a0356e6fbac1070c926af7d1551be712c05b1",
        ),
        "legacy-item-corpus-completion-receipt": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-corpus-completion-receipt-v1.schema.json",
            "resources/legacy-assessment/legacy-item-corpus-completion-receipt-v1.schema.json",
            "1.0",
            "sha256:9851152632eccb1b3176616e24284e6c066df752f1ede84c67ba31778b22e84a",
        ),
        "legacy-item-corpus-completion-receipt-v2": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-corpus-completion-receipt-v2.schema.json",
            "resources/legacy-assessment/legacy-item-corpus-completion-receipt-v2.schema.json",
            "1.1",
            "sha256:3ea010b251237a60c184548e9e6391d55a74707c262bc71c7898bc47260cbd68",
        ),
        "pdf-learning-completion": CatalogSchemaResource(
            "schemas/legacy-assessment/pdf-learning-completion-v1.schema.json",
            "resources/legacy-assessment/pdf-learning-completion-v1.schema.json",
            "1.0",
            "sha256:1652de61ff752ea8e21f79c819b16b214a8896b90bcde2a4d44cc0f5060e10a4",
        ),
        "pdf-learning-completion-v2": CatalogSchemaResource(
            "schemas/legacy-assessment/pdf-learning-completion-v2.schema.json",
            "resources/legacy-assessment/pdf-learning-completion-v2.schema.json",
            "1.1",
            "sha256:890281dfe762d3a643e39f573592cafd22dcf4687e8637aa638b64266122e6da",
        ),
        "pdf-learning-completion-v3": CatalogSchemaResource(
            "schemas/legacy-assessment/pdf-learning-completion-v3.schema.json",
            "resources/legacy-assessment/pdf-learning-completion-v3.schema.json",
            "1.2",
            "sha256:f2092ffff5c646ca06af87097d14033fee815d0d5d628f54bfb27115a03c3b0d",
        ),
        "pdf-learning-item-completion-shard": CatalogSchemaResource(
            "schemas/legacy-assessment/pdf-learning-item-completion-shard-v1.schema.json",
            "resources/legacy-assessment/pdf-learning-item-completion-shard-v1.schema.json",
            "1.0",
            "sha256:ad4b16e687343513ae47e38f85c5386ca58e786f3186c37bbb253381b1f25874",
        ),
        "legacy-item-extraction-receipt": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-extraction-receipt-v1.schema.json",
            "resources/legacy-assessment/legacy-item-extraction-receipt-v1.schema.json",
            "1.0",
            "sha256:0a4650e2c38fc31270db8ba5874643730da12f60f4715613528e128244d79b1a",
        ),
        "legacy-item-extraction-result": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-extraction-result-v1.schema.json",
            "resources/legacy-assessment/legacy-item-extraction-result-v1.schema.json",
            "1.0",
            "sha256:2c81a578eebdbfd450af0e386196a7d3892cb7083b061dce97f9b86c8d16b2e5",
        ),
        "legacy-item-media-pointer-compatibility-policy": CatalogSchemaResource(
            "schemas/legacy-assessment/"
            "legacy-item-media-pointer-compatibility-policy-v1.schema.json",
            "resources/legacy-assessment/"
            "legacy-item-media-pointer-compatibility-policy-v1.schema.json",
            "1.0",
            "sha256:96afd0d95efe77b9a4367977c5629c79d6598429c15cbea0418eee03be779c6f",
        ),
        "legacy-item-extraction-acceptance": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-extraction-acceptance-v1.schema.json",
            "resources/legacy-assessment/legacy-item-extraction-acceptance-v1.schema.json",
            "1.0",
            "sha256:cc998174aaccc487c8449f91c4156c8caaf23ec294d06fa905b39bad7d8a11a6",
        ),
        "legacy-item-promotion-request": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-promotion-request-v1.schema.json",
            "resources/legacy-assessment/legacy-item-promotion-request-v1.schema.json",
            "1.0",
            "sha256:d0273a9367abff2d2fa5ed5f7af6b4424521c97fb4a615c18156e6c584585fce",
        ),
        "legacy-item-editorial-compatibility-request": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-editorial-compatibility-request-v1.schema.json",
            "resources/legacy-assessment/legacy-item-editorial-compatibility-request-v1.schema.json",
            "1.0",
            "sha256:0d9809e4faf8b06f5c17d6db3d2ad54dfb505367d2346839ea69670141f57bea",
        ),
        "legacy-item-editorial-compatibility-policy": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-editorial-compatibility-policy-v1.schema.json",
            "resources/legacy-assessment/legacy-item-editorial-compatibility-policy-v1.schema.json",
            "1.0",
            "sha256:2c61e37fa9f2087ae52f552d7f40d6a36207680d111f6dd89b695c3128443a0d",
        ),
        "legacy-item-editorial-compatibility-result": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-editorial-compatibility-result-v1.schema.json",
            "resources/legacy-assessment/legacy-item-editorial-compatibility-result-v1.schema.json",
            "1.0",
            "sha256:5d64ac1e1d3210cb5541502794c5e9f1293a589a011cb7af744ba5fe53110260",
        ),
        "legacy-item-editorial-compatibility-proposal": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-editorial-compatibility-proposal-v1.schema.json",
            "resources/legacy-assessment/legacy-item-editorial-compatibility-proposal-v1.schema.json",
            "1.0",
            "sha256:f4fc79d5ce7986f06a84fd8246561aff0599da95b527ade592c15bebfd91055e",
        ),
        "legacy-item-corpus-coverage": CatalogSchemaResource(
            "schemas/legacy-assessment/legacy-item-corpus-coverage-v1.schema.json",
            "resources/legacy-assessment/legacy-item-corpus-coverage-v1.schema.json",
            "1.0",
            "sha256:b739132cabd2c2cafb246942e5b6d8fe05e6195aefdc09594182555869004021",
        ),
        "product-usage-graph-projection": CatalogSchemaResource(
            "schemas/legacy-usage/product-usage-graph-projection-v1.schema.json",
            "resources/legacy-usage/product-usage-graph-projection-v1.schema.json",
            "1.0",
            "sha256:ac5a3d66d83769a523e2dd8331c9562650a04de3e2368a3f9d91968fa8076820",
        ),
        "uncertainties": CatalogSchemaResource(
            "schemas/content-intake/uncertainties-v1.schema.json",
            "resources/content-intake/uncertainties-v1.schema.json",
            "1.0",
            "sha256:6cbe845ff766076ce64d76c7c9483f164a454fac92f8e5ba6dc374c89d79bebf",
        ),
        "human-decision": CatalogSchemaResource(
            "schemas/content-intake/human-decision-v1.schema.json",
            "resources/content-intake/human-decision-v1.schema.json",
            "1.0",
            "sha256:7d8c6f988229f0f6036d586716b228f1c1082ead7bccf02dc2ba66d25f2f8f26",
        ),
        "content-pack": CatalogSchemaResource(
            "schemas/content-pack/content-pack-v1.schema.json",
            "resources/content-pack/content-pack-v1.schema.json",
            "1.0",
            "sha256:8d121d187885a9c1c2b588493d9d7337856614db6d5011306d63b16a9219fb8b",
        ),
        "content-pack-v2": CatalogSchemaResource(
            "schemas/content-pack/content-pack-v2.schema.json",
            "resources/content-pack/content-pack-v2.schema.json",
            "1.1",
            "sha256:c1d2576b5cf8e52e4590dedb2f8950d8c1bf62450062d2ef7a9f7b0e3a7e51d3",
        ),
        "integrated-science-editorial-outline": CatalogSchemaResource(
            "schemas/curriculum/integrated-science-editorial-outline-v1.schema.json",
            "resources/curriculum/integrated-science-editorial-outline-v1.schema.json",
            "1.0",
            "sha256:6b3e0bff6435827b322337f5c8a48e920c3fffc149e4e047e71374ededb28745",
        ),
        "past-exam-notion-unit-review": CatalogSchemaResource(
            "schemas/curriculum/past-exam-notion-unit-review-v1.schema.json",
            "resources/curriculum/past-exam-notion-unit-review-v1.schema.json",
            "1.0",
            "sha256:d1a94427d9a2c829cfd3da4bf67f9d87421ca78fe536be3267569fd4e68e4e94",
        ),
        "eom-guidance-markdown-control": CatalogSchemaResource(
            "schemas/guidance/eom-guidance-markdown-control-v1.schema.json",
            "resources/guidance/eom-guidance-markdown-control-v1.schema.json",
            "1.0",
            "sha256:9d34f2c8ff6c5c6d7f58593d0c25ac0b47584efb7cc735151498d2284d1725ac",
        ),
        "educational-document-types": CatalogSchemaResource(
            "schemas/educational-document/educational-document-types-v1.schema.json",
            "resources/educational-document/educational-document-types-v1.schema.json",
            "1.0",
            "sha256:395fe3dcbbc300678d4e251fb92cb8c437a59dad2d8f80fdfeda7f54f12c9cb5",
        ),
        "educational-document-rights-attestation": CatalogSchemaResource(
            "schemas/educational-document/educational-document-rights-attestation-v1.schema.json",
            "resources/educational-document/educational-document-rights-attestation-v1.schema.json",
            "1.0",
            "sha256:70a7620748a7547fbc8270b35113cdcd1b997e3bbc2a33a46cea143aa6f8e65c",
        ),
        "educational-document-registration-request": CatalogSchemaResource(
            "schemas/educational-document/educational-document-registration-request-v1.schema.json",
            "resources/educational-document/educational-document-registration-request-v1.schema.json",
            "1.0",
            "sha256:f32c5164ab16fd770d2381e4c031f535850608070fa548f7f9ef9eb9cd09ce2d",
        ),
        "educational-document-registration-request-v2": CatalogSchemaResource(
            "schemas/educational-document/educational-document-registration-request-v2.schema.json",
            "resources/educational-document/educational-document-registration-request-v2.schema.json",
            "2.0",
            "sha256:95daf98c15ab2cdb4157c81bbd80471a8593f67b199d0f153a9c47f13448a367",
        ),
        "educational-document-revision-manifest": CatalogSchemaResource(
            "schemas/educational-document/educational-document-revision-manifest-v1.schema.json",
            "resources/educational-document/educational-document-revision-manifest-v1.schema.json",
            "1.0",
            "sha256:cd63c557b4166984500e1ad5fb3c0d2ec9fb6f4b6b5bdc17e1999d4db2d807a0",
        ),
        "educational-document-revision-manifest-v2": CatalogSchemaResource(
            "schemas/educational-document/educational-document-revision-manifest-v2.schema.json",
            "resources/educational-document/educational-document-revision-manifest-v2.schema.json",
            "2.0",
            "sha256:8eedef05745b406e91fe6394b29e1314d26293a084c46d7412da0d0b54062eb2",
        ),
        "educational-document-registration-receipt": CatalogSchemaResource(
            "schemas/educational-document/educational-document-registration-receipt-v1.schema.json",
            "resources/educational-document/educational-document-registration-receipt-v1.schema.json",
            "1.0",
            "sha256:8f4d0c05c27a7b79a51206fac4dc904cc7c5db186d25ef98bea32aec53e845f5",
        ),
        "educational-document-registration-receipt-v2": CatalogSchemaResource(
            "schemas/educational-document/educational-document-registration-receipt-v2.schema.json",
            "resources/educational-document/educational-document-registration-receipt-v2.schema.json",
            "2.0",
            "sha256:eb6e5e853d967e58f325217d80d8d5828dfe287c9c17539a973230004b4d5d85",
        ),
        "content-pack-profile": CatalogSchemaResource(
            "schemas/content-pack/profile-v1.schema.json",
            "resources/content-pack/profile-v1.schema.json",
            "1.0",
            "sha256:d8af117b56737b3e9355284665be0d4775f39f6a9230974255c540725f44fcfb",
        ),
        "prompt-envelope": CatalogSchemaResource(
            "schemas/content-pack/prompt-envelope-v1.schema.json",
            "resources/content-pack/prompt-envelope-v1.schema.json",
            "1.0",
            "sha256:ac60d0750780f5b13149e40163823f39773376322bf4f7b7173bb2c9282210dc",
        ),
        "item-revision-manifest": CatalogSchemaResource(
            "schemas/item-registry/item-revision-manifest-v1.schema.json",
            "resources/item-registry/item-revision-manifest-v1.schema.json",
            "1.0",
            "sha256:9c6be99f5331d72fa43d3112f37bda45c0337829d44e8f91a05e145030a2c399",
        ),
        "item-revision-manifest-v2": CatalogSchemaResource(
            "schemas/item-registry/item-revision-manifest-v2.schema.json",
            "resources/item-registry/item-revision-manifest-v2.schema.json",
            "2.0",
            "sha256:b37d4683eced80a8bcb0eef8c669c991fdb556882dbf120a8c0fdab278b86c3e",
        ),
        "item-revision-approval-receipt": CatalogSchemaResource(
            "schemas/item-registry/item-revision-approval-receipt-v1.schema.json",
            "resources/item-registry/item-revision-approval-receipt-v1.schema.json",
            "1.0",
            "sha256:f388cca728cf7df1b6d0b74f258a49870b99c7e6fb45ef840ed015dbd652ba0c",
        ),
        "item-revision-hwpx-eligibility": CatalogSchemaResource(
            "schemas/item-registry/item-revision-hwpx-eligibility-v1.schema.json",
            "resources/item-registry/item-revision-hwpx-eligibility-v1.schema.json",
            "1.0",
            "sha256:bcbe2f90b8b5012d1c60ebe04cf35e956d417d832f7328e26c83426ca8cefda2",
        ),
        "assessment-item-content": CatalogSchemaResource(
            "schemas/item-registry/assessment-item-content-v1.schema.json",
            "resources/item-registry/assessment-item-content-v1.schema.json",
            "1.0",
            "sha256:ca0d360c209d26cce7e9283d42509204ccd8e50f519a85be871a2bbfc625a4bd",
        ),
        "assessment-item-content-v1_1": CatalogSchemaResource(
            "schemas/item-registry/assessment-item-content-v1_1.schema.json",
            "resources/item-registry/assessment-item-content-v1_1.schema.json",
            "1.1",
            "sha256:f16b16f2673178ce944f776a68e42de3fe4262ccebcdb3348939cb993e5236a1",
        ),
        "assessment-item-content-v2": CatalogSchemaResource(
            "schemas/item-registry/assessment-item-content-v2.schema.json",
            "resources/item-registry/assessment-item-content-v2.schema.json",
            "2.0",
            "sha256:2136413f5059905be0c066c8fd657cbfc5238ba47e36ac3502be669ae130b9a8",
        ),
        "assessment-item-content-v3": CatalogSchemaResource(
            "schemas/item-registry/assessment-item-content-v3.schema.json",
            "resources/item-registry/assessment-item-content-v3.schema.json",
            "3.0",
            "sha256:3e9eada3374173119a74ddc7da1b21b6cf30d688d9a561c424120e77801a3596",
        ),
        "catalog-application-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v1.schema.json",
            "resources/catalog-application/catalog-application-request-v1.schema.json",
            "1.0",
            "sha256:ab395b09afc99bbee7a25b0c15d9f8f63eb22b73b2a5e62586f0f8d80f8d3855",
        ),
        "catalog-application-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v1.schema.json",
            "resources/catalog-application/catalog-application-response-v1.schema.json",
            "1.0",
            "sha256:ad549c7b25c1e620e7cf54fa46cb4891f322d69f65bd5c5104bf9e50f4582ff8",
        ),
        "catalog-application-request-v2": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v2.schema.json",
            "resources/catalog-application/catalog-application-request-v2.schema.json",
            "2.0",
            "sha256:316ca9bbeed50fb84f97cadb9be23cc62e528f43a39473afad4899f7fc75a250",
        ),
        "catalog-application-response-v2": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v2.schema.json",
            "resources/catalog-application/catalog-application-response-v2.schema.json",
            "2.0",
            "sha256:209edc85877d14d1b4b8ae99ac6b33b479761e9ed0cb89890b2ec6baf3f70c7f",
        ),
        "catalog-application-request-v3": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v3.schema.json",
            "resources/catalog-application/catalog-application-request-v3.schema.json",
            "3.0",
            "sha256:f94dcef9b685d830cfe4518ef1f7937e2e1cc14877cdea1c2b3a18064f049494",
        ),
        "catalog-application-response-v3": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v3.schema.json",
            "resources/catalog-application/catalog-application-response-v3.schema.json",
            "3.0",
            "sha256:197bdc748aeeee9835e37ce49f6ca350f4c261af12f664e5d7b2ed5749dc40ea",
        ),
        "catalog-application-request-v4": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v4.schema.json",
            "resources/catalog-application/catalog-application-request-v4.schema.json",
            "4.0",
            "sha256:a8296f2cb3bc9a03365087d282d14c989248635fa72832bce387a3e719274c76",
        ),
        "catalog-application-response-v4": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v4.schema.json",
            "resources/catalog-application/catalog-application-response-v4.schema.json",
            "4.0",
            "sha256:41d5d126c0759538861f493010567fef87e4468c925c0892592567bebf5a9c30",
        ),
        "catalog-application-response-v5": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v5.schema.json",
            "resources/catalog-application/catalog-application-response-v5.schema.json",
            "5.0",
            "sha256:1155fa976a1dc1913cbd51c97084bb17824211fe9ecd32c65e5d6f74ceec16a9",
        ),
        "catalog-application-response-v6": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v6.schema.json",
            "resources/catalog-application/catalog-application-response-v6.schema.json",
            "6.0",
            "sha256:cc85a5642643693717b63c952061ad90e7a6b681c1c1e2940c447679c1a69dab",
        ),
        "catalog-application-request-v5": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v5.schema.json",
            "resources/catalog-application/catalog-application-request-v5.schema.json",
            "5.0",
            "sha256:614599a6e49e160c2090be55b8039811bd610776c6a7d485fccc2a447d8503e2",
        ),
        "catalog-application-request-v6": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v6.schema.json",
            "resources/catalog-application/catalog-application-request-v6.schema.json",
            "6.0",
            "sha256:24e7f04eadb60f631f61be10ef5a492ae80387191205ea7cbb4d91daf9505e9d",
        ),
        "catalog-application-request-v7": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v7.schema.json",
            "resources/catalog-application/catalog-application-request-v7.schema.json",
            "7.0",
            "sha256:3015df5c9edb1fbf47cc36e039cbab692ad08175e87ad1a9a58ebf89fbfa3a37",
        ),
        "catalog-application-request-v8": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v8.schema.json",
            "resources/catalog-application/catalog-application-request-v8.schema.json",
            "8.0",
            "sha256:eb2466090929b29bf4f24d1a6ab3d00652ffef4ff69657416c8331e1f2295aa5",
        ),
        "catalog-application-request-v9": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v9.schema.json",
            "resources/catalog-application/catalog-application-request-v9.schema.json",
            "9.0",
            "sha256:cc94fe85f5f508771dfc930f580516664e70038921d69c18022d778c263785a7",
        ),
        "catalog-application-request-v10": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v10.schema.json",
            "resources/catalog-application/catalog-application-request-v10.schema.json",
            "10.0",
            "sha256:fc89d31db0aa51d97c991187b5553f82954b497d5cbebc8edc54b908b1484366",
        ),
        "catalog-application-request-v11": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v11.schema.json",
            "resources/catalog-application/catalog-application-request-v11.schema.json",
            "11.0",
            "sha256:a832103de53ed2a258ea0e016677495d4818ed2c763dcb191153512f6350c5b4",
        ),
        "catalog-application-request-v12": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v12.schema.json",
            "resources/catalog-application/catalog-application-request-v12.schema.json",
            "12.0",
            "sha256:1fa2c37672bfadfa1947b4a19634726d2550d3d8c4c3a3cc614a6070e105a243",
        ),
        "catalog-application-request-v13": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v13.schema.json",
            "resources/catalog-application/catalog-application-request-v13.schema.json",
            "13.0",
            "sha256:331b531c6ef3ba721f95946f7a1c25f1b58f7963a8aa9053154f7df72b29d082",
        ),
        "catalog-application-request-v14": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v14.schema.json",
            "resources/catalog-application/catalog-application-request-v14.schema.json",
            "14.0",
            "sha256:4146339d31147505a4795c8f720469846e1c5f175617d38d4ac1722d464003d2",
        ),
        "catalog-application-request-v15": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v15.schema.json",
            "resources/catalog-application/catalog-application-request-v15.schema.json",
            "15.0",
            "sha256:f6f6a6ea8404fe9b54687e515a32adb1ab1ae24be1082542ad9dd9213f85fa2b",
        ),
        "catalog-application-request-v16": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v16.schema.json",
            "resources/catalog-application/catalog-application-request-v16.schema.json",
            "16.0",
            "sha256:90c849ae999dfa367d6cb725e7aa58a3670beb255400da9f281a41609bba59de",
        ),
        "catalog-application-request-v17": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v17.schema.json",
            "resources/catalog-application/catalog-application-request-v17.schema.json",
            "17.0",
            "sha256:f7876161668b985d4929a231eec8337a666a1fd9816dba903139ba45bd18306a",
        ),
        "catalog-application-request-v18": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v18.schema.json",
            "resources/catalog-application/catalog-application-request-v18.schema.json",
            "18.0",
            "sha256:a42dc7754170545ae4f7d34d950204ce0ecb1262bc72dab52017cb17de312554",
        ),
        "catalog-application-request-v19": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v19.schema.json",
            "resources/catalog-application/catalog-application-request-v19.schema.json",
            "19.0",
            "sha256:1dc59dcae45f521dd7c39e2d7e5ebbdbfe89580e9c2173abf5e98cae9ad7610b",
        ),
        "catalog-application-request-v20": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-request-v20.schema.json",
            "resources/catalog-application/catalog-application-request-v20.schema.json",
            "20.0",
            "sha256:17647b71b7daab20612c78d35b8839cce15693ce5e66d273277ac58ba80004da",
        ),
        "catalog-application-response-v7": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v7.schema.json",
            "resources/catalog-application/catalog-application-response-v7.schema.json",
            "7.0",
            "sha256:786bb14244347078fbd4b1a610cadfa72df33a0eb5f5d9ccbc7ce554d570e5d5",
        ),
        "catalog-application-response-v8": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v8.schema.json",
            "resources/catalog-application/catalog-application-response-v8.schema.json",
            "8.0",
            "sha256:1b4918df65852a378301b886ea4e5e53e515fd2caae5ea165b73e709ecc95aae",
        ),
        "catalog-application-response-v9": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v9.schema.json",
            "resources/catalog-application/catalog-application-response-v9.schema.json",
            "9.0",
            "sha256:a603c5023b3343faa66723e8c88736a6ea6515427cedb9747ba089a4f40519ea",
        ),
        "catalog-application-response-v10": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v10.schema.json",
            "resources/catalog-application/catalog-application-response-v10.schema.json",
            "10.0",
            "sha256:d24f2d2ca3fb3fd593f087c3658d17be45d00863df94ff8b6ada867ba0d92308",
        ),
        "catalog-application-response-v11": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v11.schema.json",
            "resources/catalog-application/catalog-application-response-v11.schema.json",
            "11.0",
            "sha256:19f0d075aadbe36cb8e32ed6d98216340e944c02dd27c003e4abb13c0478c5e7",
        ),
        "catalog-application-response-v12": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v12.schema.json",
            "resources/catalog-application/catalog-application-response-v12.schema.json",
            "12.0",
            "sha256:81d158d1f74da6ca3150c2d44a4cb91eb9785575a3d508688df6c537ad93d800",
        ),
        "catalog-application-response-v19": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v19.schema.json",
            "resources/catalog-application/catalog-application-response-v19.schema.json",
            "19.0",
            "sha256:0139914dea3ac2e5f909c97650bd15b0aad6fbebd8fbe161b1a3fa2564ed26e3",
        ),
        "catalog-application-response-v13": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v13.schema.json",
            "resources/catalog-application/catalog-application-response-v13.schema.json",
            "13.0",
            "sha256:691f8828f01a909581aa4a4a73357e6b364d4539a4a7363e338e914970eaa5ae",
        ),
        "catalog-application-response-v14": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v14.schema.json",
            "resources/catalog-application/catalog-application-response-v14.schema.json",
            "14.0",
            "sha256:a49f11043ce4991c0ef1498f51037a5d16d7e9cf68b8439f4e471a8fc0c3339d",
        ),
        "catalog-application-response-v15": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v15.schema.json",
            "resources/catalog-application/catalog-application-response-v15.schema.json",
            "15.0",
            "sha256:31ff01702ac930245a96972585e3c46b8ecb77192e4051ec116ab7c92cda7dc0",
        ),
        "catalog-application-response-v16": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v16.schema.json",
            "resources/catalog-application/catalog-application-response-v16.schema.json",
            "16.0",
            "sha256:3749d78f9b1f0804cc8454ed6e1aac628fbf5eaceb49f865b1690f9b1c587b41",
        ),
        "catalog-application-response-v17": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v17.schema.json",
            "resources/catalog-application/catalog-application-response-v17.schema.json",
            "17.0",
            "sha256:bb60cc10fecdaca25cadd91b9c878fc3f1cf07a043c5f20d01c9a0a41c1811ac",
        ),
        "catalog-application-response-v18": CatalogSchemaResource(
            "schemas/catalog-application/catalog-application-response-v18.schema.json",
            "resources/catalog-application/catalog-application-response-v18.schema.json",
            "18.0",
            "sha256:b4290c8a0942035246179d5d828d51724069f1843ee223e7cc837f42811f9fe5",
        ),
        "catalog-item-media-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-item-media-request-v1.schema.json",
            "resources/catalog-application/catalog-item-media-request-v1.schema.json",
            "1.0",
            "sha256:4e69c87208e641917fb6ce4655219767fce33ec9b32261d076b48c151f352385",
        ),
        "catalog-external-item-document-media-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-external-item-document-media-request-v1.schema.json",
            "resources/catalog-application/catalog-external-item-document-media-request-v1.schema.json",
            "1.0",
            "sha256:3fd2e44e9f9a7feea4c01e9bc14c85d17b60a4ceb6f2bb0fa5e0609eebef989d",
        ),
        "catalog-external-item-document-media-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-external-item-document-media-response-v1.schema.json",
            "resources/catalog-application/catalog-external-item-document-media-response-v1.schema.json",
            "1.0",
            "sha256:846538cb42ba3888a161be1f09fa02eb4f93f984467edc126cf7b0aee14fa559",
        ),
        "catalog-external-item-preview-media-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-external-item-preview-media-request-v1.schema.json",
            "resources/catalog-application/catalog-external-item-preview-media-request-v1.schema.json",
            "1.0",
            "sha256:39fb8bd634fb011686171ed0c7c9f48bbef1bea450dec3292bbbcae532cd632b",
        ),
        "catalog-external-item-preview-media-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-external-item-preview-media-response-v1.schema.json",
            "resources/catalog-application/catalog-external-item-preview-media-response-v1.schema.json",
            "1.0",
            "sha256:dd66e921aa6e470bdf28a47871e29df1f7c62ce4c0b7f0db74bc142ffc47094c",
        ),
        "catalog-external-item-preview-prepare-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-external-item-preview-prepare-request-v1.schema.json",
            "resources/catalog-application/catalog-external-item-preview-prepare-request-v1.schema.json",
            "1.0",
            "sha256:46318456f965c723368c4ff72fd4d6b2881bd8582f8beae7103b43b5477b1a29",
        ),
        "catalog-external-item-preview-prepare-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-external-item-preview-prepare-response-v1.schema.json",
            "resources/catalog-application/catalog-external-item-preview-prepare-response-v1.schema.json",
            "1.0",
            "sha256:2d0b66f27b9f55c796edacf0f9520b355c4be3a863dcb76c9a4f3174c006545a",
        ),
        "catalog-item-media-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-item-media-response-v1.schema.json",
            "resources/catalog-application/catalog-item-media-response-v1.schema.json",
            "1.0",
            "sha256:e40e2f407ca6a124ed091dbc8e7b06e4eee78783d5855b6e8c17e24294f9928f",
        ),
        "catalog-item-component-media-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-item-component-media-request-v1.schema.json",
            "resources/catalog-application/catalog-item-component-media-request-v1.schema.json",
            "1.0",
            "sha256:7f9e937b19ef14231094d57d984bea2f8a33cf7eef6010e69598b64638752ca4",
        ),
        "catalog-item-component-media-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-item-component-media-response-v1.schema.json",
            "resources/catalog-application/catalog-item-component-media-response-v1.schema.json",
            "1.0",
            "sha256:5d350c7808c93066c361193c9bf1badbbc798b8e3401a5087c4f400d5f4751b8",
        ),
        "catalog-assessment-page-list-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-assessment-page-list-request-v1.schema.json",
            "resources/catalog-application/catalog-assessment-page-list-request-v1.schema.json",
            "1.0",
            "sha256:a2bd18c2ae6a3280e1d66ada150ed664b04d5583b6569401b11cc2b589abec8d",
        ),
        "catalog-assessment-page-list-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-assessment-page-list-response-v1.schema.json",
            "resources/catalog-application/catalog-assessment-page-list-response-v1.schema.json",
            "1.0",
            "sha256:2ec9dfb16b22b028f68b2778d08b2697abe2b9701a428de21a3bbbf806f7c3a1",
        ),
        "catalog-assessment-page-media-request": CatalogSchemaResource(
            "schemas/catalog-application/catalog-assessment-page-media-request-v1.schema.json",
            "resources/catalog-application/catalog-assessment-page-media-request-v1.schema.json",
            "1.0",
            "sha256:ab72da0aa488478e7e918053ec0771e3e1c006acee2c4489604970e744f1d536",
        ),
        "catalog-assessment-page-media-response": CatalogSchemaResource(
            "schemas/catalog-application/catalog-assessment-page-media-response-v1.schema.json",
            "resources/catalog-application/catalog-assessment-page-media-response-v1.schema.json",
            "1.0",
            "sha256:6a1e60af2d8d5fca8ff0c58014bfed2cb1121fb4e2346068f4db30f8f59b3021",
        ),
        "pdf-document-review-page-media-request": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "pdf-document-review-page-media-request-v1.schema.json"
            ),
            ("resources/catalog-application/pdf-document-review-page-media-request-v1.schema.json"),
            "1.0",
            "sha256:a3397524644b13fd0271c86bb7acb51a60570a260363d051ff4732390a5bc051",
        ),
        "pdf-document-review-page-media-response": CatalogSchemaResource(
            (
                "schemas/catalog/catalog-application/"
                "pdf-document-review-page-media-response-v1.schema.json"
            ),
            (
                "resources/catalog-application/"
                "pdf-document-review-page-media-response-v1.schema.json"
            ),
            "1.0",
            "sha256:535e7f96436bc7da31d0070b292d8c4b2a4f0f29e6ebdec887095e42415f3a43",
        ),
        "knowledge-types": CatalogSchemaResource(
            "schemas/knowledge/knowledge-types-v1.schema.json",
            "resources/knowledge/knowledge-types-v1.schema.json",
            "1.0",
            "sha256:d1d0e842b75a263470ef7403f3117a3c23f52f3c5f5f181477f0f2b422312456",
        ),
        "knowledge-types-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-types-v2.schema.json",
            "resources/knowledge/knowledge-types-v2.schema.json",
            "2.0",
            "sha256:9a40420c613c3913dd35f5ada3072197a70362127fa033f5ad5ee7805b512a3c",
        ),
        "knowledge-analysis-request": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v1.schema.json",
            "resources/knowledge/knowledge-analysis-request-v1.schema.json",
            "1.0",
            "sha256:1e4b982fc6bd91448ce014e4b7160a5bfd5008b1985e7318e1e102e29b4ce233",
        ),
        "knowledge-analysis-result": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v1.schema.json",
            "resources/knowledge/knowledge-analysis-result-v1.schema.json",
            "1.0",
            "sha256:fc496fe1f9d8b663b33677e24cf0e2158b0f20bb815f69dfd9551a625820c3f3",
        ),
        "knowledge-analysis-types-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-types-v2.schema.json",
            "resources/knowledge/knowledge-analysis-types-v2.schema.json",
            "2.0",
            "sha256:74cf5efc429b70e0e500283a356da742a8c7beb50fccb1f1a46c07523599fa3f",
        ),
        "knowledge-analysis-request-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v2.schema.json",
            "resources/knowledge/knowledge-analysis-request-v2.schema.json",
            "2.0",
            "sha256:bf77196f281dc8c2c22e850e576a9137acb7bc1fea3681400f8855dc1f63414f",
        ),
        "knowledge-analysis-types-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-types-v3.schema.json",
            "resources/knowledge/knowledge-analysis-types-v3.schema.json",
            "3.0",
            "sha256:7270e1f7fa9154e5a5f00f4e48bea2d49399ea9570ed1d81a1fc566eecdcea76",
        ),
        "knowledge-analysis-types-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-types-v4.schema.json",
            "resources/knowledge/knowledge-analysis-types-v4.schema.json",
            "4.0",
            "sha256:02584fb9edb61c32a904c5ec5878f9f96ffe300f32796fab3cfe730ae531935f",
        ),
        "knowledge-analysis-types-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-types-v5.schema.json",
            "resources/knowledge/knowledge-analysis-types-v5.schema.json",
            "5.0",
            "sha256:6ebd7a574a8c202bf6994eee8a42965a18a65f23bce38da50ae7ae81084132bf",
        ),
        "knowledge-analysis-request-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v3.schema.json",
            "resources/knowledge/knowledge-analysis-request-v3.schema.json",
            "3.0",
            "sha256:314c70a742970aa8a586a034269d8bc262860bd478042c6c46ebfc86bc8780d8",
        ),
        "knowledge-analysis-request-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v4.schema.json",
            "resources/knowledge/knowledge-analysis-request-v4.schema.json",
            "4.0",
            "sha256:d519beeb77aaf2c12fe1c137dfe715619ece99a42c964944ccf6e8658c638c7f",
        ),
        "knowledge-analysis-request-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v5.schema.json",
            "resources/knowledge/knowledge-analysis-request-v5.schema.json",
            "5.0",
            "sha256:b5354e230d8c93061c6854ce8c74ab5b7fa289bb9c595f205c44f6edecdbbf70",
        ),
        "knowledge-analysis-request-v6": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v6.schema.json",
            "resources/knowledge/knowledge-analysis-request-v6.schema.json",
            "6.0",
            "sha256:8107f1e55d46901fb7ff6619872fbc5600b27c6e068cffb486155e627728e9d0",
        ),
        "knowledge-analysis-request-v7": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v7.schema.json",
            "resources/knowledge/knowledge-analysis-request-v7.schema.json",
            "7.0",
            "sha256:fbbdb51000a710c279fccfba990ac700d64993ccf538b4c7bc3739dcbefddcf7",
        ),
        "knowledge-analysis-request-v8": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v8.schema.json",
            "resources/knowledge/knowledge-analysis-request-v8.schema.json",
            "8.0",
            "sha256:21629d4417eced251d8596e9d87d94444cc3fe906b50644395c332faea6c50fc",
        ),
        "knowledge-analysis-request-v9": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v9.schema.json",
            "resources/knowledge/knowledge-analysis-request-v9.schema.json",
            "9.0",
            "sha256:0aa8708c9952d47bac35e3a7921a03deacff64688dc880258cac0595d9a4e56d",
        ),
        "knowledge-analysis-request-v10": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v10.schema.json",
            "resources/knowledge/knowledge-analysis-request-v10.schema.json",
            "10.0",
            "sha256:bd8c32b905729735b0513b699ef01661d3df719c403048c04ed5e658ea97b7fc",
        ),
        "knowledge-analysis-request-v11": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-request-v11.schema.json",
            "resources/knowledge/knowledge-analysis-request-v11.schema.json",
            "11.0",
            "sha256:c95d9ce1ef91cb147a321eb1bde6a5d2aee028d687c2074ee7264a1ef33c601f",
        ),
        "knowledge-analysis-proposal-receipt-v10": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v10.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v10.schema.json",
            "10.0",
            "sha256:f12529a7b2fb3ba07760556b033b8da6c093ecbc9d722f059be5fcc61f7037b5",
        ),
        "knowledge-analysis-result-v11": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v11.schema.json",
            "resources/knowledge/knowledge-analysis-result-v11.schema.json",
            "11.0",
            "sha256:1249ea0714298454b55d308c0727bff1836f4f6151608fd242850f3992800b89",
        ),
        "knowledge-analysis-solution-types-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-solution-types-v2.schema.json",
            "resources/knowledge/knowledge-analysis-solution-types-v2.schema.json",
            "2.0",
            "sha256:50ec3b57ea8a6f533c8061029fac421f7b8c1f3055694761847d0d6180c982e3",
        ),
        "knowledge-analysis-batch-request": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-batch-request-v1.schema.json",
            "resources/knowledge/knowledge-analysis-batch-request-v1.schema.json",
            "1.0",
            "sha256:6050ea59b635cb50e718e76dd92967ddb88f55dede0e67fed3b55376ec65ce7e",
        ),
        "knowledge-analysis-batch-request-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-batch-request-v2.schema.json",
            "resources/knowledge/knowledge-analysis-batch-request-v2.schema.json",
            "1.1",
            "sha256:f64c59baa793738cc09dcc264dd0cae0f9d6da702367af4437ef5be0417892dd",
        ),
        "knowledge-analysis-batch-request-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-batch-request-v3.schema.json",
            "resources/knowledge/knowledge-analysis-batch-request-v3.schema.json",
            "1.2",
            "sha256:d81bdd2cc14b6a8277ef80d7c64184861ba63a98cf6a75426de0a8f2726a13b4",
        ),
        "knowledge-analysis-batch-request-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-batch-request-v4.schema.json",
            "resources/knowledge/knowledge-analysis-batch-request-v4.schema.json",
            "1.3",
            "sha256:31d8eeba953cceff26fe6552fee6833c4424fa856efeb93561b1f2a9f52bf00f",
        ),
        "knowledge-analysis-worker-proposal": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v1.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v1.schema.json",
            "1.0",
            "sha256:18447391cb82171e32d1c95f4fd040a23bfdf21b0eaba56d2d48b97f92ad1c00",
        ),
        "knowledge-analysis-worker-proposal-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v2.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v2.schema.json",
            "2.0",
            "sha256:b2605e937e7431a7e0b5203f876c032fc5eb61f547fdf620a4a756b2715bf43e",
        ),
        "knowledge-analysis-worker-proposal-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v3.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v3.schema.json",
            "3.0",
            "sha256:48353e07147aa97aff2b27c503a9c626d640a70bf728d77f1d7e166e88b07cf3",
        ),
        "knowledge-analysis-worker-proposal-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v4.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v4.schema.json",
            "4.0",
            "sha256:1fd771c15c02d675bab6a8c73d7385814749633d02f12f7662c7cdd5f5851d79",
        ),
        "knowledge-analysis-worker-proposal-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v5.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v5.schema.json",
            "5.0",
            "sha256:3067ea18275478c07f8adb3792a7e99897252506379fd4f4ba0c9a05d9a9a878",
        ),
        "knowledge-analysis-worker-proposal-v6": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v6.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v6.schema.json",
            "6.0",
            "sha256:a5b0815acd211ce43d0be25ff886c8b2a7c39fa225916da034b8e7ad03b2f01c",
        ),
        "knowledge-analysis-worker-proposal-v7": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v7.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v7.schema.json",
            "7.0",
            "sha256:8be2932a12408c4f52e453ff4e40a1a4973a8776e3f39fb55189c4b67e5bad9b",
        ),
        "knowledge-analysis-worker-proposal-v8": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-worker-proposal-v8.schema.json",
            "resources/knowledge/knowledge-analysis-worker-proposal-v8.schema.json",
            "8.0",
            "sha256:cdae8e9e3f45bb7be7e21905efe84c20f6495d38a2a39f96dccf57c0364e953f",
        ),
        "knowledge-analysis-solution-types-v1": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-solution-types-v1.schema.json",
            "resources/knowledge/knowledge-analysis-solution-types-v1.schema.json",
            "1.0",
            "sha256:2c8f271a8ceeec22de0fb164edb6f475f70219b36cdc4d0101e84a0aa69ac3a1",
        ),
        "knowledge-analysis-solution-report-v1": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-solution-report-v1.schema.json",
            "resources/knowledge/knowledge-analysis-solution-report-v1.schema.json",
            "1.0",
            "sha256:f66a69b23f7f6cabaf15fa3fb6acf85e00665e3c5782cdd414ca5905cdacbf8e",
        ),
        "knowledge-assessment-page-image-observation-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-assessment-page-image-observation-v2.schema.json",
            "resources/knowledge/knowledge-assessment-page-image-observation-v2.schema.json",
            "2.0",
            "sha256:ace304a0acd7c864a97e8bc1be8e886732270b07b98a49c970e89449427bbc9c",
        ),
        "knowledge-analysis-proposed-node-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposed-node-v3.schema.json",
            "resources/knowledge/knowledge-analysis-proposed-node-v3.schema.json",
            "3.0",
            "sha256:e08650c9fc853f130814c778073db50d396d1a0239ce3638d18ba8bda30916b4",
        ),
        "knowledge-analysis-proposed-node-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposed-node-v4.schema.json",
            "resources/knowledge/knowledge-analysis-proposed-node-v4.schema.json",
            "4.0",
            "sha256:33a6ba163cce388671c85756b78d99234c6a92ec877711b4f3164e871779542c",
        ),
        "knowledge-analysis-proposed-edge-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposed-edge-v4.schema.json",
            "resources/knowledge/knowledge-analysis-proposed-edge-v4.schema.json",
            "4.0",
            "sha256:521582690b2098e3366453a630da52d9828be81220aed42556f78531a8e7fb4e",
        ),
        "knowledge-analysis-proposal-receipt": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v1.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v1.schema.json",
            "1.0",
            "sha256:9159e7ef26da33825052f6704d13b1ff80bb2c68afdbc0a9474fab19912e69a7",
        ),
        "knowledge-analysis-proposal-receipt-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v2.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v2.schema.json",
            "2.0",
            "sha256:5af94d49dc656f4833182cd554a4e1ae1faea795927253a5577572e54fc31c98",
        ),
        "knowledge-analysis-proposal-receipt-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v3.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v3.schema.json",
            "3.0",
            "sha256:36e361597b71170821e96cde9786349834048cc5606e1390e3ade08a7b70aac3",
        ),
        "knowledge-analysis-proposal-receipt-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v4.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v4.schema.json",
            "4.0",
            "sha256:e760b89bf97fcfa90c099b60b6bfa1c19628deaf950bd7a1a8dbaacdd055312d",
        ),
        "knowledge-analysis-proposal-receipt-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v5.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v5.schema.json",
            "5.0",
            "sha256:e9a57008f855db5425651bafa98347f9868f7941f56e706dac46b6cf69da754f",
        ),
        "knowledge-analysis-proposal-receipt-v6": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v6.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v6.schema.json",
            "6.0",
            "sha256:2e324fe040cb8c48e4549c56d654c6a690d40ae699fed7195460e9646037e30f",
        ),
        "knowledge-analysis-proposal-receipt-v7": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v7.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v7.schema.json",
            "7.0",
            "sha256:c2aa46be06de9a001d504d7a75750fe6b57a8c148be22211f1e34834aff3fadb",
        ),
        "knowledge-analysis-proposal-receipt-v8": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v8.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v8.schema.json",
            "8.0",
            "sha256:a8789f95a3472c5ab0ef3dc2e632bb4fee9832e1affab6472ef351736dde4810",
        ),
        "knowledge-analysis-proposal-receipt-v9": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-proposal-receipt-v9.schema.json",
            "resources/knowledge/knowledge-analysis-proposal-receipt-v9.schema.json",
            "9.0",
            "sha256:2ff63cbad5db4fe92980b02ca977ec961f3d3686012ccfcaa91a08008232b8cb",
        ),
        "knowledge-analysis-risk-policy": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-risk-policy-v1.schema.json",
            "resources/knowledge/knowledge-analysis-risk-policy-v1.schema.json",
            "1.0",
            "sha256:75fba0cfa467fc99622adcff4fbb8c140e38995c2dd8e669486d650587cb5fa0",
        ),
        "knowledge-analysis-review-decision": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-review-decision-v1.schema.json",
            "resources/knowledge/knowledge-analysis-review-decision-v1.schema.json",
            "1.0",
            "sha256:0344869edb7bade14c94f187ac4af25d0efa80efbbe10a96d9afeb4c13eba9cf",
        ),
        "knowledge-analysis-result-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v2.schema.json",
            "resources/knowledge/knowledge-analysis-result-v2.schema.json",
            "2.0",
            "sha256:e017752dc52ca32cb18d5e671525d1415c76ce19df023ac33fd3a43e811c3d48",
        ),
        "knowledge-analysis-result-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v3.schema.json",
            "resources/knowledge/knowledge-analysis-result-v3.schema.json",
            "3.0",
            "sha256:e32b715cfdded7e18631f0d4979a5a5125e450a3d13d238359d1231d24703f32",
        ),
        "knowledge-analysis-result-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v4.schema.json",
            "resources/knowledge/knowledge-analysis-result-v4.schema.json",
            "4.0",
            "sha256:6ed3f31a8ba5f1679c94fd93e6b3d8e68e5611b25d088933459455fda2c5ea50",
        ),
        "knowledge-analysis-result-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v5.schema.json",
            "resources/knowledge/knowledge-analysis-result-v5.schema.json",
            "5.0",
            "sha256:bebe839c267ebb7e82bec5c21059e27e3b96135b8e68815beb49b42377c7fb44",
        ),
        "knowledge-analysis-result-v6": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v6.schema.json",
            "resources/knowledge/knowledge-analysis-result-v6.schema.json",
            "6.0",
            "sha256:6d019621da271e3ed286e113b277346475b2a166afa103b2b6fe85bbf101d9c5",
        ),
        "knowledge-analysis-result-v7": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v7.schema.json",
            "resources/knowledge/knowledge-analysis-result-v7.schema.json",
            "7.0",
            "sha256:1725be6c3a9b01643f23df351c002a8816df839b7f6c61a4db8d7f4f0a426282",
        ),
        "knowledge-analysis-result-v8": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v8.schema.json",
            "resources/knowledge/knowledge-analysis-result-v8.schema.json",
            "8.0",
            "sha256:8067c3e1d4907e65aa54f75f82a23f74f227c9c7834d6767a70bd48c1fa1a9e8",
        ),
        "knowledge-analysis-result-v9": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v9.schema.json",
            "resources/knowledge/knowledge-analysis-result-v9.schema.json",
            "9.0",
            "sha256:f52f7a1d4c7ec742fda337be9a6ea671b3911af1f519b7a4913e9266d63904d6",
        ),
        "knowledge-analysis-result-v10": CatalogSchemaResource(
            "schemas/knowledge/knowledge-analysis-result-v10.schema.json",
            "resources/knowledge/knowledge-analysis-result-v10.schema.json",
            "10.0",
            "sha256:123028744f3f545a3a3b60869425bf242df33a77110726c459fc7f153b4b33bf",
        ),
        "knowledge-graph-snapshot-manifest": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v1.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v1.schema.json",
            "1.0",
            "sha256:daaf1dffca162018bead549399927e6429a7dac34775fb969c675207d9920f9a",
        ),
        "knowledge-graph-publication": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-publication-v1.schema.json",
            "resources/knowledge/knowledge-graph-publication-v1.schema.json",
            "1.0",
            "sha256:4594e9f479744d3ecf266d8e68367d5a207f82cc1001602864249bb9c471fd6d",
        ),
        "knowledge-graph-publication-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-publication-v2.schema.json",
            "resources/knowledge/knowledge-graph-publication-v2.schema.json",
            "2.0",
            "sha256:58c3b6b0e671614ae6a88c27f3706f46d80b771edef35cadda5de13141c024a1",
        ),
        "knowledge-graph-publication-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-publication-v3.schema.json",
            "resources/knowledge/knowledge-graph-publication-v3.schema.json",
            "3.0",
            "sha256:0508d4a90ac59f932dfccbcff5c208f53c782e5c64daddc6f35c95a983c209e3",
        ),
        "knowledge-graph-publication-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-publication-v4.schema.json",
            "resources/knowledge/knowledge-graph-publication-v4.schema.json",
            "4.0",
            "sha256:c663a5bde522891a04d9ffbee6ea7231e8e156b2ade305d5a16cd316716f02d6",
        ),
        "knowledge-graph-publication-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-publication-v5.schema.json",
            "resources/knowledge/knowledge-graph-publication-v5.schema.json",
            "5.0",
            "sha256:c87350c2f40fc225962bd86e4a2172c03c4c5b726437735ffe0e7d6e4a30f8ab",
        ),
        "knowledge-graph-publication-v6": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-publication-v6.schema.json",
            "resources/knowledge/knowledge-graph-publication-v6.schema.json",
            "6.0",
            "sha256:42664c7dae7c5d22169fff4a86b7f7c225556e751da7f702c8e862a6d88762f8",
        ),
        "approved-item-graph-publication-command": CatalogSchemaResource(
            "schemas/knowledge/approved-item-graph-publication-command-v1.schema.json",
            "resources/knowledge/approved-item-graph-publication-command-v1.schema.json",
            "1.0",
            "sha256:3b33ee6a94e1b805dba01aa6c32eabc6dc5fc283d0aef817a97e4eb4d9d6f165",
        ),
        "approved-item-graph-publication-result": CatalogSchemaResource(
            "schemas/knowledge/approved-item-graph-publication-result-v1.schema.json",
            "resources/knowledge/approved-item-graph-publication-result-v1.schema.json",
            "1.0",
            "sha256:003b79ea82307e9a8515c2f0fe23df81d46dfd588832a09af6933c194d85489e",
        ),
        "knowledge-graph-publication-result": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-publication-result-v1.schema.json",
            "resources/knowledge/knowledge-graph-publication-result-v1.schema.json",
            "1.0",
            "sha256:c0d81175e94434888c84832e8edb64257370e998b7ebe41f5c382672638f657d",
        ),
        "knowledge-graph-projection": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-projection-v1.schema.json",
            "resources/knowledge/knowledge-graph-projection-v1.schema.json",
            "1.0",
            "sha256:b3a78a44dab9cb3a5525e5e1bfe5bc195044221867c92df2a98b08b358701102",
        ),
        "knowledge-graph-projection-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-projection-v2.schema.json",
            "resources/knowledge/knowledge-graph-projection-v2.schema.json",
            "2.0",
            "sha256:fd820117c31c746bf5a8f525bc5b71367f4020318be79bb06ae2eeb1bbda2a9a",
        ),
        "knowledge-graph-projection-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-projection-v3.schema.json",
            "resources/knowledge/knowledge-graph-projection-v3.schema.json",
            "3.0",
            "sha256:e033d2df5f4a6f181a2d2de28fd52a3fd1c1a1651ecb4a8d2377616ac6432ff3",
        ),
        "knowledge-graph-projection-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-projection-v4.schema.json",
            "resources/knowledge/knowledge-graph-projection-v4.schema.json",
            "4.0",
            "sha256:73876b357bae57c6b66f24bcce39d632194edde507a8132664bb371b9878db17",
        ),
        "knowledge-graph-structure-manifest": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-structure-manifest-v1.schema.json",
            "resources/knowledge/knowledge-graph-structure-manifest-v1.schema.json",
            "1.0",
            "sha256:818ecc197f3d5fdcd24b18ec73c4de5a76ca6db85fb5f01672e7067a3dde4cf9",
        ),
        "knowledge-graph-structure-manifest-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-structure-manifest-v2.schema.json",
            "resources/knowledge/knowledge-graph-structure-manifest-v2.schema.json",
            "2.0",
            "sha256:eec6563f952c8bc4cc03a57179910b47f04eccba83e3154b3bf8f13b151f72e3",
        ),
        "knowledge-graph-structure-manifest-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-structure-manifest-v3.schema.json",
            "resources/knowledge/knowledge-graph-structure-manifest-v3.schema.json",
            "3.0",
            "sha256:7754599edffd9f71c7aec38c4457da321edce5787290da5e50b481a64eebf773",
        ),
        "knowledge-graph-structure-manifest-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-structure-manifest-v4.schema.json",
            "resources/knowledge/knowledge-graph-structure-manifest-v4.schema.json",
            "4.0",
            "sha256:fbb4aad03dd8d18fda098b7a1312a80a85933066babadaeef0113124713114dd",
        ),
        "knowledge-graph-structure-manifest-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-structure-manifest-v5.schema.json",
            "resources/knowledge/knowledge-graph-structure-manifest-v5.schema.json",
            "5.0",
            "sha256:1ba3811bb993aef736f7d31cd79a311f2168e076844866299e3952e2d19df911",
        ),
        "knowledge-graph-structure-manifest-v6": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-structure-manifest-v6.schema.json",
            "resources/knowledge/knowledge-graph-structure-manifest-v6.schema.json",
            "6.0",
            "sha256:ffa269d11d5997e4d4649a0435b32ee5f53281dee85a06d5f77a7fdf215edd88",
        ),
        "knowledge-graph-snapshot-manifest-v2": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v2.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v2.schema.json",
            "2.0",
            "sha256:2fe24ad351ca7dcd10a9ba7909bf0fe0fe6fb2bf7715ca3dac02d1697cf60d09",
        ),
        "knowledge-graph-snapshot-manifest-v3": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v3.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v3.schema.json",
            "3.0",
            "sha256:a8a8fbd41022ce0200b1979a4c2d24ca95a27cd5571b143dab61cab84344b50d",
        ),
        "knowledge-graph-snapshot-manifest-v4": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v4.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v4.schema.json",
            "4.0",
            "sha256:cfd175b616352a765d661c71e488e4d5e0c88cfa9ab7b1b01f75cb8986cb9cd6",
        ),
        "knowledge-graph-snapshot-manifest-v5": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v5.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v5.schema.json",
            "5.0",
            "sha256:c26c886601748fa6fb20849241837ac22c67d80f2fd2069c7f256d4132072a6b",
        ),
        "knowledge-graph-snapshot-manifest-v6": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v6.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v6.schema.json",
            "6.0",
            "sha256:5b8cd0666e066fb1b1ae515117c9130c862ade8df0edbd5567bade8fa9d993cc",
        ),
        "knowledge-graph-snapshot-manifest-v7": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v7.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v7.schema.json",
            "7.0",
            "sha256:ba98bbc7ebb823f4826368a38e986a14f00a0618bfa03b115b67a5563472b3a2",
        ),
        "knowledge-graph-snapshot-manifest-v8": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v8.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v8.schema.json",
            "8.0",
            "sha256:1e19e4ff2b15e60a36bbd1c4206c7a77278460506df5eb3a74e3f5f0491f131c",
        ),
        "knowledge-graph-snapshot-manifest-v9": CatalogSchemaResource(
            "schemas/knowledge/knowledge-graph-snapshot-manifest-v9.schema.json",
            "resources/knowledge/knowledge-graph-snapshot-manifest-v9.schema.json",
            "9.0",
            "sha256:7bbc5958d6b5a490979b9a73914f22e53eed4e292f744f1fc4dd7b9454255377",
        ),
        "automatic-item-curriculum-alignment-v2": CatalogSchemaResource(
            "schemas/knowledge/automatic-item-curriculum-alignment-v2.schema.json",
            "resources/knowledge/automatic-item-curriculum-alignment-v2.schema.json",
            "2.0",
            "sha256:07e5f5f8a46aa555a989614e650c19f89dc83bf39b2b78c171a83648a3f4dd08",
        ),
        "education-retrieval-access-policy": CatalogSchemaResource(
            "schemas/knowledge/education-retrieval-access-policy-v1.schema.json",
            "resources/knowledge/education-retrieval-access-policy-v1.schema.json",
            "1.0",
            "sha256:83e7fd1dc6cc78e74f3b35556a1eaf3039745e9d52fce04e46ad254490219afe",
        ),
        "education-retrieval-access-policy-v1.1": CatalogSchemaResource(
            "schemas/knowledge/education-retrieval-access-policy-v1_1.schema.json",
            "resources/knowledge/education-retrieval-access-policy-v1_1.schema.json",
            "1.1",
            "sha256:2ba2fc1fd906fef5a17acb3a7ba7d7e3351aa9a2e863a4386f0913b4bf7f7152",
        ),
        "education-retrieval-access-policy-v1.2": CatalogSchemaResource(
            "schemas/knowledge/education-retrieval-access-policy-v1_2.schema.json",
            "resources/knowledge/education-retrieval-access-policy-v1_2.schema.json",
            "1.2",
            "sha256:9f723f43e17df7ddead0d1fcfae0008d61230b841a25fb682d62ec850bae5811",
        ),
        "education-retrieval-access-policy-v1.3": CatalogSchemaResource(
            "schemas/knowledge/education-retrieval-access-policy-v1_3.schema.json",
            "resources/knowledge/education-retrieval-access-policy-v1_3.schema.json",
            "1.3",
            "sha256:560f871abdddb5c20152a0b75e293441810e6f7dbc63f49df8dd5f84315dd8b6",
        ),
        "educational-retrieval-requirement": CatalogSchemaResource(
            "schemas/knowledge/educational-retrieval-requirement-v1.schema.json",
            "resources/knowledge/educational-retrieval-requirement-v1.schema.json",
            "1.0",
            "sha256:378cb7997cdb2167156fe95bb30ab8f23e3924a6a5a4b3b2c7fc1bbaa8cb2ba3",
        ),
        "past-exam-variation-request": CatalogSchemaResource(
            "schemas/knowledge/past-exam-variation-request-v1.schema.json",
            "resources/knowledge/past-exam-variation-request-v1.schema.json",
            "1.0",
            "sha256:db804cde755161366446e17405c4fa99aa479b3e9e87e8861038c181eef2589b",
        ),
        "educational-retrieval-requirement-v2": CatalogSchemaResource(
            "schemas/knowledge/educational-retrieval-requirement-v2.schema.json",
            "resources/knowledge/educational-retrieval-requirement-v2.schema.json",
            "2.0",
            "sha256:887f77a30e2076a836d5353525de6de5285f14cf7f7c38a0594844f88b0e5e77",
        ),
        "educational-retrieval-requirement-v3": CatalogSchemaResource(
            "schemas/knowledge/educational-retrieval-requirement-v3.schema.json",
            "resources/knowledge/educational-retrieval-requirement-v3.schema.json",
            "3.0",
            "sha256:fe9a1c625c7e311571338b5f43898838a98b218307f6b2f6d8dcf7d808faff07",
        ),
        "education-retrieval-request": CatalogSchemaResource(
            "schemas/knowledge/education-retrieval-request-v1.schema.json",
            "resources/knowledge/education-retrieval-request-v1.schema.json",
            "1.0",
            "sha256:92bb7b8aa224a00eb7c2eb6f95d4c94465d8ccc19e4be2de010fc0512a800043",
        ),
        "education-retrieval-request-v2": CatalogSchemaResource(
            "schemas/knowledge/education-retrieval-request-v2.schema.json",
            "resources/knowledge/education-retrieval-request-v2.schema.json",
            "2.0",
            "sha256:d73d33141c3df357dc8508630931092d5b4d2f948cc1cd212766d5650caa9062",
        ),
        "evidence-bundle-manifest": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-manifest-v1.schema.json",
            "resources/knowledge/evidence-bundle-manifest-v1.schema.json",
            "1.0",
            "sha256:5a575aa08788eb5a4ec6961c214872b4e6ed103fa0c9db78edcf47b791d9539e",
        ),
        "evidence-bundle-manifest-v2": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-manifest-v2.schema.json",
            "resources/knowledge/evidence-bundle-manifest-v2.schema.json",
            "2.0",
            "sha256:a908f3dffd665292e5b171d799e8e1e95faa0ed5a4df3cfdc426c8f4f4bfcdaa",
        ),
        "evidence-bundle-manifest-v3": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-manifest-v3.schema.json",
            "resources/knowledge/evidence-bundle-manifest-v3.schema.json",
            "3.0",
            "sha256:22d326637c08e00089b0fc0af2ca0a14eeb68c452f5cf822a2cbd91902dbae23",
        ),
        "evidence-bundle-manifest-v4": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-manifest-v4.schema.json",
            "resources/knowledge/evidence-bundle-manifest-v4.schema.json",
            "4.0",
            "sha256:9dbf2b90ece9dae7a5963e504c1fb8dede32d09e9b6cb1f7b5beb6eb75162781",
        ),
        "evidence-bundle-manifest-v5": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-manifest-v5.schema.json",
            "resources/knowledge/evidence-bundle-manifest-v5.schema.json",
            "5.0",
            "sha256:a72c0235d96b10e3bb032c183bdbb86349e1d2245ed3a2a8b478b432d48389bd",
        ),
        "evidence-bundle-publication-result": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-publication-result-v1.schema.json",
            "resources/knowledge/evidence-bundle-publication-result-v1.schema.json",
            "1.0",
            "sha256:2f511f842bea023a3c430e0e40d12e02861c1d39b9cfb7de2691ace32415c654",
        ),
        "evidence-bundle-publication-result-v2": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-publication-result-v2.schema.json",
            "resources/knowledge/evidence-bundle-publication-result-v2.schema.json",
            "2.0",
            "sha256:af55e991a17dbc56f43f75d3c6fb245efea64e0668149e96cad69b59f6305770",
        ),
        "evidence-bundle-publication-result-v3": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-publication-result-v3.schema.json",
            "resources/knowledge/evidence-bundle-publication-result-v3.schema.json",
            "3.0",
            "sha256:c490617299d48da76552eee36c12e33268d915ca02167c629ea74b741cdc7f21",
        ),
        "evidence-bundle-publication-result-v4": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-publication-result-v4.schema.json",
            "resources/knowledge/evidence-bundle-publication-result-v4.schema.json",
            "4.0",
            "sha256:2c4c60b94661042880b85d961dc210ecf73af1441dab2a421573cab4689277fb",
        ),
        "evidence-bundle-publication-result-v5": CatalogSchemaResource(
            "schemas/knowledge/evidence-bundle-publication-result-v5.schema.json",
            "resources/knowledge/evidence-bundle-publication-result-v5.schema.json",
            "5.0",
            "sha256:2d0d1e15e3844d72d9958cc3644a6ab97654c7ba9107fd9f080f6a4ad151e1b2",
        ),
    }
)

_RESOURCE_ROOT = files("eom_catalog_contracts").joinpath("resources")


class CatalogSchemaError(ValueError):
    """Raised when a Catalog Contract schema is unknown, missing, or invalid."""


def _distribution_version() -> str:
    try:
        return metadata.version("eom-platform")
    except metadata.PackageNotFoundError:
        return "source"


def _resource_error(name: str, reason: str) -> CatalogSchemaError:
    return CatalogSchemaError(
        f"catalog schema resource unavailable: {name} ({reason}; "
        f"package=eom_catalog_contracts, distribution=eom-platform@{_distribution_version()})"
    )


def _schema_resource(name: str) -> tuple[CatalogSchemaResource, Traversable]:
    try:
        entry = CATALOG_SCHEMA_RESOURCES[name]
    except KeyError as exc:
        raise CatalogSchemaError(f"unknown catalog contract schema: {name}") from exc
    parts = entry.resource_path.split("/")
    if parts[0] != "resources" or any(part in {"", ".", ".."} for part in parts):
        raise CatalogSchemaError(f"catalog schema resource path is unsafe: {name}")
    resource: Traversable = _RESOURCE_ROOT
    for part in parts[1:]:
        resource = resource.joinpath(part)
    return entry, resource


@lru_cache(maxsize=len(CATALOG_SCHEMA_RESOURCES))
def load_schema(name: str) -> dict[str, Any]:
    entry, resource = _schema_resource(name)
    try:
        raw = resource.read_bytes()
    except (OSError, UnicodeError) as exc:
        raise _resource_error(name, "package resource is missing or unreadable") from exc
    actual_hash = "sha256:" + hashlib.sha256(raw).hexdigest()
    if actual_hash != entry.sha256:
        raise _resource_error(name, "package resource hash mismatch")
    try:
        value: object = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise CatalogSchemaError(f"catalog schema is not an object: {name}")
        Draft202012Validator.check_schema(value)
    except (UnicodeError, json.JSONDecodeError, SchemaError) as exc:
        raise _resource_error(name, "package resource is malformed") from exc
    return value


def catalog_schema_inventory() -> tuple[tuple[str, CatalogSchemaResource], ...]:
    """Return the deterministic logical schema inventory for release checks."""

    return tuple(sorted(CATALOG_SCHEMA_RESOURCES.items()))


@lru_cache(maxsize=1)
def _catalog_schema_registry() -> Registry[Any]:
    resources: list[tuple[str, Resource[Any]]] = []
    # Reuse the protocol owner's exact ticket. It identifies existing work and
    # never supplies an actor, private-source grant or execution capability.
    ticket = load_chat_worker_ticket_schema()
    if ticket.get("$id") != CHAT_WORKER_TICKET_SCHEMA:
        raise CatalogSchemaError("private query worker-ticket schema differs")
    resources.append((ticket["$id"], Resource.from_contents(ticket)))
    for name in CATALOG_SCHEMA_RESOURCES:
        schema = load_schema(name)
        identifier = schema.get("$id")
        if not isinstance(identifier, str):
            raise _resource_error(name, "schema identifier is missing")
        resources.append((identifier, Resource.from_contents(schema)))
    return Registry().with_resources(resources)


def catalog_schema_registry() -> Registry[Any]:
    """Return the immutable installed Catalog schema registry for composed contracts."""

    return _catalog_schema_registry()


@lru_cache(maxsize=len(CATALOG_SCHEMA_RESOURCES))
def _contract_validator(name: str) -> Draft202012Validator:
    # Installed schemas and their registry are already hash-pinned and cached.
    # Reuse their compiled resolver, never a validation result or caller payload.
    # Otherwise every nested model rebuilds the entire Catalog registry union.
    return Draft202012Validator(
        load_schema(name),
        format_checker=FormatChecker(),
        registry=_catalog_schema_registry(),
    )


def validate_contract(name: str, value: dict[str, Any]) -> None:
    _contract_validator(name).validate(value)
