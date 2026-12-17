<img src="assets/plug.svg" alt="" width="72" height="72">

# Qubo Smart Plug for Home Assistant

Control a Qubo plug and track its electricity use in Home Assistant. The integration signs in with an Indian mobile number and SMS code. It uses Qubo's cloud over HTTPS and MQTT with TLS, so you can keep using the Qubo app without changing DNS or setting up a local broker.

**Hardware tested** — Qubo HSP10A (10 A). Other HSP models are detected when Qubo supplies the required account and device identifiers. Their behavior is unverified.

## Install

Use Home Assistant Core 2026.10 or later. Pair the plug in the Qubo app first and check that your account can control it.

### HACS

[Open Qubo Smart Plug in Home Assistant](https://my.home-assistant.io/redirect/hacs_repository/?owner=kaundinya5&repository=ha-qubo-smartplug&category=integration)

1. In HACS, open **⋮ → Custom repositories**.
2. Add `https://github.com/kaundinya5/ha-qubo-smartplug` and select **Integration**.
3. Find **Qubo Smart Plug**, select **Download**, then restart Home Assistant.

### Manual installation

1. Copy the `custom_components/qubo_smartplug` folder into your Home Assistant configuration directory under `custom_components`. If using the manual install ZIP, extract it alongside `configuration.yaml`.
2. Check that `custom_components/qubo_smartplug/manifest.json` exists directly under the configuration directory.
3. Restart Home Assistant.

## Connect your plugs

1. Go to **Settings → Devices & services → Add integration → Qubo Smart Plug**.
2. Enter your 10-digit Indian mobile number, with or without +91. Enter the SMS code from Qubo.
3. If asked, choose the profile that owns the plug. The integration discovers the account's HSP plugs and groups their entities by device.

Each plug provides an outlet switch and four sensors.

| Sensor | Unit | Home Assistant statistics |
| --- | --- | --- |
| Power | W | Measurement |
| Voltage | V | Measurement |
| Current | A | Measurement, converted from milliamps |
| Energy | kWh | Total increasing, from the plug's consumption counter |

To track energy, select the plug's **Energy** sensor under **Settings → Dashboards → Energy → Individual devices**. The meter reports power more frequently than its energy counter. The integration starts collecting data on setup and does not import earlier history.

## Operation and troubleshooting

- The switch waits for a device report. If that takes longer than five seconds, it checks Qubo's stored relay state. A failed confirmation raises an error. Check the actual load before retrying.
- Plugs start unavailable until they report. The integration renews metering every 55 seconds and expires stale readings individually. An offline report or lost MQTT connection makes the device unavailable. Reconnection is automatic.
- If the plug stays unavailable, check its status in Qubo and outbound access to `srvcapp.platform.quboworld.com` on TCP 443 and `mqtt.platform.quboworld.com` on TCP 8883. A DNS override for a local Qubo broker can prevent cloud access.
- Reload the integration to discover newly paired plugs. If sign-in expires or access is revoked, use Home Assistant's reauthentication prompt. Setup requires a refreshable Qubo session.
- Home Assistant stores a generated client ID and account session tokens in the config entry. Keep Home Assistant storage and backups private. The integration does not store the SMS code or phone number in the entry. To remove access, delete the integration and revoke **Home Assistant Smart Plug** in Qubo's logged-in devices.

## Development

Use Python 3.14 with the pinned Home Assistant test harness. These tests use simulated network responses and never switch a physical load.

```sh
uv venv --python 3.14
uv pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/ruff check custom_components tests
.venv/bin/ruff format --check custom_components tests
.venv/bin/mypy custom_components
```

## Credits

[QUBO Local Control](https://github.com/dtechterminal/qubo-local-control) documented the HSP service messages, metering refresh and units. [Qubo Doorbell](https://github.com/sathishj3257/ha-qubo-doorbell) demonstrated cloud account setup and reauthentication in Home Assistant. This integration uses [qubopy](https://github.com/selvakk2k/qubopy) for account access, discovery and relay state reads, and [aiomqtt](https://github.com/empicano/aiomqtt) for plug-specific MQTT commands and reports. See the [upstream notices](custom_components/qubo_smartplug/NOTICE.txt).

This is an unofficial community integration. Changes to Qubo's cloud service can affect compatibility.
