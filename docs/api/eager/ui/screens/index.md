# eager.ui.screens

Composable `UINode`-based screens and the stack that manages them. `GameSession` registers the built-in screens as `"title"`, `"game_menu"`, `"save"`, `"load"`, `"preferences"`, `"history"`, `"extras"`, and `"confirm"` (the two save/load instances share `SaveLoadScreen` with different modes).

- **`ScreenManager`** — Registry and navigation stack: `register(screen)`, `show(name, session)`, `hide(session)` (returns to the previous screen on its history stack), `hide_all(session)`, `cancel(session)`, plus viewport, input dispatch, and `is_active` / `active_screen`. All screens inherit the `Screen` base (focus, hover/drag, keyboard navigation, viewport scaling).
- **`TitleScreen`** (`"title"`, non-dismissible) — Main menu: Start Game, Load Game, Preferences, Extras, Quit (with confirmation).
- **`GameMenuScreen`** (`"game_menu"`) — In-game pause menu: Resume, Save Game, Load Game, Dialogue History, Preferences, Main Menu (with confirmation), Quit Game.
- **`SaveLoadScreen`** (`"save"` / `"load"`) — Slot picker with Slots / Quick / Auto tabs, thumbnails, overwrite and delete confirmation, and paging on the Slots tab.
- **`PreferencesScreen`** (`"preferences"`) — Volume sliders, text speed, auto-forward time, and toggles for fullscreen, skip-unseen, autosave, and language/locale.
- **`HistoryScreen`** (`"history"`) — Scrollable dialogue backlog with per-entry voice replay (`[>]`) and click-to-rollback to that backlog entry.
- **`ExtrasScreen`** (`"extras"`) — Unlock gallery with CG Gallery (with preview), Music Room (play/stop), Scene Replay, and Achievements tabs, all driven by the session's `UnlockRegistry`.
- **`ConfirmModalScreen`** (`"confirm"`) — Reusable confirmation modal (`configure(message, on_confirm)`) for destructive actions such as quitting, returning to the title screen, and overwriting or deleting saves.

::: eager.ui.screens
