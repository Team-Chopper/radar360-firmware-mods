# Radar 360 (radar21en) — reverse-engineering notes

Reference for the stock firmware **V0.4.41** (build 441, ESP-IDF 5.5.0, LVGL v9) of the GeekMagic "Radar 360" and for the patches in this repo. All addresses are for that image (SHA-256 `6e9ef775c418b348305d33c68446f81ed5e22993bd40592df17cef472cce8382`).

## Device
- Round **360×360** display, ESP32-S3-WROOM-1 (N16R8: 16 MB flash, 8 MB PSRAM), board rev R V2.0. One button (polled on GPIO38), USB-C, IPEX + PCB antenna.
- **No flash encryption, no secure boot.**
- Web console: device IP / http://radar.local / AP http://192.168.4.1. API: `/api/status`, `/api/config`, `/api/config-form`, `/api/ota`, `/api/remote-ota`, `/api/reboot`, `/api/factory-reset` (`{"confirm":"RESET"}`), `/api/scan`, `/api/brightness`, `/api/time-defaults`, `/api/time-sync`.
- **Local firmware update** = POST raw `.bin` to `/api/ota`. Handler 0x4200f0d0 checks only the header, app-desc magic, project == `radar21en` and size ≤ 0x500000. No version or signature check.
- **App rollback is enabled** (otadata states VALID = 2): an image that crashes before it marks itself valid makes the bootloader fall back to the other slot. app_main 0x42002488 also counts panic/WDT resets in RTC 0x50000000 and disables mirror mode after 3 (`0x4201a64c(0)` → flag 0x3fc9cbe8).

## Flash layout (partition table @0x8000)
| Label | Type/Subtype | Offset | Size |
|---|---|---|---|
| (bootloader) | — | 0x0 | 0x58E0 used |
| nvs | data/nvs | 0x9000 | 0x6000 (`radar_cfg/settings`, Wi-Fi, API keys) |
| otadata | data/ota | 0xF000 | 0x2000 |
| phy_init | data/phy | 0x10000 | 0x1000 |
| ota_0 | app | 0x20000 | 0x500000 |
| ota_1 | app | 0x520000 | 0x500000 |
| storage | data/littlefs | 0xA20000 | 0x5E0000 (`map_0.bin`…`map_23.bin`) |

Segments: DROM 0x3c120020, DRAM 0x3fc9cb00, IRAM 0x40374000, **IROM 0x42000020 (ends 0x4211C9B8)**, IRAM 0x4037d3e4, RTC 0x50000000 (4 B, crash counter), RTC-fast 0x600fe000. The I/D MMU is shared and DROM starts in page 0x12, so IROM may grow up to **0x42120000**. IROM is only readable via `l32r`.

## P1 header (6-pin, left → right) and UART procedure
| 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|
| **GND** | **TX** (GPIO43) | **RX** (GPIO44) | **3.3V** | **IO0** (BOOT) | **EN** (reset) |

- Wiring: GND→GND, adapter TXD→P1 RX, adapter RXD→P1 TX. Power the board from USB-C, never also from 3.3 V.
- Download mode: IO0→GND, power on / tap EN→GND, release.
- Dump: `python -m esptool --port COMx --baud 921600 read_flash 0 0x1000000 radar_full_16MB.bin`; restore: `write_flash 0 radar_full_16MB.bin`.
- Boot log / panic trace: open the port at 115200 baud with IO0 not grounded.
- **Never** run `espefuse burn_*`.

