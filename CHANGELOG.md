# Changelog

## 0.5.0

- Custom program library stored per device in Home Assistant, with new, duplicate, edit and delete.
- Graphical timeline: drag the selected curve, edit shared time points precisely, adjust cycle length and preview without activating the device.
- Versioned JSON import/export (new draft on import), validation, optimistic revision checks and running-program snapshots.
- Idle disconnect countdown and elapsed/remaining program progress.
- Original integration icon and dashboard branding.
- Automated regression tests and updated installation, storage and pilot guidance.
- Existing Bluetooth protocol, intensity mapping, explicit connection requirements, 60-second idle timeout and fail-closed behaviour are unchanged.

## 0.3.0

- Explicit Connect and Disconnect, no implicit connection from slider or program commands, and the unified 60-second idle timeout.

## 0.2.0

- Built-in time-limited looping patterns and wide-slider dashboard card.

## 0.1.x

- Initial local BLE integration, three controls and Stop all, plus connection reliability and idle-grace refinements.
