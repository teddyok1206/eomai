"""Picture XML for HWPX writers; no renderer or filesystem dependency."""

from xml.etree import ElementTree as ET

from eom_hwpx_contracts.picture_geometry import uncropped_image_bounds

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"
HP = "hp:"
HC = "hc:"


def native_picture_xml(
    *,
    binary_id: str,
    object_id: int,
    original_width: int,
    original_height: int,
    width: int,
    height: int,
) -> bytes:
    """One uncropped native picture geometry for fixed and variable Item renderers."""
    if min(original_width, original_height, width, height) <= 0:
        raise ValueError("picture dimensions are invalid")
    picture = ET.Element(
        HP + "pic",
        {
            "xmlns:hp": HP_NS,
            "xmlns:hc": HC_NS,
            "id": str(object_id),
            "zOrder": "0",
            "numberingType": "PICTURE",
            "textWrap": "TOP_AND_BOTTOM",
            "textFlow": "BOTH_SIDES",
            "lock": "0",
            "dropcapstyle": "None",
            "href": "",
            "groupLevel": "0",
            "instid": str(object_id + 1),
            "reverse": "0",
        },
    )
    ET.SubElement(picture, HP + "offset", {"x": "0", "y": "0"})
    ET.SubElement(
        picture, HP + "orgSz", {"width": str(original_width), "height": str(original_height)}
    )
    ET.SubElement(picture, HP + "curSz", {"width": str(width), "height": str(height)})
    ET.SubElement(picture, HP + "flip", {"horizontal": "0", "vertical": "0"})
    ET.SubElement(
        picture,
        HP + "rotationInfo",
        {
            "angle": "0",
            "centerX": str(width // 2),
            "centerY": str(height // 2),
            "rotateimage": "1",
        },
    )
    rendering = ET.SubElement(picture, HP + "renderingInfo")
    ET.SubElement(
        rendering,
        HC + "transMatrix",
        {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"},
    )
    ET.SubElement(
        rendering,
        HC + "scaMatrix",
        {
            "e1": f"{width / original_width:.6f}",
            "e2": "0",
            "e3": "0",
            "e4": "0",
            "e5": f"{height / original_height:.6f}",
            "e6": "0",
        },
    )
    ET.SubElement(
        rendering,
        HC + "rotMatrix",
        {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"},
    )
    rectangle = ET.SubElement(picture, HP + "imgRect")
    ET.SubElement(rectangle, HC + "pt0", {"x": "0", "y": "0"})
    ET.SubElement(rectangle, HC + "pt1", {"x": str(original_width), "y": "0"})
    ET.SubElement(rectangle, HC + "pt2", {"x": str(original_width), "y": str(original_height)})
    ET.SubElement(rectangle, HC + "pt3", {"x": "0", "y": str(original_height)})
    ET.SubElement(
        picture,
        HP + "imgClip",
        {
            key: str(value)
            for key, value in zip(
                ("left", "top", "right", "bottom"),
                uncropped_image_bounds(original_width, original_height),
                strict=True,
            )
        },
    )
    ET.SubElement(picture, HP + "inMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
    ET.SubElement(
        picture,
        HP + "imgDim",
        {"dimwidth": str(original_width), "dimheight": str(original_height)},
    )
    ET.SubElement(
        picture,
        HC + "img",
        {
            "binaryItemIDRef": binary_id,
            "bright": "0",
            "contrast": "0",
            "effect": "REAL_PIC",
            "alpha": "0",
        },
    )
    ET.SubElement(
        picture,
        HP + "sz",
        {
            "width": str(width),
            "height": str(height),
            "widthRelTo": "ABSOLUTE",
            "heightRelTo": "ABSOLUTE",
            "protect": "0",
        },
    )
    ET.SubElement(
        picture,
        HP + "pos",
        {
            "treatAsChar": "1",
            "affectLSpacing": "1",
            "flowWithText": "1",
            "allowOverlap": "0",
            "holdAnchorAndSO": "0",
            "vertRelTo": "PARA",
            "horzRelTo": "PARA",
            "vertAlign": "TOP",
            "horzAlign": "CENTER",
            "vertOffset": "0",
            "horzOffset": "0",
        },
    )
    ET.SubElement(picture, HP + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
    return ET.tostring(picture, encoding="utf-8")
