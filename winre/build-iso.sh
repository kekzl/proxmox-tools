#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Raphael Friedmann
# Builds pvefix.iso (volume PVEFIX) from pvefix.cmd, for upload to a PVE ISO storage.
# Usage: build-iso.sh [OUTPUT.iso]   default: Windows Downloads folder under WSL, else ./pvefix.iso
# pvefix.cmd: next to this script, else fetched from GitHub main.
set -euo pipefail
URL=https://raw.githubusercontent.com/kekzl/proxmox-tools/main/winre/pvefix.cmd
here=$(cd "$(dirname "$0")" && pwd)

out=${1:-}
if [ -z "$out" ]; then
  out=./pvefix.iso
  if grep -qi microsoft /proc/version 2>/dev/null && command -v cmd.exe >/dev/null && command -v wslpath >/dev/null; then
    profile=$(cd /mnt/c 2>/dev/null && cmd.exe /c echo %USERPROFILE% 2>/dev/null | tr -d '\r')
    [ -n "$profile" ] && [ -d "$(wslpath "$profile")/Downloads" ] && out="$(wslpath "$profile")/Downloads/pvefix.iso"
  fi
fi

tool=
for t in genisoimage mkisofs xorrisofs; do
  if command -v "$t" >/dev/null; then tool=$t; break; fi
done
if [ -z "$tool" ]; then
  echo "no ISO tool: sudo apt install genisoimage" >&2
  exit 2
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if [ -f "$here/pvefix.cmd" ]; then
  cp "$here/pvefix.cmd" "$tmp/pvefix.cmd"
else
  curl -fsSL "$URL" -o "$tmp/pvefix.cmd"
fi
# cmd.exe needs CRLF: labels and goto break on LF-only files
sed -i 's/\r*$/\r/' "$tmp/pvefix.cmd"

"$tool" -quiet -J -r -V PVEFIX -o "$out" "$tmp/pvefix.cmd"
echo "$out"
echo "upload: PVE GUI > ISO storage > ISO Images > Upload, then: qm set VMID --ide2 STORAGE:iso/pvefix.iso,media=cdrom"
