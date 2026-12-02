#!/usr/bin/env bash
set -euo pipefail

REPOSITORY_ROOT="/home/eom/EOM"
CONFIG_ROOT="/etc/eom"
WORKFLOW_ROOT="${CONFIG_ROOT}/workflows"
PROMPT_ROOT="${CONFIG_ROOT}/workflow-prompts"
CAPABILITY_POLICY_SOURCE="${REPOSITORY_ROOT}/config/codex-capabilities.example.yaml"
CAPABILITY_POLICY_TARGET="${CONFIG_ROOT}/codex-capabilities.yaml"

fail() {
  printf 'ERROR: %s\n' "$1" >&2
  exit 1
}

[[ "$(id -u)" == "0" ]] || fail "workflow runner configuration install requires root"
[[ "$(git -C "${REPOSITORY_ROOT}" rev-parse --show-toplevel)" == "${REPOSITORY_ROOT}" ]] || \
  fail "repository root mismatch"

declare -A FILES=(
  ["${REPOSITORY_ROOT}/config/workflows/generic-item-development.v1.16.yaml"]="${WORKFLOW_ROOT}/generic-item-development.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/knowledge-analysis.v10.yaml"]="${WORKFLOW_ROOT}/knowledge-analysis.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/customer-support.v1.yaml"]="${WORKFLOW_ROOT}/customer-support.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/pdf-document-review.v1.2.yaml"]="${WORKFLOW_ROOT}/pdf-document-review.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/pdf-document-review.v1.3.yaml"]="${WORKFLOW_ROOT}/pdf-document-review-single.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/pdf-document-review.v1.4.yaml"]="${WORKFLOW_ROOT}/pdf-document-review-textbook.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/pdf-document-review.v1.5.yaml"]="${WORKFLOW_ROOT}/pdf-document-review-paired-textbook.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/pdf-document-review.v1.6.yaml"]="${WORKFLOW_ROOT}/pdf-document-review-extended.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/legacy-item-extraction.v1.yaml"]="${WORKFLOW_ROOT}/legacy-item-extraction.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/external-item-learning.v1.yaml"]="${WORKFLOW_ROOT}/external-item-learning.yaml"
  ["${REPOSITORY_ROOT}/config/workflows/legacy-item-editorial-compatibility.v1.yaml"]="${WORKFLOW_ROOT}/legacy-item-editorial-compatibility.yaml"
  ["${REPOSITORY_ROOT}/config/human-actors.example.yaml"]="${CONFIG_ROOT}/human-actors.yaml"
  ["${REPOSITORY_ROOT}/config/workflow-runner.example.yaml"]="${CONFIG_ROOT}/workflow-runner.yaml"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/authoring.txt"]="${PROMPT_ROOT}/authoring.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/image.txt"]="${PROMPT_ROOT}/image.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/review.txt"]="${PROMPT_ROOT}/review.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/registration.txt"]="${PROMPT_ROOT}/registration.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/support.txt"]="${PROMPT_ROOT}/support.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/customer-support.txt"]="${PROMPT_ROOT}/customer-support.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/pdf-document-review.txt"]="${PROMPT_ROOT}/pdf-document-review.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/legacy-item-extraction.txt"]="${PROMPT_ROOT}/legacy-item-extraction.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/external-item-learning.txt"]="${PROMPT_ROOT}/external-item-learning.txt"
  ["${REPOSITORY_ROOT}/content/prompt-templates/placeholders/legacy-item-editorial-compatibility.txt"]="${PROMPT_ROOT}/legacy-item-editorial-compatibility.txt"
)

for source in "${!FILES[@]}"; do
  [[ -f "${source}" && ! -L "${source}" ]] || fail "unsafe configuration source"
done
[[ -f "${CAPABILITY_POLICY_SOURCE}" && ! -L "${CAPABILITY_POLICY_SOURCE}" ]] || \
  fail "unsafe capability policy source"

[[ -d "${CONFIG_ROOT}" && ! -L "${CONFIG_ROOT}" ]] || fail "operator config root is unavailable"
install -d -o root -g eom -m 0750 "${WORKFLOW_ROOT}" "${PROMPT_ROOT}"
for source in "${!FILES[@]}"; do
  target="${FILES[${source}]}"
  install -o root -g eom -m 0640 "${source}" "${target}"
  cmp -s "${source}" "${target}" || fail "installed configuration content mismatch"
  [[ "$(stat -c '%U:%G:%a' "${target}")" == "root:eom:640" ]] || \
    fail "installed configuration metadata mismatch"
done

# Seed only. This installer does not own changes to an existing reviewed policy.
if [[ ! -e "${CAPABILITY_POLICY_TARGET}" && ! -L "${CAPABILITY_POLICY_TARGET}" ]]; then
  seed=$(mktemp "${CONFIG_ROOT}/.codex-capabilities-seed.XXXXXX")
  trap 'rm -f -- "${seed}"' EXIT
  install -o root -g root -m 0644 "${CAPABILITY_POLICY_SOURCE}" "${seed}"
  ln -T -- "${seed}" "${CAPABILITY_POLICY_TARGET}" || fail "capability policy already appeared"
  rm -f -- "${seed}"
  trap - EXIT
  cmp -s "${CAPABILITY_POLICY_SOURCE}" "${CAPABILITY_POLICY_TARGET}" || \
    fail "installed capability policy content mismatch"
fi
[[ -f "${CAPABILITY_POLICY_TARGET}" && ! -L "${CAPABILITY_POLICY_TARGET}" && \
  "$(stat -c '%U:%G:%a:%h' "${CAPABILITY_POLICY_TARGET}")" == "root:root:644:1" ]] || \
  fail "installed capability policy metadata mismatch"

for directory in "${WORKFLOW_ROOT}" "${PROMPT_ROOT}"; do
  [[ ! -L "${directory}" && "$(stat -c '%U:%G:%a' "${directory}")" == "root:eom:750" ]] || \
    fail "installed configuration directory metadata mismatch"
done

printf '%s\n' "workflow_runner_configuration=INSTALLED"
