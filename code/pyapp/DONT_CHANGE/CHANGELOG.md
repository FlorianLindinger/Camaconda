# PyApp-Template launcher changelog

What changed for people who update their apps. [Versions](README.md#versions) explains the numbers.

## unreleased

## 1.1.0 - 2026-12-19

Replace `DONT_CHANGE`, and then:

1. If your `developer_settings.py` has `icon_symbol_size = 0.4`, change it to `0.6` (see below).
2. Optional: rename the Setup file to `Setup - run first and after folder move.cmd`. The old name keeps working.

To get the new icons, run `code/pyapp/icons/regenerate icons.cmd` and then Setup.

- **Changed meaning:** `icon_symbol_size` is now the share of the icon's width and height, not of its
  area. The new default is `0.6`; `0.63` keeps the old size. For another value, use its square root. Your
  existing icons only change when you regenerate them.
- **New name:** the Setup file is now `Setup - run first and after folder move.cmd` (before: `... after moving
  folder.cmd`). Messages just say "Setup", so they fit both names.
- All shortcut icons now share one style: the generator puts every symbol on the same dark tile, the Help
  symbol and your own `*_symbol.png` files included. It also centers and scales them. A symbol of yours
  that already has a background now gets the tile behind it; use one with a transparent background.
- New optional file `code/pyapp/icons/symbol_tile.png`: replace it to change the tile of all icons.
- New setting `icon_symbol_tile` (default `True`): `False` shows the symbols without a tile.
- New setting `icon_symbol_tile_fill` (default `0.9`): how much of the tile the symbol fills.
- The GitHub workflows for apps use the newest `setup-uv` and `upload-artifact`.
- VS Code no longer reports problems in the launcher's copies of your app files (only new apps get this;
  for an existing one copy `files.associations` from the template's `.vscode/settings.json`).

## 1.0.0 - 2026-12-18

First public release.
