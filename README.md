# Radar 360 firmware mods (GeekMagic radar21en)

Binary patches for the stock **V0.4.41** firmware of the GeekMagic **Radar 360**: an ESP32-S3 ADS-B / weather radar with a round 360×360 LVGL display. There is no source code, so every mod is hand-assembled Xtensa code. The builder patches it into the original app image and re-signs the image (checksum + SHA-256), so the device's local OTA accepts it.

![Home Assistant dashboard (layout preview)](docs/ha_dashboard_preview.png)

## Mods

| Flag | What it does |
|---|---|
| *(always)* | **3rd page**: long press / auto-switch cycles Flight → Weather → Home Assistant → Flight |
| `--ha-dashboard --ha-token-file=FILE [--ha-url=URL]` | Home Assistant **energy dashboard** on the 3rd page: model house with solar panels, battery (SOC gauge), grid pylon and home usage, glowing cables with flowing dots showing power direction and size. Without this flag the page shows a placeholder |
| `--cycle-short` | adds **5 / 10 / 15 s** to *Auto-switch screens* (settings sanitizer, switch timer, web form + its validation) |
| `--long-press-ms=N` | button hold time for switching pages (stock 1800 ms; `900` = half) |
| `--wx-colors` | weather radar: **snow** in lavender → violet (RainViewer snow mask on), **hail-strength** cores (≥ 55 dBZ) in magenta; rain keeps its colours |
| `--no-attribution` | removes the map credit texts from the radar page |
| `--no-live` | removes the "Live" status pill on the radar page |
| `--card-on-press` | big selected-aircraft card only after the first short press; nothing selected when returning to the radar page |
| `--mil-heli-colors` | military aircraft blue (readsb `dbFlags`), helicopters lavender |
| `--long-trails` | longer flight-path trail behind aircraft (point spacing `TRAIL_SPACING`, 32 px) |
| `--long-heading-line` | longer speed line *in front of* aircraft (not used in the usual build) |

Weather radar colours with `--wx-colors` (rendered from RainViewer's Universal Blue table through the same maths as the firmware):

![Weather radar colours](docs/wx_colors_legend.png)

## Not in this repo (on purpose)

- **No firmware binaries.** The stock firmware belongs to GeekMagic. You need the app image from your own device (see below).
- **No flash dumps.** A full dump contains your Wi-Fi credentials and map API keys (NVS).
- **No Home Assistant token.** Keep it in a local `hakey.txt` (ignored by git).
- ⚠️ Every image built with `--ha-dashboard` **contains the token**, so never publish such a `.bin`. `.gitignore` blocks `*.bin` and `hakey.txt`.

## Requirements

- Python 3.10+ (standard library only; `tools/ha_mock.py` needs Pillow)
- The stock app image **radar21en V0.4.41**, SHA-256 `6e9ef775c418b348305d33c68446f81ed5e22993bd40592df17cef472cce8382`. The builder refuses anything else.
- For the first dump: a 3.3 V USB-UART adapter on the 6-pin P1 header (pinout in [docs/firmware-notes.md](docs/firmware-notes.md))

## 1. Get the stock image

```sh
# download mode: IO0 -> GND, power on (or tap EN), release
python -m esptool --port COMx --baud 921600 read_flash 0 0x1000000 radar_full_16MB.bin
python3 tools/radar_fw_analyze.py radar_full_16MB.bin extracted/
# extracted/ota_X_app_image.bin with the SHA-256 above is the stock V0.4.41 app
```

Keep the full dump as a backup. `esptool write_flash 0 radar_full_16MB.bin` restores the device completely.

## 2. Build

```sh
python3 tools/build_ha_page.py \
  --no-attribution --no-live --card-on-press --mil-heli-colors --long-trails \
  --cycle-short --long-press-ms=900 --wx-colors \
  --ha-dashboard --ha-token-file=hakey.txt --ha-url=http://<home-assistant>:8123/api/template \
  stock-0.4.41.bin radar21en-V0.4.41-allmods-ota.bin
```

The build is deterministic. It prints the cave usage and the addresses of all inserted functions.

## 3. Flash

Upload the `.bin` in the device's web console (firmware update). The console's API endpoint is `POST /api/ota` with the raw image. App rollback is enabled: if a new image crashes during its first boot, the bootloader returns to the previous one. If that happens, the serial log (P1, 115200 baud) shows the crash address.

Keep *"Check for updates once after startup"* off. A remote OTA would replace the mods with stock firmware.

## Home Assistant dashboard

- Polls `POST /api/template` every 5 s, **only while the page is shown**. The template is in `tools/ha_template.py`, the entity IDs are at the top of it.
- The template returns `solar, grid (+import), SOC, consumption, battery (+discharge)` in W. kW sensors are converted. The grid/battery sign convention is detected from the energy balance.
- `/api/template` needs a long-lived token of an **admin** user. After a 401/403 the device stops polling until the next reboot, so it can't trigger HA's IP ban.
- Layout and colours are in `tools/ha_layout.py`. `python3 tools/ha_mock.py out.png` renders a preview.
- Status line on the page: *Connecting… / Home Assistant offline / HA token rejected (401) / Home Assistant error N*.

## Repository layout

| Path | |
|---|---|
| `tools/build_ha_page.py` | the builder (all mods, patch sites, image re-signing) |
| `tools/ha_dash.py`, `ha_layout.py`, `ha_template.py`, `ha_mock.py` | dashboard code generator, geometry, HA template, PNG preview |
| `tools/xasm.py` | small two-pass Xtensa (windowed ABI) assembler with branch relaxation |
| `tools/xt.py` | ESP32-S3 Xtensa disassembler + image / xref helpers |
| `tools/radar_fw_analyze.py`, `radar_fw_rehash.py` | flash-dump analyzer / partition extractor, checksum + SHA re-signer |
| `tools/dev/` | quick disassembly helpers (`RADAR_APP=stock.bin python3 tools/dev/disasm_func.py 0x4201a284`) |
| `docs/firmware-notes.md` | reverse-engineering notes: memory map, symbols, patch sites, pitfalls |

## Notes for patch authors

- New code lives in a cave appended to the IROM segment (from `0x4211C9B8`, hard limit `0x42120000`). IROM is only readable via `l32r`, so strings for LVGL must be in DROM or RAM; the dashboard copies its data to RTC slow memory at boot.
- **Windowed ABI:** in a function called with `call8` and `entry a1, N`, the bytes `[a1+N-32, a1+N)` are reserved for register-window spills. Locals and outgoing stack arguments must stay below `a1+N-32`. Breaking this crashes the device in very confusing ways.
- After every change, check the output with `tools/xt.py`. The image is re-hashed automatically.

## Disclaimer

Unofficial and not affiliated with GeekMagic. Modifying firmware can make the device unusable. You do this at your own risk. Keep your flash dump.
