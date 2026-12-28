# Zigbee2MQTT Bridge for Indigo

**Bring your Zigbee lights, plugs, sensors, blinds, locks and radiator valves into Indigo, through zigbee2mqtt.**

**Version:** 2.27.4 | **Author:** CliveS & Claude | **Needs:** Indigo 2023.2 or later, zigbee2mqtt and an MQTT broker

**[Read the full guide](https://highsteads.github.io/Zigbee2MQTTBridge/)** — setting up, what everything means, and what to do when something goes wrong.

---

## What it does

This plugin lets [Indigo](https://www.indigodomo.com) see and control the Zigbee devices you run with [zigbee2mqtt](https://www.zigbee2mqtt.io). zigbee2mqtt is a free program that runs a Zigbee radio and turns everything your devices say into short messages, which it passes through an **MQTT broker** — a small message post office such as Mosquitto. The plugin connects to that broker, so Indigo hears about every change the moment zigbee2mqtt does, and sends your commands back the same way.

- **Creates all your devices in one go,** picking the right kind for each and putting them in a **Zigbee2MQTT** folder (or one you name), and adds new ones by itself when you pair them. You can turn that off, or list devices it should never make.
- **Controls lights, plugs, blinds, locks and radiator valves** with Indigo's usual controls, including colour and shade of white on bulbs that have them.
- **Goes beyond Indigo's usual controls** — hold a button to dim or change the shade of white and let go to stop, a light's own effects such as candle or breathe, the tilt of a blind's slats, and Identify, which makes a device blink or beep so you can tell which one it is. *Built from the documents, not yet proven on hardware.*
- **Sets anything a device can be told** with the Set Device Feature action, which lists what each device takes, such as a plug's power-on behaviour or a sensor's sensitivity, and checks the value before it is sent. *Built from the documents, not yet proven on hardware.*
- **Changes zigbee2mqtt's own options for a device,** such as a temperature offset, the number of decimal places or how long occupancy is held, from a list that shows what each is set to now and checks the new value before it is sent. *Built from the documents, not yet proven.*
- **Cools, sets a fan and chooses a preset** on a thermostat that has them, such as an air-conditioning controller, following what zigbee2mqtt says each device can do. A radiator valve that only heats works as it always did. *Built from the documents, not yet proven on hardware.*
- **Says when a device did not take a command.** The device shows what was sent and why it was not taken, a trigger runs, and a setting puts it in the Event Log as well. *Built from zigbee2mqtt's source, not yet proven on hardware.*
- **Brings in every reading** — temperature, humidity, motion and presence, doors and windows, water leaks, smoke, power and energy — and anything else a device reports.
- **Fills in Indigo's own battery and energy readings,** turns a device red when zigbee2mqtt says it has gone offline, and keeps a count of devices with a low battery on the coordinator, with a trigger when it changes.
- **Keeps settings on the device where you put them.** Some sensors forget their settings after a battery change, and the plugin notices and puts them back.
- **Holds a device's reporting figures.** zigbee2mqtt sets its own again when a device is paired again or set up again. The plugin keeps the figures you give it, for one device or a dozen of the same model, says when they differ and puts them back when you ask, or by itself if you turn that on. *Built from zigbee2mqtt's source, not yet proven on hardware.*
- **Changes a device's kind in place** when it came in as the wrong one, keeping its id, name and settings, and lists the triggers that would stop before it does. It only ever runs when you choose it. *Built from Indigo's documents, not yet proven: back up first.*
- **Replaces a failed device and keeps its Indigo device.** When a new Zigbee device takes the place of a dead one, the Indigo device keeps its id, name, triggers and settings and follows the new one at once. Nothing is deleted, and the move itself sends nothing to zigbee2mqtt. *Built from the documents, not yet proven: back up first.*
- **Gives a sensor's extra readings their own devices,** so a presence sensor's temperature can be a proper Indigo temperature sensor, and gives each further channel of a two-gang switch its own switch.
- **Dims each channel of a multi-gang dimmer.** The dimmer's own device dims its first channel, and each further channel can be a dimmer of its own. *Built from the documents, not yet proven on hardware.*
- **Handles firmware updates,** telling you when one is waiting and installing it only when you ask.
- **Runs triggers** when a device joins or leaves, a button is pressed a particular way, a firmware update finishes, or zigbee2mqtt goes offline, for any device or for the one device and zigbee2mqtt you choose.
- **Opens the network for pairing** on the zigbee2mqtt you choose, for as long as you choose, and through a router near the new device if you want, from the menu, a schedule or a control page. *Pairing through a chosen router is built from the documents, not yet proven on hardware.*
- **Looks after zigbee2mqtt itself** — backs it up to the Mac, restarts it, checks it for routers that have stopped answering, interviews a device again when its first interview failed, and turns its log up for a while and back down again by itself. *The last two are built from the documents, not yet proven on hardware.*
- **Helps you find out what is wrong** — a report of everything zigbee2mqtt and Indigo know about one device, a log of every message to and from the devices you choose, a check of the zigbee2mqtt settings the plugin relies on, and a note when zigbee2mqtt starts describing a device differently.
- **Works with several zigbee2mqtt set-ups at once,** such as a second Zigbee network in an outbuilding, all feeding the same plugin, each with a name of its own if you want one. *Two are proven here. A third and beyond, up to eight, and the names, are built from the documents, not yet proven.*

## What it works with

Anything zigbee2mqtt supports. The plugin makes each one into the matching Indigo device:

| In Indigo | Your device |
|---|---|
| **Z2M Light** | Bulbs, lamps, LED strips and dimmers |
| **Z2M Switch Channel**, **Z2M Dimmer Channel** | The second and further channels of a multi-channel switch or dimmer, each made only when you ask for it |
| **Z2M Relay** | Wall switches, smart plugs and switch modules |
| **Z2M Group Light**, **Z2M Group Switch** | A zigbee2mqtt group, so its members switch together |
| **Z2M Cover** | Blinds, curtains and shutters |
| **Z2M Lock** | Door locks |
| **Z2M Thermostat / TRV** | Radiator valves and other heating controls |
| **Z2M Contact Sensor**, **Z2M Occupancy Sensor**, **Z2M Water Leak Sensor**, **Z2M Temperature Sensor**, **Z2M Soil Moisture Sensor**, **Z2M Sensor** | Door and window, motion and presence, water leak, temperature and humidity sensors, soil moisture sensors (*built from the documents, not yet proven*), smoke alarms and the rest |
| **Z2M Button / Scene** | Wireless buttons, remotes and dials (*dials built from the documents, not yet proven*) |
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

The [full guide](https://highsteads.github.io/Zigbee2MQTTBridge/) goes through each step, explains every setting, and covers what to do if something does not work. Its [Actions and triggers](https://highsteads.github.io/Zigbee2MQTTBridge/actions-and-triggers.html) and [Plugin menu](https://highsteads.github.io/Zigbee2MQTTBridge/plugin-menu.html) pages each end with a list of the parts not yet proven on real hardware.

## What's new

**v2.27.4** — A lock that reports under a named endpoint now shows whether it is locked. Tested on made-up messages only, not on a real lock.

**v2.27.3** — A patch with comments in the code only. Nothing the plugin does changes. The full list is in the changelog.

**v2.27.2** — A patch. The device report list and the reporting menus no longer offer a device that Replace a Device switched off and kept. The full list is in the changelog.

**v2.27.1** — A patch. After **Replace a Device**, the firmware check asked the radio twice and the firmware report listed it twice, because the switched-off old device still held its address. Both now leave that device out. The full list is in the changelog.

**v2.27.0** — A feature release. Soil moisture sensors come in as a new **Z2M Soil Moisture Sensor**, a Shelly BLU H&T Display ZB shows how light the room is, a white temperature set from Indigo reads back exactly as you set it, and a dial's turns reach **Last Action** and the button trigger with how far it was turned. All are built from zigbee2mqtt's documents and not yet proven, so do tell me how they behave. Existing devices keep their kind. The full list is in the changelog.

**v2.26.0** — A feature release. A multi-gang dimmer, such as a two-gang Tuya wall dimmer, now works: its own device follows and dims its first channel, and each further channel can be given a **Z2M Dimmer Channel** device of its own from the dimmer's **Separate Devices** section. Built from zigbee2mqtt's documents and not yet proven on a real dimmer, so do tell me how it behaves. Existing devices keep their kind and states. The full list is in the changelog.

**v2.25.2** — A patch. The make and model the plugin keeps for each device now follow what zigbee2mqtt reports, so a device that has been given a new Zigbee radio no longer goes on naming the old one. The full list is in the changelog.

**v2.25.1** — A patch. A device renamed in zigbee2mqtt now always takes its new name in Indigo. The rename was logged, but the device's old name could be saved back over it a moment later. The full list is in the changelog.

**v2.25.0** — A feature release with four new parts. More than two zigbee2mqtt networks, each with a name. Replace a Device keeps a failed device's Indigo device and points it at its replacement. zigbee2mqtt's own per-device options can be changed from Indigo. Thermostats that can cool, or have presets or fan modes, get them in Indigo. All four are built from the documents and not yet proven, so back up first and do tell me how they behave. The full list is in the changelog.

**v2.24.1** — A patch with fixes from the audit of 2.24.0. Held reporting now waits for zigbee2mqtt's own set-up to finish after a pairing, and says once, not every time, when zigbee2mqtt does not answer. Change Device Type always shows the newest report afterwards and copes with oddly described devices. The full list is in the changelog.

**v2.24.0** — A feature release. Change Device Type gives a device that came in as the wrong kind another kind in place, and the plugin can now hold a device's reporting figures and put them back after a re-pair. Both are new and not yet proven, so back up first. It also brings the fixes from the audit of 2.23.0. The full list is in the changelog.

**v2.23.0** — A feature release. The plugin now notices when zigbee2mqtt says a device did not take a command, shows it on the device and runs a trigger, with an Event Log warning you can turn on. A new Set Device Feature action sets anything a device offers, checked before it is saved. It also brings fixes from the audits of the last two releases. None of the new parts is proven on real hardware yet. The full list is in the changelog.

**v2.22.0** — A feature release with commands you choose. Interview a Device Again rescues a device whose first interview failed, Enable Pairing can open one network through a chosen router, and Identify makes a device blink so you can find it. There are actions for hold-to-dim, light effects and cover tilt, a log level that puts itself back, and triggers that can watch one device. None of these is proven on real hardware yet. The full list is in the changelog.

**v2.21.0** — A feature release. Report Device Details and Debug Devices help when a device misbehaves, Test MQTT Connection checks zigbee2mqtt's own settings, and the coordinator shows its firmware and which devices have a low battery, with a trigger when that changes. New settings choose whether new devices are created by themselves, which folder they go in and which never to create. The full list is in the changelog.

Earlier versions, and the full notes for each, are in the [version history](docs/changelog.md).

## Authors & licence

Vibed into existence by **CliveS**, who knew what he wanted, argued until he got it, and tested it on a real house. Typed at inhuman speed by **Claude** (Anthropic), who mostly did as it was told.

© 2026 CliveS · [MIT licence](LICENSE) — copy it, fork it, bend it, break it, fix it, ship it. If it breaks, you get to keep both pieces.