## Firmware internals
**Display/UI module** (state ~0x3fca4c50): view `0x3fca4c67` (0 flight / 1 weather) · flight container `0x3fca4c74` · weather `0x3fca4c70` · network screen `0x3fca4c6c` · update screen `0x3fca4c68` · ready `0x3fca4c66` · setup mode `0x3fca4c60` · button flags: long press `0x3fca4c65`, short press `0x3fca4c64`, third gesture `0x3fca4c63` (→ 0x42011e50) · mirror mode `0x3fca4c62` (default ON).
- **Button**: task 0x42002750 polls GPIO38 every 15 ticks with a 60 ms debounce. A short press fires on release if held < 600 ms; a long press fires once held > 1799 ms (`movi a9, 1799` @0x420027ce). Events go to callback 0x4200242c (long → 0x3fca4c65, short → 0x3fca4c64).
- UI init 0x4201a670. LVGL timers:
  - 0x42019b44 (500 ms, frame 1216): short press → flight 0x420136e8 / weather 0x42016864; flight tick 0x420137ec; radar update only when the data counters change (@0x4201a05e).
  - 0x4201a284 (33 ms): long press + auto-cycle.
  - 0x42019a44 (100 ms): mirror frame.
- View helpers:
  - set_view 0x42019a78 (view≠0: hide flight, show weather; view 0: the reverse; unconditional)
  - stock toggle 0x4201a204 · auto-cycle 0x4201a4d9 · setup mode 0x420199b0 · view getter 0x4201a664
  - mirror dirty 0x42018d38 (snapshot + repaint) / 0x42018d48
- **Mirror mode**: the visible screen is a canvas. State 0x3fca4838: +0 root, +160 on, +161 snapshot-dirty, +162 repaint-dirty, +164 sweep angle. Frame fn 0x42018d58(overlay) runs from the 100 ms timer (overlay = flight view only), so the screen updates at most 10 fps:
  - it takes a snapshot (0x420284fc) only when +161 is set;
  - it restores the canvas from the snapshot;
  - it runs the **painter 0x42012b3c**, which returns early if the flight root is hidden;
  - it draws the sweep.
- The painter draws the status pill, aircraft count "%02u", trails + ghost trails, speed lines, ping blips, icons from `MARKER_COLORS[slot]`, helicopter rotor 0x420112b8, label cards 0x42011a54, and the selected leader/box.
- Network/data task 0x420078fc: HTTP GET into a ≤256 KB buffer (0x42006fac); ADS-B parse at 0x42007bd1 → 0x42003758, which cJSON-parses the **raw** API response (0x4201be14), so any API field (e.g. `dbFlags`) is reachable.
- Settings: global 0x3fca4900; get 0x42005674 / set 0x42005680; `active_screen` +132, `screen_cycle_seconds` +624. The interval is checked against 0/30/60/120/300 in **three** places, each recognisable by `movi aX, -300`:
  - boot sanitizer @0x42005585
  - 33 ms timer @0x4201a40d
  - web POST handler 0x4200f590 @0x4200f67a ("Invalid auto-switch interval")

  Interval = s·1000 ms; button use pauses switching for ≥ 120 s.
