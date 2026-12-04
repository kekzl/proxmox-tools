#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Raphael Friedmann
# Lints in Docker: ruff (rules in ruff.toml) on the tools, lib and tests; shellcheck on the shell scripts.
# The tools have no .py extension, so they are passed by name.
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm -v "$PWD":/src:ro -w /src ghcr.io/astral-sh/ruff:0.17.6 check --no-cache \
  pvesnap pvedisk pvebackup pvenode pverestore pvevm pvelint lib tests tests/fake_pvesh tests/fake_pvesm
docker run --rm -v "$PWD":/mnt:ro koalaman/shellcheck:v0.11.0 scripts/*.sh winre/build-iso.sh
