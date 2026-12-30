# J-Paean · Home Assistant custom integration

Local Bluetooth control for the J-Paean device used with JoyHub. This is an experimental integration. The initial pilot has been run in Home
Assistant. v0.2.0 introduced time-limited programs and a dashboard card;
v0.3.0 introduced explicit connection management and a unified idle timeout,
which has been piloted successfully on the original device. v0.5.0 adds a
persistent custom program library, graphical editor, import/export, idle
countdown, elapsed/remaining progress, and original integration branding.
The new editor and storage behavior have been exercised in simulated tests;
installation and physical operation of this release still need pilot verification.

## Install with Home Assistant Marketplace (2026.11+)

1. In Home Assistant, open **Settings → Marketplace** and complete its
   first-run setup and GitHub connection if prompted.
2. Use [Open in Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jonathan-ashley&repository=home-assistant-j-paean&category=integration),
   or add `https://github.com/jonathan-ashley/home-assistant-j-paean` as a
   custom repository with category **Integration**.
3. Stop the device physically before installing/updating. Install the
   integration, then restart Home Assistant when prompted.
4. If upgrading a manual pilot install, keep the existing config entry:
   no re-discovery is required. The three entities retain their unique IDs.
5. Future updates can be installed via **Settings → Updates**. Versioned releases use the version
   in the manifest as the GitHub release tag (for example, 0.5.0).
   Check the installed manifest version after updating.

Only Home Assistant Core 2026.12.4 has been used for the initial pilot;
the minimum declared Marketplace version is 2026.12.0.

## Manual installation and first-time setup

1. Extract this archive. Copy the entire `custom_components/j_paean/` folder
   into the Home Assistant configuration directory, so the manifest is located
   at `/config/custom_components/j_paean/manifest.json`. Use your normal
   authenticated local file-management method. Do not overwrite an unrelated
   existing integration.
2. Restart Home Assistant when convenient.
3. Power on the device and disconnect/close JoyHub, nRF Connect and any other
   Bluetooth controller. Keep the device safely set aside for testing.
4. Go to **Settings → Devices & services**. Look for a discovered J-Paean,
   or choose **Add integration → J-Paean**. Confirm the correct advertised
   Bluetooth address. Discovery does not activate output.
5. Open the new device in Home Assistant. It has three Number entities
   (Internal Vibration, External Vibration, Thrusting; 0–100%) plus Connect,
   Disconnect and Stop all buttons. No dashboard changes are made.
6. Press Connect. Test each channel separately at **1%**, then set it to **0%** or press
   Stop all. Check actual physical behaviour. Test combined low levels only
   after all three individual channels are verified.

A connectable Home Assistant Bluetooth adapter must be in range. Home
Assistant's Bluetooth routing also supports compatible active Bluetooth
proxies; the initial pilot was tested through a proxy, with some connection failures. If discovery
fails, move the device closer to a connectable adapter, ensure it is
advertising, and consult the Bluetooth integration and system logs.

## Dashboard card (v0.5.0)

