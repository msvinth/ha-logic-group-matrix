# Logic Group Matrix for Home Assistant

Add four RGB backlight entities per MATRIX ZDB5100, a **Matrix Tile** and a
compact **Entities** row. Both dashboard controls show the backlights even
when the room light is off. They control the existing Fibaro dimmer, never
the LEDs.

This integration targets **Home Assistant Core 2026.12.3**, its built-in
Fibaro integration and `pyfibaro` 0.8.6. No extra hub credentials, polling,
Python packages, npm install or frontend build are required. It uses internal
Fibaro APIs and HA's `ha-entity-toggle`; recheck compatibility after HA upgrades.

## Install with Marketplace (formerly HACS)

1. Confirm the built-in **Fibaro** integration is loaded.
2. Open **Settings → Marketplace → Add from link**. Connect GitHub if prompted.
   Paste `https://github.com/msvinth/ha-logic-group-matrix` and choose **Add**.
   If asked for the type, choose **Integration**, not Dashboard.
3. Select **Logic Group Matrix → Install**. Restart Home Assistant if prompted.
4. Open **Settings → Devices & services → Add integration**, choose **Logic
   Group Matrix** and select your existing Fibaro hub. Refresh the browser.

The integration registers the bundled icons, tile and row automatically. No separate
resource or `www` copy is needed. Updates use the same Marketplace entry.
If upgrading from the manual 0.1.0 installation, remove the old
`/local/matrix-entity-row.js` dashboard resource before refreshing.

For an offline install, copy only
[custom_components/logic_group_matrix](custom_components/logic_group_matrix)
to `/config/custom_components/logic_group_matrix`, restart HA and follow step 4.

## Automation blueprint: Sunset to sunrise

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmsvinth%2Fha-logic-group-matrix%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fmatrix_sunset.yaml)

Turn on idle button LEDs at sunset and turn them off at sunrise. Home Assistant
uses its configured location, not a light sensor or fixed hours. Button press
colors and room lights stay independent. Requires Logic Group Matrix **0.4.0+**
and extended LED control (parameter 10 = 1).

1. Import the [blueprint](blueprints/automation/matrix_sunset.yaml) once.
2. Under **Settings → Automations & scenes → Blueprints**, choose **Matrix –
   Sunset to sunrise**. Select Matrix buttons, areas or labels and set the night
   brightness. White is the default; change the color under **Advanced**.
3. Save one automation per group that needs a different brightness or color.
   Avoid overlapping targets. Choose **Run actions** once to apply the current
   period immediately, or wait for sunset, sunrise or a Home Assistant restart.

Blueprints are separate from Marketplace updates. Use **Re-import blueprint**
on the Blueprints page to update all automations based on this file.

## Automation blueprint: Electricity price indicator

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmsvinth%2Fha-logic-group-matrix%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fmatrix_electricity_price.yaml)

Import the [blueprint](blueprints/automation/matrix_electricity_price.yaml),
choose a Matrix switch and the **hourly** Energi Data Service price sensor,
then save and **Run actions**. Requires Logic Group Matrix **0.4.0+** and
extended LED control. Exclude this switch from other idle color schedules.
Press feedback and room lights are unchanged.

| Left | Right |
| --- | --- |
| 1 · Current hour | 2 · Next hour |
| 3 · In two hours | 4 · In three hours |

Green means the lower 30% of prices, red the upper 30%, and yellow the middle.
These are relative ranks, not fixed price limits. Ties share the average rank.
Adjust the thresholds under **Advanced**. Missing hours show dim amber.

The automation reads timestamped `hour` and `price` values from `raw_today`.
It includes `raw_tomorrow` only when `tomorrow_valid` is true and entries
match tomorrow's local date. There is no fixed publication time. It updates
on sensor changes (including attributes), on the hour and at HA startup.
Use a sensor configured for hourly prices, not quarter-hourly intervals.

## Dashboard

### Automatic area tiles

Each Matrix backlight has a default four-square icon. The filled square marks
its physical position (1 and 2 across the top, 3 and 4 below). Home Assistant
colors the icon for that one light and keeps its usual slider and actions.
No dashboard edits are required. After an upgrade restart HA and refresh your
browser. If an entity already has a custom icon, clear that override to see the
new default, or select `lgmatrix:button-1` through `lgmatrix:button-4` manually.

### Matrix Tile for editable dashboards

Choose **Add card → Matrix Tile** and pick the original Fibaro room dimmer.
Alternatively use a manual card, replacing `light.room_spots` with your dimmer:

```yaml
type: custom:matrix-tile
entity: light.room_spots
name: Lys
```

The icon shows all four LED colors. Tap it to toggle the room light, tap the
name or state for more info, or move the slider to dim the room (zero turns
it off). The default size in a Sections dashboard is six columns by two rows.
This card does not replace the four individual tiles in generated areas.

### Compact Entities row

Use the same room dimmer in an Entities card:

```yaml
type: entities
show_header_toggle: false
entities:
  - type: custom:matrix-entity-row
    entity: light.room_spots
    name: Lys
    order: [1, 2, 3, 4]
```

For both controls, `name` and `order` are optional. `order` lists endpoint numbers in top-left,
top-right, bottom-left, bottom-right order. A diagonal mark means missing or
unavailable, not off. If you rename the dimmer entity ID, reload **Logic Group
Matrix** to refresh the association and edit the row's `entity`.

