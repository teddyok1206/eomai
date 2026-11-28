#!/usr/bin/env bash
# Preserve the pinned worker templates; adjust only the effective EOMIS denial.
set -Eeuo pipefail

readonly RETIRED_REPOSITORY=/home/eom/EOMIS
readonly UNIT_ROOT=/etc/systemd/system
readonly GUARD=90-eom-retired-repository-guard.conf

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

read_masks() {
  awk -v retired="${RETIRED_REPOSITORY}" '
    /^\[/ { service = ($0 == "[Service]") }
    service && /^[[:blank:]]*InaccessiblePaths[[:blank:]]*=/ {
      sub(/^[^=]*=/, "")
      if (NF == 0) exit 1
      for (i = 1; i <= NF; i++) {
        if ($i !~ /^-?\/[a-zA-Z0-9_./-]+$/) exit 1
        seen += ($i == retired)
        masks = masks (masks == "" ? "" : " ") $i
      }
    }
    END { if (seen != 1) exit 1; print masks }
  '
}

optional_masks() {
  local masks=" $1 "
  masks=${masks/" ${RETIRED_REPOSITORY} "/" -${RETIRED_REPOSITORY} "}
  printf '%s\n' "${masks:1:${#masks}-2}"
}

render_guard() {
  printf '[Service]\nInaccessiblePaths=\nInaccessiblePaths=%s\n' "$1"
}

if [[ $# -eq 1 && $1 == render ]]; then
  masks=$(read_masks) || fail "unexpected sandbox mask list"
  render_guard "$(optional_masks "${masks}")"
  exit
fi

[[ ${EUID} -eq 0 && $# -eq 1 && $1 =~ ^(install|verify)$ ]] || fail "run as root: install|verify"
action=$1
umask 022
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
units=(
  eom-worker-{01,02,03,04,05,06}@.service
  eom-worker-{probe,usage,login}-{01,02,03,04,05,06}@.service
  eom-worker-auth-{01,02,03,04,05,06}.service
  eom-worker-analysis-{03,04}@.service
  eom-worker-{support,document-review}-{05,06}@.service
  eom-worker-shared-{01,02}-{900,3600,7200}@.service
  eom-worker-shared-{03,04}-{900,3600}@.service
  eom-worker-shared-05-1800@.service
  eom-workflow-runner.service
  eom-codex-auth-broker.service
)
# Maintenance is installed separately on hosts that run slot observations.
if [[ -e ${UNIT_ROOT}/eom-workflow-maintenance.service ||
      -L ${UNIT_ROOT}/eom-workflow-maintenance.service ]]; then
  units+=(eom-workflow-maintenance.service)
fi
readonly units
declare -A expected instances
declare -a publish=() created=()
temporary=

rollback() {
  local status=$?
  trap - ERR
  if [[ -n ${temporary} ]]; then rm -f -- "${temporary}"; fi
  if (( ${#created[@]} )); then
    rm -f -- "${created[@]}"
    systemctl daemon-reload
  fi
  exit "${status}"
}
trap rollback ERR

for unit in "${units[@]}"; do
  base="${UNIT_ROOT}/${unit}"
  directory="${base}.d"
  target="${directory}/${GUARD}"
  [[ -f ${base} && ! -L ${base} && $(stat -c '%u:%g:%a:%h' -- "${base}") == 0:0:644:1 ]] ||
    fail "unexpected unit file identity: ${unit}"
  masks=$(read_masks < "${base}") || fail "unexpected sandbox mask list: ${unit}"
  expected[${unit}]=$(optional_masks "${masks}")
  instances[${unit}]=${unit/@./@eom-guard-inspection.}
  live=$(systemctl show -p InaccessiblePaths --value "${instances[${unit}]}")
  [[ $(systemctl show -p FragmentPath --value "${instances[${unit}]}") == "${base}" ]] ||
    fail "unexpected systemd fragment: ${unit}"
  if [[ -e ${directory} || -L ${directory} ]]; then
    [[ -d ${directory} && ! -L ${directory} && $(stat -c '%u:%g:%a' -- "${directory}") == 0:0:755 ]] ||
      fail "unexpected drop-in directory: ${unit}"
  fi
  if [[ -e ${target} || -L ${target} ]]; then
    [[ -f ${target} && ! -L ${target} && $(stat -c '%u:%g:%a:%h' -- "${target}") == 0:0:644:1 ]] &&
      cmp -s "${target}" <(render_guard "${expected[${unit}]}") &&
      [[ ${live} == "${expected[${unit}]}" ]] ||
      fail "existing guard or effective mask differs: ${unit}"
  else
    [[ ${action} == install && ${live} == "${masks}" ]] ||
      fail "missing guard or unexpected effective mask: ${unit}"
    publish+=("${unit}")
  fi
done

for unit in "${publish[@]}"; do
  directory="${UNIT_ROOT}/${unit}.d"
  target="${directory}/${GUARD}"
  mkdir -p -- "${directory}"
  temporary=$(mktemp "${directory}/.retired-repository-guard.XXXXXXXX")
  render_guard "${expected[${unit}]}" > "${temporary}"
  chmod 0644 "${temporary}"
  ln -T -- "${temporary}" "${target}"
  created+=("${target}")
  rm -- "${temporary}"
  temporary=
done

if (( ${#created[@]} )); then systemctl daemon-reload; fi
for unit in "${units[@]}"; do
  if [[ $(systemctl show -p InaccessiblePaths --value "${instances[${unit}]}") != "${expected[${unit}]}" ]]; then
    printf 'Unexpected effective mask after reload: %s\n' "${unit}" >&2
    false
  fi
done
printf 'Retired repository remains blocked: %s units verified; %s guards installed.\n' "${#units[@]}" "${#created[@]}"
