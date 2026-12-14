# Plugin template

Copy this folder, rename it, change `id`, `name` and `author` in `plugin.json`, and start coding.
The full guide is `docs/PLUGINS.md` in the Siccora Launcher repository.

Quick loop while developing:

1. Launcher → Settings → Plugins (experimental) → turn on **Use plugins** and **Developer mode**.
2. **Load folder …** → pick this folder. Your plugin appears in the sidebar marked **DEV**.
3. Edit files, then switch to another page and back – the launcher reloads your plugin.
4. When it's ready: `python packaging/pack_plugin.py <your-folder>` creates `<id>-<version>.scplugin`.
