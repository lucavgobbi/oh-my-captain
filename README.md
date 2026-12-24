# oh-my-captain

Oh My Captain is a Claude Code plugin (and Codex skill) that coordinates a fleet of agents to execute a Jira-backed plan, delegating work to sub-agents or herdr-launched harnesses and verifying the results.

Run the tests from the repo root:

```sh
PYTHONPATH=scripts python3 -m unittest discover -s tests -v
```

## Install

Run the installer from the repo root. It links the skills into `~/.agents/skills` for Codex and asks before each step:

```sh
python3 scripts/install.py
```

Then, in Claude Code, install the plugin:

```
/plugin marketplace add <repo>
/plugin install oh-my-captain@oh-my-captain
```

The installer is idempotent: running it again after a successful install changes nothing. It never deletes a real directory; an existing copy is renamed to `<name>.bak-YYYYMMDD`.
