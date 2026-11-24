"""Reference images are private, bounded and independently validated at the study boundary."""

import io
from base64 import b64encode
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_study_reference_images import (
    KakaoReferencePaste,
    KakaoStudyReferenceEdit,
)
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_study_reference_images import prepare_reference_changes
from PIL import Image, PngImagePlugin
from pydantic import ValidationError


def ref(raw, *, media="image/png"):
    return KakaoReferencePaste(
        kind="PASTE",
        question_revision_id="kakaoquestionrev_" + "1" * 32,
        caption="검토 설명",
        media_type=media,
        content_b64=b64encode(raw).decode("ascii"),
    )


def test_png_metadata_is_removed_but_transparency_and_dimensions_are_preserved():
    raw = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", "source metadata not needed in the study")
    with Image.new("RGBA", (51, 37), (220, 140, 20, 123)) as image:
        image.save(raw, format="PNG", pnginfo=metadata)
    (change,) = prepare_reference_changes((), (ref(raw.getvalue()),))
    _, canonical = change
    assert b"source metadata" not in canonical
    with Image.open(io.BytesIO(canonical)) as image:
        assert image.size == (51, 37) and image.getpixel((0, 0)) == (220, 140, 20, 123)


@pytest.mark.parametrize("case", ["wrong-media", "not-an-image", "oversize", "animation"])
def test_noncanonical_or_excessive_image_is_rejected_before_publication(case):
    raw = io.BytesIO()
    if case == "oversize":
        Image.new("RGB", (2100, 2100)).save(raw, format="PNG")
    elif case == "wrong-media":
        Image.new("RGB", (100, 100)).save(raw, format="JPEG")
    elif case == "animation":
        Image.new("RGB", (50, 50)).save(
            raw, format="PNG", save_all=True, append_images=[Image.new("RGB", (50, 50), "red")]
        )
    else:
        raw.write(b"not an image")
    with pytest.raises(KakaoArchiveError, match="KAKAO_STUDY_REFERENCE_INVALID"):
        prepare_reference_changes((), (ref(raw.getvalue()),))


def test_reference_command_rejects_another_question_and_excessive_count():
    command = {
        "schema_version": "kakao-study-create/1.0",
        "source_binding_id": "kakaobinding_" + uuid4().hex,
        "packet_id": "kakaopacket_" + uuid4().hex,
        "packet_revision_id": "kakaopacketrev_" + uuid4().hex,
        "student_id": "kakaostudent_" + uuid4().hex,
        "title": "합성 질문 자료",
        "questions": [
            {
                "question_revision_id": "kakaoquestionrev_" + "1" * 32,
                "concept_task_id": None,
                "blocks": [],
                "notes": [],
            }
        ],
    }
    value = ref(b"test").model_dump(mode="json")
    for images in (
        [value] * 5,
        [{**value, "question_revision_id": "kakaoquestionrev_" + "2" * 32}],
    ):
        with pytest.raises(ValidationError, match="KAKAO_STUDY_REFERENCE_INVALID"):
            KakaoStudyReferenceEdit.model_validate(dict(command=command, reference_images=images))
