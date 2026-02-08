#!/bin/bash

echo "=== Pi Mono Docker Workspace Environment Test ==="
echo ""

# Test package managers
echo "Testing package managers..."
echo "- Linuxbrew: $(brew --version 2>/dev/null || echo 'Not found')"
echo "- Nix: $(nix --version 2>/dev/null || echo 'Not found')"
echo "- Flatpak: $(flatpak --version 2>/dev/null || echo 'Not found')"
echo "- Snap: $(snap --version 2>/dev/null || echo 'Not found')"
echo "- AppImageLauncher: $(which appimagelauncher 2>/dev/null || echo 'Not found')"
echo ""

# Test mise
echo "Testing mise..."
echo "- mise version: $(mise --version 2>/dev/null || echo 'Not found')"
echo "- Node.js: $(node --version 2>/dev/null || echo 'Not found')"
echo "- uv: $(uv --version 2>/dev/null || echo 'Not found')"
echo "- jj: $(jj --version 2>/dev/null || echo 'Not found')"
echo ""

# Test pi-mono
echo "Testing pi-mono..."
echo "- pi-mono version: $(pi-mono --version 2>/dev/null || echo 'Not found')"
echo ""

# Test workspace
echo "Testing workspace..."
echo "- Workspace directory: $(ls -la /workspace 2>/dev/null || echo 'Not accessible')"
echo ""

echo "=== Environment Test Complete ==="
echo ""
echo "If all tools are found, the environment is ready to use!"