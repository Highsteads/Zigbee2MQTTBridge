# Zigbee2MQTT Bridge for Indigo

**Bring your Zigbee lights, plugs, sensors, blinds, locks and radiator valves into Indigo, through zigbee2mqtt.**

**Version:** 2.20.6 | **Author:** CliveS & Claude | **Needs:** Indigo 2023.2 or later, zigbee2mqtt and an MQTT broker

**[Read the full guide](https://highsteads.github.io/Zigbee2MQTTBridge/)** — setting up, what everything means, and what to do when something goes wrong.

---

## What it does

This plugin lets [Indigo](https://www.indigodomo.com) see and control the Zigbee devices you run with [zigbee2mqtt](https://www.zigbee2mqtt.io). zigbee2mqtt is a free program that runs a Zigbee radio and turns everything your devices say into short messages, which it passes through an **MQTT broker** — a small message post office such as Mosquitto. The plugin connects to that broker, so Indigo hears about every change the moment zigbee2mqtt does, and sends your commands back the same way.

- **Creates all your devices in one go,** picking the right kind for each and putting them in a **Zigbee2MQTT** folder, and adds new ones by itself when you pair them.
- **Controls lights, plugs, blinds, locks and radiator valves** with Indigo's usual controls, including colour and shade of white on bulbs that have them.
- **Brings in every reading** — temperature, humidity, motion and presence, doors and windows, water leaks, smoke, power and energy — and anything else a device reports.
- **Fills in Indigo's own battery and energy readings,** and turns a device red when zigbee2mqtt says it has gone offline.
- **Keeps settings on the device where you put them.** Some sensors forget their settings after a battery change, and the plugin notices and puts them back.
- **Gives a sensor's extra readings their own devices,** so a presence sensor's temperature can be a proper Indigo temperature sensor.
- **Handles firmware updates,** telling you when one is waiting and installing it only when you ask.
- **Runs triggers** when a device joins or leaves, a button is pressed a particular way, a firmware update finishes, or zigbee2mqtt goes offline.
- **Looks after zigbee2mqtt itself** — backs it up to the Mac, restarts it, and checks it for routers that have stopped answering.
- **Works with two zigbee2mqtt set-ups at once.** I run one for the house and one for the garage.

## What it works with

Anything zigbee2mqtt supports. The plugin makes each one into the matching Indigo device:

| In Indigo | Your device |
|---|---|
| **Z2M Light** | Bulbs, lamps and LED strips |
| **Z2M Relay** | Wall switches, smart plugs and switch modules |
| **Z2M Group Light**, **Z2M Group Switch** | A zigbee2mqtt group, so its members switch together |
| **Z2M Cover** | Blinds, curtains and shutters |
| **Z2M Lock** | Door locks |
| **Z2M Thermostat / TRV** | Radiator valves and other heating controls |
| **Z2M Contact Sensor**, **Z2M Occupancy Sensor**, **Z2M Water Leak Sensor**, **Z2M Temperature Sensor**, **Z2M Sensor** | Door and window, motion and presence, water leak, temperature and humidity sensors, smoke alarms and the rest |
| **Z2M Button / Scene** | Wireless buttons and remotes |
| **Z2M Repeater** | Repeaters and range extenders |
| **Z2M Coordinator** | zigbee2mqtt itself, one for each you run |

You need zigbee2mqtt already set up and working, with its messages going to an MQTT broker. The plugin connects Indigo to it and does not replace it.

## Installing

1. Go to the [Releases page](https://github.com/Highsteads/Zigbee2MQTTBridge/releases/latest) and download `Zigbee2MQTTBridge.indigoPlugin.zip`
2. Unzip the downloaded file — you will get `Zigbee2MQTTBridge.indigoPlugin`
3. Double-click `Zigbee2MQTTBridge.indigoPlugin` — Indigo will install it automatically

## Setting it up

1. Open **Plugins → Zigbee2MQTT Bridge → Configure**, fill in **Broker Host** with your MQTT broker's network address — the four numbers, such as `192.168.1.10` — and its **Username** and **Password** if it has them. Leave **Topic Prefix** as `zigbee2mqtt` unless you changed zigbee2mqtt's base topic, and click **Save**.
2. Wait a few seconds for the Event Log to say **Bridge device cache updated**, then choose **Plugins → Zigbee2MQTT Bridge → Discover & Create Devices**.
3. Your Zigbee devices appear in a **Zigbee2MQTT** folder in Indigo. Switch one from Indigo, and it should respond straight away.

The [full guide](https://highsteads.github.io/Zigbee2MQTTBridge/) goes through each step, explains every setting, and covers what to do if something does not work.

## What's new

**v2.20.6** — Two fixes to the firmware update menu. With nothing waiting, the device list used a blank entry, which Indigo refuses: it logged "UI dynamic list function returned illegal ID string". And a device that reports no firmware version at all, which cannot take an update, is no longer offered in that list or announced in the Event Log as having an update available.

**v2.20.5** — Housekeeping only: nothing changes in how the plugin works. The long version history at the top of plugin.py now lives only in the changelog.

**v2.20.4** — A battery sensor that reports itself as mains powered, such as the Third Reality temperature and humidity sensor, no longer has its battery reading labelled "Mains". It reads "Not reported yet" until the sensor sends its first battery figure.

**v2.20.3** — A new device whose first set-up attempt fails is no longer created as a repeater; the plugin waits until zigbee2mqtt has finished.

**v2.20.2** — A **bridge down** error no longer stays on a device after the plugin restarts.

**v2.20.1** — A device zigbee2mqtt already reports offline when Indigo or the plugin restarts now shows its error straight away, instead of staying green.

**v2.20.0** — Battery readings sent with a decimal point are no longer lost, and an empty leak or smoke report can no longer cancel an alarm.

**v2.19.0** — Warns you if availability is turned off in zigbee2mqtt. Without it a device that stops responding, such as a leak sensor with a flat battery, is never reported offline. The coordinator device shows whether it is on, and how long a battery device can be silent before it counts as offline.

**v2.18.0** — If the plugin loses its connection to the MQTT broker, or zigbee2mqtt goes offline, for more than 3 minutes, every device on that bridge now shows the error **bridge down** instead of looking healthy. After a reconnect, mains devices are asked for their current state. The coordinator device has a new **MQTT Connected** state.

**v2.17.1** — Fixes switching a Zigbee group light from Indigo, which failed with an error every time.

**v2.17.0** — **Report Network Map** shows which router each device talks through and how good the link is, and points out devices with no route or a weak one.

**v2.16.0** — Firmware updates can wait until a battery device next asks for them, so a sleeping sensor no longer misses its update. A new **Cancel Firmware Update** stops one, and the maker's release notes appear in the log.

## Authors & licence

Vibed into existence by **CliveS**, who knew what he wanted, argued until he got it, and tested it on a real house. Typed at inhuman speed by **Claude** (Anthropic), who mostly did as it was told.

© 2026 CliveS · [MIT licence](LICENSE) — copy it, fork it, bend it, break it, fix it, ship it. If it breaks, you get to keep both pieces.
