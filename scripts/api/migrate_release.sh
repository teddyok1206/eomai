#!/usr/bin/env bash
set -euo pipefail
umask 077

REPOSITORY_ROOT="/home/eom/EOM"
EXPECTED_BRANCHES=("main" "feat/application-api-v0" "feat/hwpx-application-api-v0")

usage() {
  printf '%s\n' "usage: $0 {--upgrade|--verify|--upgrade-0098|--verify-0098|--upgrade-0099|--verify-0099|--upgrade-0105|--verify-0105|--upgrade-0111|--verify-0111|--upgrade-0112|--verify-0112|--upgrade-0113|--verify-0113} EXPECTED_COMMIT"
}

fail() {
  printf 'ERROR: %s\n' "$1" >&2
  exit 1
}

[[ "$#" -eq 2 ]] || { usage >&2; exit 2; }
ACTION="$1"
EXPECTED_COMMIT="$2"
[[ "${ACTION}" =~ ^--(upgrade|verify)(-009[89]|-0105|-011[123])?$ ]] || {
  usage >&2
  exit 2
}
[[ "${EXPECTED_COMMIT}" =~ ^[0-9a-f]{40}$ ]] || fail "expected commit is invalid"
# Git/config and sourced presentation code are developer-owned. Root uses the
# protected launcher directly; only its fixed callback may read owner credentials.
[[ "$EUID" -ne 0 ]] || fail "standalone migration preflight must run without root"
[[ "$(git -C "${REPOSITORY_ROOT}" rev-parse --show-toplevel)" == "${REPOSITORY_ROOT}" ]] || \
  fail "repository root mismatch"
[[ "$(git -C "${REPOSITORY_ROOT}" rev-parse HEAD)" == "${EXPECTED_COMMIT}" ]] || \
  fail "source commit mismatch"
# Read-only presentation preflight must not refresh/replace the developer Git index.
[[ -z "$(git --no-optional-locks -C "${REPOSITORY_ROOT}" status --porcelain)" ]] || \
  fail "working tree must be clean"

branch_allowed=false
current_branch="$(git -C "${REPOSITORY_ROOT}" branch --show-current)"
for candidate in "${EXPECTED_BRANCHES[@]}"; do
  if [[ "${current_branch}" == "${candidate}" ]]; then
    branch_allowed=true
    break
  fi
done
[[ "${branch_allowed}" == true ]] || fail "branch mismatch"

source "${REPOSITORY_ROOT}/scripts/api/release_operator_boundary.sh"
case "${ACTION}" in
  --upgrade) run_release_operator MIGRATION_UPGRADE_0051 "${EXPECTED_COMMIT}" ;;
  --verify) run_release_operator MIGRATION_VERIFY "${EXPECTED_COMMIT}" ;;
  --upgrade-0098) run_release_operator MIGRATION_UPGRADE_0098_FROM_0097 "${EXPECTED_COMMIT}" ;;
  --verify-0098) run_release_operator MIGRATION_VERIFY_0098 "${EXPECTED_COMMIT}" ;;
  --upgrade-0099) run_release_operator MIGRATION_UPGRADE_0099_FROM_0098 "${EXPECTED_COMMIT}" ;;
  --verify-0099) run_release_operator MIGRATION_VERIFY_0099 "${EXPECTED_COMMIT}" ;;
  --upgrade-0105) run_release_operator MIGRATION_UPGRADE_0105_FROM_0099 "${EXPECTED_COMMIT}" ;;
  --verify-0105) run_release_operator MIGRATION_VERIFY_0105 "${EXPECTED_COMMIT}" ;;
  --upgrade-0111) run_release_operator MIGRATION_UPGRADE_0111_FROM_0105 "${EXPECTED_COMMIT}" ;;
  --verify-0111) run_release_operator MIGRATION_VERIFY_0111 "${EXPECTED_COMMIT}" ;;
  --upgrade-0112) run_release_operator MIGRATION_UPGRADE_0112_FROM_0105 "${EXPECTED_COMMIT}" ;;
  --verify-0112) run_release_operator MIGRATION_VERIFY_0112 "${EXPECTED_COMMIT}" ;;
  --upgrade-0113) run_release_operator MIGRATION_UPGRADE_0113_FROM_0112 "${EXPECTED_COMMIT}" ;;
  --verify-0113) run_release_operator MIGRATION_VERIFY_0113 "${EXPECTED_COMMIT}" ;;
esac
