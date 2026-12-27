FROM node:24-bookworm
RUN mkdir -p -m 755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/gh.gpg \
 && chmod go+r /etc/apt/keyrings/gh.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/gh.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/gh.list \
 && apt-get update && apt-get install -y --no-install-recommends \
      gh git python3 python3-venv python3-pip build-essential jq ripgrep sqlite3 golang \
 && rm -rf /var/lib/apt/lists/*
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
ARG CLAUDE_VERSION=latest
RUN npm install -g @anthropic-ai/claude-code@${CLAUDE_VERSION} && claude --version
COPY . /opt/software-factory
RUN mkdir -p /data /shared/inbox && chown -R node:node /data /shared
# The container is the sandbox, so agents run without permission prompts inside it.
ENV FACTORY_CLAUDE_ARGS=--dangerously-skip-permissions DISABLE_UPDATES=1 NODE_USE_ENV_PROXY=1 \
    CLAUDE_CODE_RETRY_WATCHDOG=1 CLAUDE_CODE_RETRY_WATCHDOG_USAGE_LIMIT_RECHECK_MS=900000 \
    CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 FACTORY_USAGE_FILE=/data/usage.json \
    GIT_AUTHOR_NAME="Software Factory" GIT_AUTHOR_EMAIL=factory@homelab.invalid \
    GIT_COMMITTER_NAME="Software Factory" GIT_COMMITTER_EMAIL=factory@homelab.invalid
USER node
WORKDIR /data
CMD ["python3", "-u", "/opt/software-factory/homelab/runner/runner.py"]