- **Weather radar overlay** (network task 0x420078fc): the RainViewer tile URL is `https://tilecache.rainviewer.com%s/256/%d/%.6f/%.6f/2/1_0.png` (DROM 0x3c120b70; colour scheme 2 = Universal Blue, the only scheme RainViewer still serves; options `{smooth}_{snow}`). The PNG is decoded (0x4202cca0), then resampled by nearest neighbour to a 360×360 ARGB8888 buffer (0x7e900 B). The pixel loop is 0x42008510–0x42008583: R/G/B/A are loaded at 0x42008561, packed and stored at 0x4200856d–0x42008581. RainViewer's colours are shown 1:1. The base map tile is decoded and tinted separately in 0x420089dc (512 px → 360×360 RGB565, dark/light theme).
- Web form HTML lives in DROM (auto-switch `<select>` @0x3c134ead). The JS treats settings generically (`ids=[…]`); validation happens in the C POST handler.
- Helpers: make_label 0x42010370 `(parent, text, x, y, w, color_hex, font[stack])` (long mode CLIP); flight label helper 0x420115c0; pill helper 0x420119c8 `(parent, x, y, w, h, bg, border[stack])`.
- **LVGL**:
  - Objects and flags: obj_create 0x4201c870 (halts if alloc fails), remove_style_all 0x42021f34, add_flag 0x4201c88c, remove_flag 0x4201c91c, set_pos 0x4201e3d8, set_width 0x4201e3f4, set_size 0x4201e45c, add_event_cb 0x4201dee8, screen_load 0x420251ec.
  - Background and border: bg_color 0x42022920, bg_opa 0x42022940, radius 0x42022ac4, clip_corner 0x42022ad8, border_width 0x4202299c, border_color 0x42022968, set_local_style_prop 0x42021ff0.
  - Text: text_align 0x42022ab0, text_color 0x42022a68, text_font 0x42022a88, label_create 0x4203c15c, label_set_text 0x4203c170 (copies the text), label_long_mode 0x4203c220.
  - Lines: line_width 0x42022a0c, line_rounded 0x42022a20, line_color 0x42022a34, line_opa 0x42022a54, line_create 0x4203ce00, line_set_points 0x4203ce14 (int32 x,y pairs; the array must stay valid).
  - Shadows: shadow_width 0x420229b0 / color 0x420229c4 / opa 0x420229e4.
  - Timer and colour: timer_create 0x4203052c `(cb, period_ms, user_data)`; color_hex 0x421129dc (colours are passed packed 0xRRGGBB). lv_malloc = system malloc 0x403869f4 (PSRAM-backed).
  - Draw: rect_dsc_init 0x42027828, draw_rect 0x42027908, label_dsc_init 0x42026a78, draw_label 0x42026af8, line_dsc_init 0x420275c8, draw_line 0x420275fc; canvas init_layer 0x420377b8.
- **esp_http_client**:
  - Functions: init 0x420740e0, set_method 0x42114570 (POST = 1), set_header 0x42073924, set_post_field 0x42074c3c (keeps the pointer), perform 0x420747c0, get_status_code 0x421145b8, cleanup 0x42073d80.
  - Config (≈156 B): url +0, method +72, timeout_ms +76, event_handler +92, buffer_size +100, buffer_size_tx +104, user_data +108, crt_bundle_attach +120.
  - The firmware's event handler 0x4200d580 appends ON_DATA to `user_data{buf, len, cap}` and NUL-terminates.
  - DROM strings: "Authorization" 0x3c125e7c, "Content-Type" 0x3c12107c, "application/json" 0x3c121068.
- **FreeRTOS/IDF**: xTaskCreatePinnedToCore 0x4038170c `(fn, name, stack_bytes, arg, prio, handle, core[stack])`, vTaskDelay 0x4037fd94, esp_timer_get_time 0x40377d04, esp_reset_reason 0x4207b7f4, 64-bit udiv 0x4000225c, snprintf 0x420ecf38, sscanf 0x420ed054. The CPU has MUL32/DIV32 (mull, quou, remu…).
- **Float/ROM**: __divsf3 0x40002274, fminf 0x42100dec, sinf 0x421006e8, cosf 0x421005d0, float→int 0x42117308; memcpy 0x400011f4, memset 0x400011e8, memmove 0x40001200, strcmp 0x40001230, qsort 0x40001488.
- **Fonts** (full ASCII): 11px 0x3c16bc44, 15px 0x3c16e0e4, 16px 0x3c170dcc, 17px 0x3c1656d0, 18px 0x3c161ed8, 21px 0x3c1635d8; symbols 0x3c166b60. Empty string 0x3c12d5ec.
- **cJSON**: Parse 0x4201be14, GetObjectItem 0x4201be50, IsNumber 0x4210ff3c, Delete 0x4201b8d8; item: type +12 (Number = 8), valueint +20, valuedouble +24. Status API: AddString 0x4201bf28, AddNumber 0x4201bea0, AddBool 0x4201be60.
- **RTC slow memory**: stock firmware uses only 0x50000000 (crash counter). Used by the mods:

  | Range | Use |
  |---|---|
  | 0x50000100–0x50000837 | dashboard blob |
  | 0x50001C00–0x50001DFF | dashboard UI/data/response |
  | 0x50001F00 | military flags, 32 B |
  | 0x50001F80 | card enabled |
  | 0x50001FE0 | HA page state |

  Contents are random at power-on, so the mods re-initialise them at every boot.

