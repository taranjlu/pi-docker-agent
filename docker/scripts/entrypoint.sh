#!/bin/bash
set -e

# Start Nix daemon in background
/nix/var/nix/profiles/default/bin/nix-daemon > /dev/null 2>&1 &

# Initialize Flatpak remotes if not already configured
flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo 2>/dev/null || true

# If running as root and a command is provided, run it
# Otherwise, pass through to the next command
exec "$@"
