#!/bin/sh
# Generate the pixi CMake profile fragments on every environment activation.
# Activation hooks are sourced, so never fail the caller's shell on errors.
if command -v python >/dev/null 2>&1; then
    python "${PIXI_PROJECT_ROOT:-.}/scripts/pixi_profile.py" --quiet || true
fi
