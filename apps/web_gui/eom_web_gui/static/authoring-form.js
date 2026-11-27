export function normalizeAuthoringGuidance(value) {
  return value.normalize("NFC").replace(/\s+/gu, " ").trim();
}

export function syncMaterialControls(form) {
  const material = form.elements.material_form.value;
  const panels = form.elements.material_panel_count;
  const supportingData = form.elements.image_supporting_data;
  const usesPanels = ["TABLE", "IMAGE", "MIXED"].includes(material);
  panels.closest("label").hidden = !usesPanels;
  panels.disabled = !usesPanels || material === "MIXED";
  if (material === "MIXED") panels.value = "2";
  supportingData.closest("label").hidden = material !== "IMAGE";
  supportingData.disabled = material !== "IMAGE";
  if (material !== "IMAGE") supportingData.value = "NONE";
}

export function authoringMaterialRequirement(form) {
  const material = form.elements.material_form.value;
  return {
    schema_version: "content-team-material-requirement/2.0",
    form: material,
    panel_count: material === "MIXED" ? 2 : ["TABLE", "IMAGE"].includes(material)
      ? Number(form.elements.material_panel_count.value) : null,
    image_supporting_data: material === "IMAGE" ? form.elements.image_supporting_data.value : null,
  };
}
