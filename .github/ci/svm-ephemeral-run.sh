#!/usr/bin/env bash
# Ephemeral SVM VM job runner using disposable qcow2 backing overlays or Btrfs
# reflinks. Never mutates golden VM images; always destroys the throwaway VM on
# exit or error.
set -euo pipefail

usage() {
  echo "Usage: $0 --golden-vm <dir> --command <cmd> [--timeout <sec>] [--overlay-root <dir>]" >&2
  exit 2
}

GOLDEN_VM=""
GUEST_CMD=""
TIMEOUT_SEC=1800
OVERLAY_ROOT="${BTRC_FLEET_OVERLAY_ROOT:-${TMPDIR:-/tmp}/btrc-svm-overlays}"
SVM_BIN="${SVM_BIN:-svm}"
QEMU_IMG="${QEMU_IMG:-qemu-img}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --golden-vm) GOLDEN_VM="$2"; shift 2 ;;
    --command) GUEST_CMD="$2"; shift 2 ;;
    --timeout) TIMEOUT_SEC="$2"; shift 2 ;;
    --overlay-root) OVERLAY_ROOT="$2"; shift 2 ;;
    *) usage ;;
  esac
done

[[ -n "$GOLDEN_VM" && -n "$GUEST_CMD" ]] || usage
[[ -f "$GOLDEN_VM/vm.json" && -f "$GOLDEN_VM/disk.qcow2" ]] || {
  echo "error: golden VM directory must contain vm.json and disk.qcow2: $GOLDEN_VM" >&2
  exit 1
}

mkdir -p "$OVERLAY_ROOT"
RUN_DIR="$(mktemp -d "$OVERLAY_ROOT/ephemeral-XXXXXX")"

cleanup() {
  "$SVM_BIN" stop --force "$RUN_DIR" >/dev/null 2>&1 || true
  rm -rf "$RUN_DIR"
}
trap cleanup EXIT INT TERM

cp "$GOLDEN_VM/vm.json" "$RUN_DIR/vm.json"
[[ -f "$GOLDEN_VM/efi.fd" ]] && cp "$GOLDEN_VM/efi.fd" "$RUN_DIR/efi.fd"
mkdir -p "$RUN_DIR/shared"

# Prefer instant copy-on-write qcow2 overlay pointing at the read-only golden disk.
"$QEMU_IMG" create -f qcow2 -F qcow2 -b "$(realpath "$GOLDEN_VM/disk.qcow2")" "$RUN_DIR/disk.qcow2" >/dev/null

"$SVM_BIN" start "$RUN_DIR"
"$SVM_BIN" exec --timeout "$TIMEOUT_SEC" "$RUN_DIR" -- /bin/sh -lc "$GUEST_CMD"