**Radar (flight) view**
- Create 0x42011ea0. State `FLIGHT_STATE` 0x3fca2d88:
  - +0 root, +4 map, +8 canvas, +12 "Map" status label, +16/+20 map credit labels
  - +24 status pill (x68 y35 60×24), +32 its label ("Live"/"Cache"/"Offline"/"No Data")
  - +36 count label, +44 clock, +172 sweep
  - +0xbb0+slot helicopter flag, +0xe00+slot slot active
- **Radar update** 0x42013914 (`entry a1, 5840`): called by the 500 ms timer on new data and after a short press; safe to call from LVGL timer context with the flight container in a10.
- Per-slot objects (16 slots, arrays of 4-byte pointers at 0x3fca2e38): +0 speed line (lv_line), +64 card leader line, +128 marker. `MARKER_COLORS` 0x3fca38f8 + 4·slot (icon colour); cards at 0x3fca38f8+192…; speed-line endpoints at 0x3fca2ef8 + 16·slot (int32 points).
- **Selection**:
  - Manual selection hex `0x3fca3d61` (9 B; empty = none, the stock initial state). It is set by the short-press handler 0x420136e8, which cycles to the next list entry and arms an 8 s hold at 0x3fca4488+228.
  - Displayed hex `0x3fca3d58`; aircraft hex list 0x3fca3cc8 (stride 9).
  - The update looks up the manual hex in the list. If it is absent, it uses fallback index = clamp(FL_CFG+236) (@0x42014b98), then writes FL_CFG+236 @0x42014cd3.
- **Flight-path trail** per slot: struct 0x3fca3d6c + 108·slot.
  - Fields: +0..+20 interpolated pos/heading floats, **+28 points[8]** (x,y int32), **+92 count**, +96/+100 timestamps, +104 active.
  - `trail_add(t, x, y)` 0x42011614 appends only if the Manhattan distance to the last point is ≥ 2 px (`blti a8, 2` @0x42011634); it drops the oldest point when 8 are stored.
  - Called from the data update (0x42015015) and the motion smoother 0x42012668 (≈ every 0.9 s).
  - Painted with rising opacity (0x42012d98–0x42012f13, colour 0x52e3c4 / light 0x087e89), plus a last segment to the current position.
- **Ghost trails** (aircraft that left): 4 × 80 B at 0x3fca442c (points[9] +0, count +72); filled by memcpy in 0x42013914 @0x420144ca; painted 0x42012f27–0x42012feb.
- `FL_CFG` 0x3fca3a88: **+236 selected slot**, +244 aircraft count, +251 light-theme flag, +253..255 Live/Cache/Offline flags.
- Inside 0x42013914:
  - per-slot heli copy @0x42015080
  - marker colour block @0x420150b4: normal 0x65ffd6 / light 0x00afc1, selected 0xffd659 / 0xffb000 → apply @0x420160c3
  - speed line in front @0x42015cb4–0x42015dca: `L = fminf(gs/35 + 6, 24)` px
- **ADS-B parser** 0x42003758 (adsb.lol `/v2/point`, adsb.fi `/api/v3`): up to 32 records, sorted by qsort with 0x42003290; copy_string_field 0x420032cc. Record (88 B):

  | Offset | Field |
  |---|---|
  | @0 | hex[9] |
  | @9 | flight[12] |
  | @21 | type[9] |
  | @30 | category[4] |
  | @34 | squawk[5] |
  | @40–80 | doubles/floats (gs @68) |
  | @84 | flag |
  | **@85** | helicopter |
  | @86–87 | padding (mod: @86 = military) |

