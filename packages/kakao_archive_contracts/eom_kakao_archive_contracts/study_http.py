"""Size admission for the two existing Studio/API study save routes only."""

import re

STUDY_SAVE_HTTP_MAX_BYTES = 4 * 1024 * 1024
_STUDY_VARIANTS = re.compile(r"^/kakao-archive/studies(/kakaostudy_[0-9a-f]{32})?$")


def is_study_save(method: str, path: str, *, prefix: str) -> bool:
    if not path.startswith(prefix):
        return False
    match = _STUDY_VARIANTS.fullmatch(path.removeprefix(prefix))
    return match is not None and method == ("POST" if match[1] is None else "PATCH")
