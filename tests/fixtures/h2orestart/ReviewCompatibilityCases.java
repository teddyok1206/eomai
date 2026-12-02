import java.util.LinkedHashMap;
import java.util.Map;
import javax.xml.parsers.DocumentBuilderFactory;
import org.w3c.dom.Element;
import HwpDoc.Exception.NotImplementedException;
import HwpDoc.HwpElement.HwpRecordTypes.NumberShape2;
import HwpDoc.paragraph.Ctrl_PageNumPos;
import HwpDoc.paragraph.Ctrl_PageNumPos.NumPos;
import soffice.HancomEquationStyle;

class ReviewCompatibilityCases {
    private static Element pageNumber(String position, String style) throws Exception {
        Element node = DocumentBuilderFactory.newInstance().newDocumentBuilder()
            .newDocument().createElement("hp:pageNum");
        if (position != null) node.setAttribute("pos", position);
        if (style != null) node.setAttribute("formatType", style);
        return node;
    }

    private static void rejects(String position, String style) throws Exception {
        try {
            new Ctrl_PageNumPos("pngp", pageNumber(position, style), 0, null);
            throw new AssertionError("invalid HWPX page number passed");
        } catch (NotImplementedException expected) { }
    }

    public static void main(String[] args) throws Exception {
        Map<String, NumPos> positions = new LinkedHashMap<>();
        positions.put("NONE", NumPos.NONE);
        positions.put("TOP_LEFT", NumPos.LEFT_TOP);
        positions.put("TOP_CENTER", NumPos.CENTER_TOP);
        positions.put("TOP_RIGHT", NumPos.RIGHT_TOP);
        positions.put("BOTTOM_LEFT", NumPos.LEFT_BOTTOM);
        positions.put("BOTTOM_CENTER", NumPos.BOTTOM_CENTER);
        positions.put("BOTTOM_RIGHT", NumPos.RIGHT_BOTTOM);
        positions.put("OUTSIDE_TOP", NumPos.OUTER_TOP);
        positions.put("OUTSIDE_BOTTOM", NumPos.OUTER_BOTTOM);
        positions.put("INSIDE_TOP", NumPos.INNER_TOP);
        positions.put("INSIDE_BOTTOM", NumPos.INNER_BOTTOM);
        positions.put("INNER_BOTTOM", NumPos.INNER_BOTTOM);
        for (Map.Entry<String, NumPos> entry : positions.entrySet()) {
            Ctrl_PageNumPos number =
                new Ctrl_PageNumPos("pngp", pageNumber(entry.getKey(), "DIGIT"), 0, null);
            if (number.pos != entry.getValue() || number.numShape != NumberShape2.DIGIT) {
                throw new AssertionError("wrong page-number position");
            }
        }
        rejects("UNKNOWN", "DIGIT");
        rejects(null, "DIGIT");
        rejects("BOTTOM_CENTER", null);
        rejects("BOTTOM_CENTER", "UNKNOWN");

        String[][] formulas = {
            {"sim ", "\"\u223c\""}, {"<", "\"<\""}, {">", "\">\""},
            {"{rm <=}", "\"\u2264\""}, {">=", "\"\u2265\""},
            {"a sim b", "a sim b"}, {"a < b", "a < b"}, {"a >= b", "a >= b"},
            {"\"sim\"", "\"sim\""}, {"rm TIMES", "\"\u00d7\""},
        };
        for (String[] example : formulas) {
            if (!HancomEquationStyle.prepare(example[0]).equals(example[1])) {
                throw new AssertionError("wrong standalone relation rendering");
            }
        }
        System.out.print("H2ORESTART_REVIEW_COMPATIBILITY_PASS");
    }
}