## Mods (implementation)
- **Cave**: appended to IROM from 0x4211C9B8 (allmods ends ~0x4211EE80). Trampolines replace the dead stock toggle 0x4201a204 (literals from 0x4201a228, area ends 0x4201a284). Detours run in the caller's window and use only dead registers.
- **Windowed ABI rule**: for a `call8` function with `entry a1, N`, `[a1+N-32, a1+N)` is reserved (own a4–a7 spill area + a0–a3 of the caller's caller). Locals and outgoing stack args must stay in `[a1+0, a1+N-32)`. A 32-byte frame has no usable stack; a 48-byte frame only a1+0..15. An earlier dashboard build kept an LVGL object pointer at a1+16 in 48-byte frames, a window spill overwrote it, and the device crashed in UI init (rollback).
- **3rd page**: hooks at 0x4201a4fe, 0x4201a4d9, 0x4201a6b3. State 0x50001FE0: +0 'HAP3' magic, +4 page active, +8 container. `/api/status active_screen` reports "weather" while it is shown.
- **`--no-attribution`**: 11 literal words (0x42001300, 0x4200130c, 0x4200140c–0x42001418, 0x420017ec–0x420017f8, 0x42001834) → "" (0x3c12d5ec).
- **`--no-live`**: painter pill draw_rect @0x42012bf9 and draw_label @0x42012c86 → NOP; LVGL pill created 0×0 (0x420120d0/d4).
- **`--card-on-press`**:
  - d_sel (0x42014cd3) publishes −1 while the card is off; d_prev (0x42014b98) maps −1 → 0; d_color treats selected as normal; press_hook wraps 0x420136e8 at 0x42019d09.
  - fl_reset (entering the radar page) clears the manual selection, sets FL_CFG+236 = −1, calls 0x42013914 and marks the mirror dirty.
- **`--mil-heli-colors`**:
  - squawk_hook wraps the squawk copy (0x42003aa2) and stores `dbFlags & 1` in record byte 86.
  - d_copy (0x42015080) copies it to 0x50001F00+slot.
  - d_color picks military → helicopter → normal. Dark theme: `0x4f8fff` / `0xb39dff` / `0x65ffd6`; light theme: `0x1c4fd6` / `0x7e57c2` / `0x00afc1`.
- **`--long-trails`**: trail_add spacing 2 → 32 px in place (`blti` byte @0x42011635); values outside b4const use the d_space detour.
- **`--long-heading-line`**: d_trail detour @0x42015d27 scales the speed line in front.
- **`--cycle-short`**: all three interval checks → `bltui …, 32`; same-length rewrite of the `<select>` and help text in DROM.
- **`--long-press-ms=N`**: `movi a9, N-1` @0x420027ce (must stay above the 600 ms short-press window).
- **`--wx-colors`**: tile options `1_0` → `1_1` (RainViewer snow mask). The d_wx detour @0x4200856d (`j` → trampoline) recolours each decoded pixel, then performs the displaced packing/store and jumps back to 0x42008583:
  - Universal Blue snow pixels (B = 255, R < G) → lavender..violet by t = 255 − G: R = 235 − t/2, G = 220 − 3t/4, B = 255 − t/4.
  - Rain ≥ 55 dBZ (R = B = 255: pink, white) → magenta (G/4).
  - Rain keeps its colours. a8/a9 are dead at the site.
- **`--ha-dashboard`**:
  - **Boot**: ha_init copies a ~1.8 KB blob (strings, HTTP request, line points, cable/dot tables) from IROM literals to RTC 0x50000100. ha_build_ui then creates ≈67 LVGL objects (mk_rect / mk_line / mk_label, 64-byte frames). The weather container is hidden while the dashboard is shown, so snapshots stay cheap.
  - **UI timer**: ha_tick (LVGL timer, 100 ms) does nothing unless the page is active. It applies new data (DATA.seq), animates the dots and pokes the mirror (≤ 10 fps).
  - **HTTP task**: `ha_energy` (6 KB stack, prio 2) runs `POST /api/template` every 5 s while the page is shown and writes DATA 0x50001D00 (seq, P, G, SOC, C, B, status, code, user_data, block flag @+44). Responses go to RESP 0x50001D80 (128 B). After a 401/403 it stops polling until the next reboot.
