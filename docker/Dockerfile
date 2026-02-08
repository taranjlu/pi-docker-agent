# syntax=docker/dockerfile:1


####################################################################################################
# base
####################################################################################################


ARG ARCHLINUX_VERSION=base-20260201.0.486523
FROM archlinux:${ARCHLINUX_VERSION} AS base

RUN --mount=type=cache,target=/var/cache/pacman/pkg,sharing=locked \
    pacman -Syu --noconfirm && \
    pacman -S --noconfirm \
    base-devel \
    curl \
    flatpak \
    fuse2 \
    git \
    sudo

RUN useradd -m -s /bin/bash -U pi && \
    echo 'pi ALL=(ALL) NOPASSWD: ALL' >> /etc/sudoers

SHELL ["/bin/bash", "-c"]
USER pi
WORKDIR /home/pi
ENV HOME=/home/pi
ENV PATH="/home/pi/.local/bin:${PATH}"


####################################################################################################
# linuxbrew
####################################################################################################


FROM base AS linuxbrew

RUN set -e && \
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" && \
    eval "$(/home/linuxbrew/.linuxbrew/bin/brew shellenv)"


####################################################################################################
# nix
####################################################################################################


FROM linuxbrew AS nix

RUN set -e && \
    curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix | sh -s -- install --no-confirm


####################################################################################################
# yay
####################################################################################################


FROM nix AS yay

RUN cd /tmp && \
    git clone https://aur.archlinux.org/yay.git && \
    cd yay && \
    makepkg -si --noconfirm && \
    cd /tmp && \
    rm -rf yay


####################################################################################################
# mise
####################################################################################################


FROM yay AS mise

RUN curl -LsSf https://mise.run | sh


####################################################################################################
# pi-agent
####################################################################################################


FROM mise AS pi-agent

RUN set -e && \
    mise install node@latest && \
    mise use --global node@latest

RUN eval "$(mise activate bash)" && \
    npm install -g @mariozechner/pi-coding-agent


####################################################################################################
# tools
####################################################################################################


FROM pi-agent AS tools

RUN set -e && \
    mise install uv@latest && \
    mise install jj@latest && \
    mise install fd@latest && \
    mise install ripgrep-all@latest

RUN set -e && \
    mise use --global uv@latest && \
    mise use --global jj@latest && \
    mise use --global fd@latest && \
    mise use --global ripgrep-all@latest

USER root
RUN --mount=type=cache,target=/var/cache/pacman/pkg,sharing=locked \
    pacman -Syu --noconfirm && \
    pacman -S --noconfirm \
    tree
USER pi


####################################################################################################
# final
####################################################################################################


FROM tools AS final

ENV XDG_CONFIG_HOME="${HOME}/.config"
ENV XDG_DATA_HOME="${HOME}/.local/share"
ENV XDG_CACHE_HOME="${HOME}/.cache"
ENV GIT_CONFIG_GLOBAL="${XDG_CONFIG_HOME}/git/config"
ENV PI_CODING_AGENT_DIR="${XDG_CONFIG_HOME}/pi/agent"

COPY --chown=pi:pi ./config/bash/.bashrc "${XDG_CONFIG_HOME}/bash/bashrc"
COPY --chown=pi:pi ./config/jj/config.toml "${XDG_CONFIG_HOME}/jj/config.toml"
COPY --chown=pi:pi ./config/git/gitconfig "${XDG_CONFIG_HOME}/git/config"

# Source XDG-compliant bashrc from ~/.bashrc
RUN echo 'source "${XDG_CONFIG_HOME}/bash/bashrc"' > "${HOME}/.bashrc"

# Copy and set up entrypoint script
USER root
COPY ./scripts/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh
USER pi

# Create shared workspace directory in user home
RUN mkdir -p $HOME/workspace

# Expose workspace directory for bind mounting
VOLUME ["${HOME}/workspace"]

# Set entrypoint and default command
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["/bin/bash"]
