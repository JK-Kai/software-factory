# The factory on a homelab

An always-on runner and a phone-friendly page. You describe what you want, approve the user
stories it writes, and later review the pull requests.

| Container | Job | Can reach |
|---|---|---|
| `runner` | Claude Code, git, `gh`; adds projects, plans requests, works each project's queue every 5 minutes | Only the gate |
| `gate` | Forward proxy | Public internet, ports 80 and 443. Refuses private, LAN and Tailscale addresses |
| `web` | The page, on `127.0.0.1:8790`. Has no credentials; exchanges files with the runner | Nothing it needs |

## Set up

```bash
FACTORY_HOST=factory.example.internal bash homelab/setup.sh
```

It builds the containers, asks for a Claude token and a GitHub token, saves them in `homelab/.env`
(mode 600, not in git) and starts everything. Run it again to update or to replace a token.
`FACTORY_HOST` is the name your reverse proxy serves the page under. **The page has no login**, so
serve it only to a private network.

Then add a repository on the page. The factory opens a setup pull request with `factory/project.md`
and `factory/checks.sh` filled in. Read those two files: they decide what the agents may do and what
counts as passing. Work starts once you merge it.

## What to know

- Agents run without permission prompts. The container is what limits them: no Docker, no home
  folder, no local network. They do have both tokens and the public internet, so a malicious
  issue or dependency could misuse those. Limit the GitHub token to the factory's repositories, and
  protect their main branch so a pull request is required.
- Only people you trust should be able to add the `factory` label.
- `approval: auto` needs CI results, which fine-grained tokens can't read on some private
  repositories. The default, `human`, doesn't need them.
- Projects, plans and job files live in the `factory_data` volume.

```bash
docker compose -f homelab/compose.yaml logs -f runner   # what it is doing
docker compose -f homelab/compose.yaml stop             # turn it off
```
