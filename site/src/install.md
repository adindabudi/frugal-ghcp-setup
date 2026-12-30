# Install

<p class="lede">One plugin, <code>frugal</code>, holds everything the workflow needs. You need GitHub Copilot with agent mode, VS Code or Copilot CLI, git, and Python 3.8 or newer. The scripts use only Python's standard library; on Windows, install Python with <code>winget install Python.Python.3.12</code>.</p>

## 1. Install the plugin

**VS Code:** [Install `frugal`](https://vscode.dev/redirect?url=vscode%3A%2F%2Fchat-plugin%2Finstall%3Fsource%3Dadindabudi%252Ffrugal-ghcp-setup%26plugin%3Dfrugal). VS Code asks twice: once to add this repository's plugin marketplace, and once to install the plugin. To do it by hand, run **Chat: Open Customizations**, select **Browse**, **Configure Marketplaces** and **Add Marketplace**, enter `adindabudi/frugal-ghcp-setup`, then install `frugal` from **Browse**.

**Copilot CLI:**

```bash
copilot plugin marketplace add adindabudi/frugal-ghcp-setup
copilot plugin install frugal@frugal-ghcp-setup
```

**From a clone** (offline, or a fork): `copilot plugin marketplace add ~/frugal-ghcp-setup` gives the stable channel, like the commands above, and fetches the release from GitHub. To use the clone's own files, check out a release (`main` holds work that is not released yet) and install the plugin's folder:

```bash
git clone https://github.com/adindabudi/frugal-ghcp-setup ~/frugal-ghcp-setup
cd ~/frugal-ghcp-setup && git checkout "$(git describe --tags --abbrev=0)"
copilot plugin install ~/frugal-ghcp-setup/plugins/frugal
```

Copilot CLI warns that installs from a folder are deprecated; `copilot --plugin-dir ~/frugal-ghcp-setup/plugins/frugal` loads the folder for one session instead. In VS Code, run **Chat: Install Plugin from Source** and choose the clone's `plugins/frugal` folder.

The commands here and under [Channels and updates](#channels-and-updates) were tested with Copilot CLI 1.0.121 and 1.0.125. The VS Code steps follow the VS Code documentation.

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

## Channels and updates

Step 1 installs the **stable** channel: the latest release, which changes only when a new version is released. As with Copilot CLI itself, there are other channels, and you choose one with `#` after the repository's name:

| Channel | Marketplace to add | Version, for example | It changes |
| --- | --- | --- | --- |
| Stable | `adindabudi/frugal-ghcp-setup` | `0.2.0` | At each release |
| Prerelease | `adindabudi/frugal-ghcp-setup#prerelease` | `0.3.0-rc.1` | When a release candidate is cut, before it becomes stable |
| Nightly | `adindabudi/frugal-ghcp-setup#nightly` | `0.3.0-nightly.202612311900` | Each night that `main` changed and its tests passed |
| One version | `adindabudi/frugal-ghcp-setup#v0.1.2` | `0.1.2` | Never: for a workshop or a team that must not drift |

Every channel's marketplace is named `frugal-ghcp-setup`, so the plugins keep their names (`frugal@frugal-ghcp-setup`) and a project's settings (step 4) work with any channel. Copilot CLI holds one channel at a time. To switch, remove the marketplace and add the other one:

```bash
copilot plugin marketplace remove frugal-ghcp-setup --force   # also uninstalls its plugins
copilot plugin marketplace add adindabudi/frugal-ghcp-setup#nightly
copilot plugin install frugal@frugal-ghcp-setup
```

In VS Code, remove the marketplace in **Chat: Open Customizations**, add the one you want to `chat.plugins.marketplaces` in your settings, for example `"chat.plugins.marketplaces": ["adindabudi/frugal-ghcp-setup#nightly"]`, and install `frugal` from **Browse**.

To update within your channel:

```bash
copilot plugin marketplace update frugal-ghcp-setup   # fetch the channel's latest catalog
copilot plugin update --all
copilot plugin list                                   # the version you have
```

`/plugin` in Copilot CLI also shows when a newer version is available. To update at the start of every session instead, add the stable marketplace to `~/.copilot/settings.json` with `autoUpdate`:

```json
{
  "extraKnownMarketplaces": {
    "frugal-ghcp-setup": {
      "source": { "source": "github", "repo": "adindabudi/frugal-ghcp-setup" },
      "autoUpdate": true
    }
  }
}
```

In VS Code, run **Chat: Update Plugins**, or turn on `extensions.autoUpdate` to update plugins by themselves. What each release changed is on the [releases page](https://github.com/adindabudi/frugal-ghcp-setup/releases) and in `CHANGELOG.md`. This guide follows the latest stable release.

To remove a plugin, run `copilot plugin uninstall frugal@frugal-ghcp-setup`; in VS Code, it is under **Plugins** in **Chat: Open Customizations**.