## What the companion does

- Groups enabled devices by Logic Group parent, requiring exactly four color
  controllers on endpoints 1–4 and one dimmer on endpoint 5. Skips incomplete
  or ambiguous groups. It does not change Z-Wave parameters. Discovery is
  read-only; a previously timed color may be due for restoration on startup.
- Adds **Backlight 1** through **Backlight 4** to each matching parent. Existing
  Fibaro entities are untouched. Use the new entities for LED actions. These
  are real lights: check any automations targeting all lights or an entire
  area if you don't want them to include backlights.
- Uses the raw Fibaro `color` string, not `state`, `value` or `colorComponents`.
  Black is off. RGB `(2,2,2)` is dim white, not off. Brightness is the highest
  RGB channel and HA receives a normalized color. A brightness command scales
  the channels rather than calling `setValue`. The last non-black color is
  remembered in memory; an initially black light defaults to white on turn-on.
- Subscribes to Fibaro device changes and shows accepted commands optimistically.
  The display reflects the last known color, not an optical reading. Local
  button-press effects and changes not reported by HC3 may not be visible.

### Actions

For everyday use, open the button's **Backlight** light in Home Assistant
and choose a color or move the brightness slider. No extra setup is needed.

In the automation editor, search for **Logic Group Matrix**:

| Action | Use it to |
| --- | --- |
| Set button color | Pick a color and optionally adjust brightness. |
| Show a temporary color | Choose a color and how many seconds to show it. Leave the duration blank to keep it until cleared. |
| Clear temporary color | Return to the latest regular color. |
| Blink a Matrix backlight | Flash a color briefly, then return to the previous indication. |

Select individual Matrix lights or assign a Home Assistant label to several
of them and use that label as the target. A color chosen while a temporary
color is showing takes effect when the temporary color ends.

<details>
<summary>Advanced settings and YAML examples</summary>

Replace the example target below with a **new Matrix backlight**, not the
original Fibaro LED entity. Use ordinary `light.turn_off` to send black.

```yaml
action: light.turn_on
target:
  entity_id: light.example_backlight_1
data:
  rgb_color: [0, 0, 255]
  brightness: 64
```

**Set button color** defaults to `direct` (Now). Under **Advanced**, choose
`active` (When active) or `passive` (When idle) to set those colors independently.
The switch's own indication settings determine when it uses each one. The
active setting does not turn on the LED in the dashboard. The idle setting
becomes the regular color. Omit `brightness` to send the exact RGB channels;
otherwise the brightest channel is scaled to `brightness` (0–255).

```yaml
action: logic_group_matrix.set_backlight
target:
  label_id: example_buttons
data:
  rgb_color: [0, 100, 255]
  mode: passive
  brightness: 12
```

Active and idle colors, temporary colors and blinking require extended LED
control (parameter 10 = 1). **Show a temporary color** accepts a `key`
(default `default`) so different automations can be cleared independently.
Reusing a key replaces its color and timer. Highest `priority` wins (0–100,
default 50), with the newest winning a tie. Lower priorities still expire
while hidden. Set `interval` only if the temporary color should blink.

```yaml
action: logic_group_matrix.override
target:
  entity_id: light.example_backlight_1
data:
  rgb_color: [64, 16, 0]
  duration: 30
  key: reminder
  priority: 60
```

```yaml
action: logic_group_matrix.clear_override
target:
  entity_id: light.example_backlight_1
data:
  key: reminder
```

When parameter 10 reports `1`, the light also offers a five-second **Blink**
effect. For a custom duration use:

```yaml
action: logic_group_matrix.blink
target:
  entity_id: light.example_backlight_1
data:
  rgb_color: [127, 0, 0]
  interval: 0.5
  duration: 5
```

`interval` is the time in seconds for **each** on or off phase (0.1–1.5 in
0.1 steps). For `blink`, `duration` is 1–300 seconds. The fourth channel requests
[native blinking](https://logic-group.dk/forstaa-den-udvidede-lysdiodestyring-i-matrix-zdb5100-elementor/).
The Blink effect temporarily takes precedence over named colors. Ordinary
light controls cancel that effect, not named overrides. Clear a named override
with its key. A different direct color reported by the hub supersedes overrides.

The integration paces commands per hub (at least 100 ms between requests)
and skips unchanged colors. Changes to active and idle colors are deferred
until the last override ends. The attributes `matrix_active_rgb` and
`matrix_passive_rgb` show the last known settings, not measured light levels.

Home Assistant saves requested colors and expiration times with its restore
state. On a normal restart the integration resumes matching overrides and
restores expired ones when the device is available. Unexpected power loss
can lose recent changes. A failed timed restore is retried with increasing
delays. If necessary, clear the temporary color and choose a steady color.

</details>

## Checks

Run `python3.13 -B -m unittest discover -s tests -v` for offline tests with a
simulated HA runtime and transport. Open [tests/row.html](tests/row.html) in a
browser for offline previews and checks of the position icons, tile and row
with simulated lights and a stand-in toggle.

For a first live check, compare one switch with the four new backlights.
Record its original color, try a low-intensity color and restore it. Check the
row toggle against the room light, then try a short blink and verify restoration.
Keep a known steady color handy until confirmed on hardware.
