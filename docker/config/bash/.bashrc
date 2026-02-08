export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
export XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"

export PATH="$HOME/.local/bin:$PATH"

eval "$($HOME/.local/bin/mise activate bash)"

# Initialize Linuxbrew
eval "$(/home/linuxbrew/.linuxbrew/bin/brew shellenv)"

# Source Nix initialization
if [ -e /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh ]; then
  source /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
fi

# Initialize Nix daemon if not already running
if ! pgrep -x "nix-daemon" > /dev/null; then
  sudo /nix/var/nix/profiles/default/bin/nix-daemon > /dev/null 2>&1 &
fi

# Initialize Flatpak remotes if not already configured
if [ ! -d /var/lib/flatpak/repo ]; then
  sudo flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo 2>/dev/null || true
fi
