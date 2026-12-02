# H2Orestart 0.7.14 EOM compatibility revision 4

GPL-3.0-or-later derivative of revision 3, incorporating the exact upstream
`Ctrl_PageNumPos.java` at v0.7.14 (see the prior revision for upstream provenance).
The package changes only the HWPX XML page-number constructor and the standalone-relation
cases of the existing equation translator. Binary HWP control decoding and existing page-number
layout are not modified.

- The HWPX constructor maps the names of the published
  [Hancom OWPML model](https://github.com/hancom-io/hwpx-owpml-model/blob/main/OWPML/Class/enumdef.h#L3555)
  to the importer's existing enum. An unknown name or missing field follows the existing checked
  parse failure path without escaping into LibreOffice as an unchecked exception.
- Math objects consisting only of a relation (including `SIM` and `<`) are written as literal
  glyphs. Expressions with operands still use the original comparison syntax; the existing
  PDF quality guard stays enabled.

The inputs have their exact SHA-256 values pinned in
`scripts/catalog/build_h2orestart_review_compatibility.py`. The output OXT version is 0.7.14.4,
SHA-256 `6610dccd362cb9e499fa35a1431a085f9013d77bd4bc83c63351f918faefe62f`.
Build offline with the existing Conda and Java interpreters. Install the reviewed output only
through `scripts/catalog/install_office_equation_converter.sh --review-v4 --source-commit …`
and the existing protected Catalog release. No third-party binary is committed to Git.
The v4 profile is selected by new document review intake; previously written PDF and preview
profiles keep their original identity.
