# Install

<p class="lede">One plugin, <code>frugal</code>, holds everything the workflow needs. You need GitHub Copilot with agent mode, VS Code or Copilot CLI, git, and Python 3.8 or newer. The scripts use only Python's standard library; on Windows, install Python with <code>winget install Python.Python.3.12</code>.</p>

## 1. Install the plugin

**VS Code:** [Install `frugal`](https://vscode.dev/redirect?url=vscode%3A%2F%2Fchat-plugin%2Finstall%3Fsource%3Dadindabudi%252Ffrugal-ghcp-setup%26plugin%3Dfrugal). VS Code asks twice: once to add this repository's plugin marketplace, and once to install the plugin. To do it by hand, run **Chat: Open Customizations**, select **Browse**, **Configure Marketplaces** and **Add Marketplace**, enter `adindabudi/frugal-ghcp-setup`, then install `frugal` from **Browse**.

**Copilot CLI:**

```bash
copilot plugin marketplace add adindabudi/frugal-ghcp-setup
copilot plugin install frugal@frugal-ghcp-setup
```

**From a clone** (offline, or a fork):

```bash
git clone https://github.com/adindabudi/frugal-ghcp-setup ~/frugal-ghcp-setup
copilot plugin marketplace add ~/frugal-ghcp-setup
copilot plugin install frugal@frugal-ghcp-setup
```

In VS Code, run **Chat: Install Plugin from Source** and choose the clone's `plugins/frugal` folder.

The commands were tested with Copilot CLI 1.0.105. The VS Code steps follow the VS Code documentation.

> [!TIP]
> In WSL (Windows Subsystem for Linux), open the project with VS Code's WSL extension and use Linux paths. Opened through the `\\wsl.localhost` share, the scripts and hooks run slowly, and the checks that run your tests do not start.

## 2. Check it

Open a **new** chat and type `/`. The list shows `prd-author`, `prd-to-release`, `change`, `fix-bug` and the other skills. If it does not, run **Chat: Open Customizations**, select **Plugins**, and turn `frugal` on. In Copilot CLI, `copilot plugin list` shows what is installed.

From now on, four short rules go with every request, and a guard checks each shell command the agent runs. Both come from the plugin: nothing is written into your project, and your own `.github/copilot-instructions.md` stays as it is. The skills run only when you type them. Nothing in `frugal` runs a command from the repository by itself; only `frugal-gate` does (step 3).

## 3. Optional plugins

| Plugin | When to add it |
| --- | --- |
| `frugal-extras` | Your spec is a PDF or Word file (`doc-to-md`), you need current library docs (`docs-lookup`), or you build from Figma frames (`figma-export`). The model can call these skills itself, so they add about 265 tokens to every request |
| `frugal-gate` | In a project you trust, the agent should not stop while a requirement has no test or a test fails. Its hook runs that project's tests as you, so turn it on per project (step 4) |

```bash
copilot plugin install frugal-extras@frugal-ghcp-setup
```

## 4. Set up a project for the team

Commit `.github/copilot/settings.json` in the project:

```json
{
  "extraKnownMarketplaces": {
    "frugal-ghcp-setup": {
      "source": { "source": "github", "repo": "adindabudi/frugal-ghcp-setup" }
    }
  },
  "enabledPlugins": {
    "frugal@frugal-ghcp-setup": true,
    "frugal-gate@frugal-ghcp-setup": true
  }
}
```

The first time Copilot CLI runs in the folder, it asks once whether you trust it, then installs these plugins; they stay off in other projects. In VS Code, install `frugal-gate` and turn it off; this file turns it on in this project only.

> [!WARNING]
> `frugal-gate` runs the project's `Test command:` and the `console` examples in its docs as you, without asking, whenever the agent stops after changing files other than Markdown. Turn it on only where you would run those commands yourself.

## 5. Without plugins

JetBrains IDEs, Visual Studio and Xcode do not load Copilot plugins. Copy the files into the project instead:

```bash
git clone https://github.com/adindabudi/frugal-ghcp-setup ~/frugal-ghcp-setup
cd /path/to/project
python3 ~/frugal-ghcp-setup/tools/frugal_init.py --use core,sdd,extras,guard --via files --done
```

`--dry-run` shows the changes first. `--done` adds four lines on when work counts as done to `.github/copilot-instructions.md` (about 130 tokens a request). `sdd` also installs the `trace-gate` stop hook, the same hook the `frugal-gate` plugin adds; `--no-gate` leaves it out. Use one route per project: plugins or files.

## Update or remove

```bash
copilot plugin update frugal@frugal-ghcp-setup      # or: copilot plugin update --all
copilot plugin uninstall frugal@frugal-ghcp-setup
```

In VS Code, both are in **Chat: Open Customizations**, under **Plugins**.
