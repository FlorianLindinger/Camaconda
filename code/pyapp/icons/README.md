# icons

The images of your app: the window and taskbar icon, and the icons of the shortcuts Setup makes.
The generator uses `icon.png` as the base for every `.ico` here.

**Change the icons:** replace `icon.png` with your picture (keep the name; best square and at
least 256 × 256 pixels; a picture that is not square keeps its proportions), double-click `regenerate icons.cmd`, then run Setup again
(`Setup - run first and after folder move.cmd` in the project folder) so the shortcuts show
the new icons. Commit the `.ico` files together with `../generated/auto_generated_icons.json`
(it exists for icons made with your own base image, symbol or tile).

| File | Where it is shown |
| --- | --- |
| `icon.png` | Not shown itself: the picture every `.ico` below is made from. Without it, or while it is still the template's picture, the template's own default image is used. |
| `icon.ico` | The app: its window, the taskbar, and the start, No-Terminal and Browser shortcuts. Your picture as it is. |
| `success.ico` | The window after the program ended normally. |
| `failure.ico` | The window after an error, a crash or Ctrl+C. |
| `settings.ico` | The Settings shortcut. |
| `stop.ico` | The STOP shortcut. |
| `log.ico` | The Logs shortcut. |
| `crash_log.ico` | The Crash-Logs shortcut. |
| `open_code.ico` | The Edit-Code shortcut. |
| `folder.ico` | The Folder shortcut (`open_folder_path`). |
| `help.ico` | The Help shortcut (`help_url_or_path`). |
| `symbol_tile.png` | The tile behind the symbols of all icons but `icon.ico`. |
| `regenerate icons.cmd` | Builds the `.ico` files from `icon.png`, the overlay symbols and the tile. |

## Overlays

Every icon but `icon.ico` is your picture with a small symbol on top (sliders, a stop sign, a
check mark, ...), so the shortcuts can be told apart. The symbol sits on a dark tile, which the
generator adds. Settings, Stop, Logs, Crash-Logs, Edit-Code, Folder and Help show the same symbols
in the jump list, there without the tile.

To change one symbol, replace its `*_symbol.png` in this folder with a PNG with a transparent
background. Keep the file name. For example, replace `folder_symbol.png` with a camera
symbol for a captures folder. Run `regenerate icons.cmd`, then run Setup to refresh the
shortcuts and jump list. The jump list shows the replacement symbol on its own.

**Keep the style of the other symbols:** the generator does the layout, so any size works: it cuts
off the transparent border, then centers and scales the symbol on the tile. You only draw the symbol:

- No tile or background of your own: it would end up on the tile.
- One simple shape, square or nearly so, about 256 × 256 pixels. It has to be clear at 16 pixels.
- One or two bright, flat colors, such as yellow `#F8D060`, blue `#70C8F8`, green `#84F48C` or orange
  `#FC9838`. Dark colors disappear on the dark tile.
- A dark outline (`#18243A`, about 10 of 256 pixels), so the symbol also stands out in a light jump list.

**Change the tile:** replace `symbol_tile.png` (square, transparent outside the tile) and regenerate. All
icons then use yours. Delete it to get the bundled tile back. `icon_symbol_tile = False` in
`developer_settings.py` shows the symbols without a tile; `icon_symbol_tile_fill` (0.9 by default) is
how much of the tile's width or height the symbol fills.

An untouched starter PNG or a missing file uses PyApp's bundled symbol. Delete your replacement
and regenerate to restore that symbol. The symbol's size is `icon_symbol_size` in
`developer_settings.py` (the share of the icon's width and height, 0.6 by default). Its position is in
`SUB_ICONS` in `../DONT_CHANGE/pyapp_settings.py`, for example `"settings": "bottom right"`
(`"top"`, `"center"`, `"center left"`, ...); `None` makes that icon without a symbol.

## Jump list icons

The other entries of the taskbar button's right-click menu have a starter of their own. Replace
it the same way and run Setup; `regenerate icons.cmd` is not needed, no shortcut uses them.

| File | Jump list entry |
| --- | --- |
| `minimize_to_tray_symbol.png` | Minimize to tray |
| `always_on_top_symbol.png` | Always on top (on/off) |
| `restart_symbol.png` | Restart |
| `project_folder_symbol.png` | Open app folder (otherwise Explorer's icon) |
| `report_problem_symbol.png` | Report a problem |
| `request_feature_symbol.png` | Request a feature |
| `check_for_updates_symbol.png` | Check for updates |
| `change_version_symbol.png` | Change version |

The launch modes show `icon.ico`; add `terminal_symbol.png`, `no_terminal_symbol.png` or
`browser_terminal_symbol.png` to give one its own picture. Delete a replacement and run Setup to
get the bundled icon back. Compiled programs use your pictures too.

## Your own icon for one case

Replace that `.ico` with your own and keep its name. The generator remembers which icons it made
(in `../generated/auto_generated_icons.json`): those it updates without asking; before it
replaces an `.ico` you placed yourself, it asks, icon by icon. Answer no to keep yours; to go
back to the generated one, answer yes, or delete your `.ico` and regenerate.

## How the icons are made

Each `.ico` holds 256, 128, 64, 48, 32, 24 and 16 pixel images, the sizes Windows uses for
shortcuts, Explorer and the taskbar at the usual display scalings. They are scaled down from
`icon.png` by averaging; from 48 pixels down this happens in linear light, and 32 pixels and
below are sharpened a little, so small icons stay crisp. A simple picture with bold shapes and
strong contrast still looks best when small. The generator uses what Windows has built in; no
image library is installed.