The integration ships its own Home Assistant card (no second Marketplace
repository or external JavaScript library). Install/update the integration,
restart Home Assistant, and reload the dashboard in your browser. Edit a
dashboard, choose **Add card**, and look for **J-Paean Control**. Alternatively
add the following manual card (the defaults match the original pilot's IDs):

```yaml
type: custom:j-paean-control-card
internal: number.j_paean_channel_1
external: number.j_paean_channel_2
thrusting: number.j_paean_channel_3
connect: button.j_paean_connect
disconnect: button.j_paean_disconnect
stop: button.j_paean_stop_all
program: sensor.j_paean_program
```

Replace IDs with the actual entities shown on the J-Paean device page if they
were renamed or if Home Assistant generated different IDs. The existing
Number and button unique IDs are unchanged. The card auto-loads with the
integration; if it is missing, first reload the browser and verify the
integration version. A manual module resource at
`/j_paean/j-paean-card.js?v=0.5.0` is a fallback, not normally required.

- **Connect / Disconnect**: only Connect opens a Bluetooth link. It sends
  all-off before enabling the controls. Disconnect sends all-off and closes
  the link immediately; it can also cancel a pending Connect. All output
  controls are locked when disconnected or connecting. The original card
  configuration automatically gains these buttons with their default IDs.
  When the idle timer is active the card shows an estimated countdown.
- **Manual**: three wide, vertical 0–100% sliders. A manual command is sent
  on release, not continuously while dragging. The existing 60-second
  all-zero connection grace period is retained.
- **Programs**: select a preset and duration, set individual channel limits,
  then explicitly press Start program. Selecting a preset or moving a limit
  slider does not actuate the device. Start is disabled until the manual
  levels are all-zero and at least one limit is above zero.
- The graphs show one repeating cycle, relative to each selected limit.
  A moving cursor estimates loop position while running; live percentages
  show the latest commanded (not measured) levels. Elapsed and remaining time
  and a progress bar describe the overall duration, not just one cycle. Limits are fixed while a
  program is running. Stop before changing the program or using manual control.
- **Stop all** cancels a program (if running) and sends all-off immediately,
  retaining a healthy link for 60 seconds. Use Disconnect to close it sooner;
  check the physical device if needed.

## Create and manage custom programs

Open **Manage programs** below the controls. This workspace is intentionally
available even without a Bluetooth connection: editing and preview only
change a local draft and never operate the device.

1. Choose **New** for a blank zero-valued program, or choose a built-in or
   saved program and **Duplicate** to make an independent draft. Use **Edit
   saved** to revise an existing custom program.
2. Name it, set a cycle duration (1–120 seconds), and choose the curve to
   drag. Use Add time point and Remove point to edit the shared timeline.
   Drag a marker horizontally to change its common time and vertically to
   change the selected curve. You can also select a point and enter exact
   time/percentage values using the keyboard.
3. The three channels share each time point. Times use quarter-second
   increments, and all relative values are whole percentages from 0–100.
   The paired first and last points always match for a continuous loop.
   Up to 49 points and 24 custom programs per configured device are supported.
4. **Preview cycle** animates only the graph. No output is sent. **Save
   program** persists the definition inside Home Assistant, not in this
   browser. The Programs selector now includes the saved definition.
5. Connect explicitly, select the saved pattern, set independent activation
   limits and duration, then explicitly press Start. The backend snapshots
   the definition at start so editing or deleting it later cannot change
   an already-running program.

Use **Import / export** to copy JSON or download a program file.
Paste JSON or choose a file, then press **Import draft**; this validates
the file and loads it as a new, unsaved draft. It never starts or
overwrites a program. The export includes only the name, cycle and points;
no device address, connection details, activation limits or credentials.
The version-one format is:

```json
{"format":"j-paean-program","version":1,"program":{"name":"Example","cycle_seconds":4,"frames":[[0,0,0,0],[2,40,20,10],[4,0,0,0]]}}
```

Built-in presets cannot be edited or deleted, only duplicated. Deleting
a saved program requires confirmation. If another dashboard has updated a
program, stale edits/deletes are rejected; reopen the latest definition.
Saved programs survive restarts and integration updates; deleting the
config entry removes its library, so export definitions you want to keep
before removing the integration. Programs/settings are not shared publicly.

## Built-in programs

Four original patterns, not reproductions of proprietary app presets:

| Pattern | Cycle | Description |
| --- | --- | --- |
| Rolling wave | 12 s | Three staggered, gradual level changes |
| Alternating | 9 s | Each channel rises and falls in turn |
| Pulse | 4 s | Shorter rising and falling peaks |
| Build and release | 16 s | Gradual build followed by a return to zero |

The pattern engine runs in Home Assistant, not in the dashboard browser.
It calculates complete three-channel commands at up to four frames per second
and skips unchanged or missed frames (no catch-up bursts). The waveform is
piecewise linear. The initial pilot accepts a maximum running duration of
15–900 seconds (default 5 minutes in the card); it sends all-off at the
deadline and starts the same 60-second idle timer as Stop all or manual zero.
The program starts only after Connect and an explicit Start action, never
automatically after a connection loss or Home Assistant restart. Bluetooth errors end the
program. No nonzero command is replayed or automatically retried after a write
failure. Manual nonzero changes are rejected while a program is active;
a manual zero request safely cancels the whole program.

The `j_paean.start_program` action targets the J-Paean Program sensor and
requires the built-in or custom program ID, duration in seconds and all three individual limits.
Use the Program sensor's custom_programs attribute to find saved IDs.
The permission-checked save_program and delete_program actions target the same sensor.
Edits/deletes require the current revision. These actions do not connect to or actuate the device.
The sensor exposes connection state, readiness, selected preset, running
status and end time. The
card uses these same backend definitions for its graph. During a program
the controller reports levels to Home Assistant at most approximately once
a second, apart from normal connection/disconnection notifications. Home
Assistant may record the commanded levels and program state in its history;
large program definition attributes are excluded from Recorder by default.
Configure Recorder exclusions yourself if you prefer not to retain other data.

This is a pilot: choose short durations, low limits, and keep physical stop
controls accessible. Do not run unattended; the software duration is a
command deadline, not hardware-enforced protection. The device provides no
acknowledged actuator state, and physical stop time cannot be guaranteed
if the radio link or process fails. Closing the dashboard does not stop
a program; use Stop all, Disconnect or the physical control.

## Behaviour

- No pairing, cloud/API credentials, proprietary app or background polling.
  Manual control does not use a repeating write loop; only explicitly started
  programs send timed level changes. The nRF Connect experiment confirmed that one command
  persisted until changed and that a normal disconnect stopped the device.
- Connect establishes the BLE link through Home Assistant, checks for the
  expected service/characteristic, sends all-off, then marks the session ready.
  Number changes and program starts never acquire a connection, even if a
  previous session timed out. Explicit Connect is required after each loss or
  disconnect. Connect itself cannot start a program or restore prior levels.
- Before connecting, wait briefly for a recent connectable advertisement
  if the cached advertisement is old or absent. Bluetooth connection setup
  may take longer than a normal slider update; acquisition has a 45-second
  upper bound. Logs include the connection reachability and write errors.
- Superseded slider changes within a connected session that have not begun
  writing are skipped. Commands submitted during connection establishment,
  disconnection or a stop transition are rejected, not queued for later.
  Pending requests invalidated by a connection failure or Stop all are never
  replayed.
- Keep the connection while a channel has a nonzero commanded value.
- A new connection begins all-zero with a 60-second idle timer.
  Setting the final active channel to zero, pressing Stop all, or normal
  program completion sends an all-off command and starts the same 60-second
  timeout. Starting a program or setting a nonzero level cancels the timer.
  Program cycles remain connected even if a frame happens to be all-zero.
  No keepalive or nonzero command is sent by the timer.
- Disconnect explicitly sends zero and closes the link immediately, including
  during the idle grace period. Failed writes and unexpected connection loss
  retain the fail-closed behavior; unload/shutdown still attempt an immediate
  stop and disconnect. These are safety exceptions to the normal idle timeout.
  The grace period can occupy a Bluetooth proxy connection slot and increase
  idle battery consumption.
- An all-off write has no device-level acknowledgement. If that write
  is lost, the physical device may not stop until the idle disconnect.
  To close the link immediately, use Disconnect and check the physical device;
  switch it off physically if needed.
- Any detected unexpected disconnect clears all remembered channel levels.
  No background reconnection or restoration of active levels takes place.
  A new explicit Connect followed by an explicit level or Start request is
  necessary to activate the device again.
- On unload/shutdown, zero and disconnect are attempted. A failed write
  triggers a disconnect attempt; the integration never automatically retries
  an activation command. If the connection cannot be closed, the displayed
  command state becomes unknown and further activation is blocked until
  Disconnect succeeds.
- State is optimistic: the peripheral did not send state feedback during
  the captures. A successful Write Without Response is not a physical
  confirmation. Stop all and Disconnect control only a connection owned by this integration;
  it can't stop an independent app that has taken ownership.
- A clean disconnect stopping the device does not prove that every possible
  radio, proxy, process or power failure stops it instantly; detection of
  unexpected link loss may take time. Keep the physical control accessible.
  Do not use this pilot for unattended or automatically resumed operation.

## Protocol evidence

Advertised name: J-Paean; advertised service UUID 00A0.
Operational service FFA0; characteristic FFA1 (Write Without Response).
Notification characteristic FFA2 had no observed operational state updates.
Complete operational packet: `A0 03 C1 C2 C3 00 AA`.

Packet capture established channel mapping and simultaneous control.
Channel 1 minimum active byte 0x42 (66), maximum 0xFF (255) and off 0x00.
The native app sent complete packets every ~120 ms, but direct control
worked without repeating them or sending its proprietary initialisation.
This version provisionally uses the same active interval for all three
channels, with linear interpolation from 1% → 66 through 100% → 255, and
0% → 0. The exact JoyHub percentage curve and exact channel 2/3 endpoints
have not been established; Home Assistant percentages are an approximate
normalization, not a claim of exact equivalence.

The implementation stores no particular user's Bluetooth address in the
source and asks the user to select/confirm their discovered device.

## Remove / roll back

First press Disconnect and verify the physical device is stopped. Export any saved
custom programs you want to keep. Delete the
J-Paean config entry in Devices & services, remove only
`/config/custom_components/j_paean/`, then restart Home Assistant. Retain the
archive to reinstall if desired. No other integrations or configuration
files are changed by the package.

## Tests

Run locally, using Python 3.12 or later:
`python3 -m unittest discover -s tests -v`

For the dependency-free JavaScript mocked-DOM behavior tests, with Node.js:
`node tests/test_card.cjs`

The dependency-free protocol and state machine tests cover captured packet
boundaries, level validation, distinct channel updates, no repeated writes,
explicit acquisition, rejection of disconnected and connecting commands,
60-second idle connection release, idle timeout cancellation and renewal,
immediate explicit disconnect, shutdown, canceled stop callers, no replay
after connection loss, preset interpolation and limits, program completion
and stop retaining the session, manual override protection and program loss.
JavaScript behavior tests cover the card's manual command, graph data, program
limits, connect/disconnect readiness, start and stop requests using mocked HA entities. Storage tests cover validation,
reload, duplication, revision conflicts, failures, limits, custom program execution
and immutable active snapshots. Card tests also check editing, preview, import/export,
custom selection and countdown without physical actuation. Syntax checks were
also run over the HA-facing Python and JavaScript modules.
The new editor/storage integration and physical operation still
need verification on the target (Core 2026.12.4 at development time).
If errors occur, look for J-Paean messages in system logs; redact addresses
and scanner names before sharing logs publicly.

References:
- https://contributors.home-assistant.io/core/integrations/bluetooth/
- https://contributors.home-assistant.io/core/integrations/manifest/

## Licence

Copyright 2026 Jonathan Ashley.

This project is licensed under the [Apache License 2.0](LICENSE)
(SPDX: `Apache-2.0`).
