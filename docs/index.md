---
title: Home
nav_order: 1
---

# Zigbee2MQTT Bridge for Indigo

This plugin brings your Zigbee bulbs, plugs, switches, sensors, blinds, locks and radiator valves into [Indigo](https://www.indigodomo.com) as ordinary Indigo devices, which you can switch, watch and use in triggers, schedules and control pages like any other.

It does this through **zigbee2mqtt**, a free program that many people already use to run their Zigbee devices. You need zigbee2mqtt set up and working first — the plugin does not replace it, it connects Indigo to it.

## The three pieces, in plain words

- **Zigbee** is the low-power radio that most smart bulbs, plugs and battery sensors use to talk to each other. It is not Wi-Fi, so it needs a Zigbee radio of its own, usually a USB stick or a small network box called a **coordinator**.
- **zigbee2mqtt** is the program that runs that radio. It pairs your devices, keeps a list of them, and turns everything they say into short messages — "the kitchen light is on at 40%", "the back door has opened" — and takes messages the other way to switch them.
- **MQTT** is a simple way for programs to pass those messages to each other through a central post office called a **broker**. Mosquitto is the broker most people use, and it can run on the same Mac as Indigo.

The plugin connects to the broker, reads every message zigbee2mqtt sends, and keeps the matching Indigo devices up to date. When you switch something in Indigo, the plugin sends zigbee2mqtt the message to do it.

## What it does for you

- **Creates all your devices in one go.** One menu item makes an Indigo device for every Zigbee device zigbee2mqtt knows about, picks the right kind for each, and puts them all in a **Zigbee2MQTT** folder, or a folder you name.
- **Adds new ones by itself.** Pair a new device in zigbee2mqtt while the plugin is running and its Indigo device appears without you doing anything, and renaming a device in zigbee2mqtt renames it in Indigo too. You can turn this off, or list devices the plugin should never make.
- **Controls lights, plugs, blinds, locks and radiator valves** with Indigo's usual controls, including brightness, colour and colour temperature on bulbs that have them.
- **Brings in every reading** — temperature, humidity, motion, doors and windows, water leaks, smoke, power and energy, battery level, and anything else a device reports.
- **Fills in Indigo's own battery and energy readings,** and turns a device red in Indigo when zigbee2mqtt says it has gone offline.
- **Counts the devices with a low battery** on each coordinator device, names them, and runs a trigger when the count goes up or down.
- **Sets anything a device can be told.** The Set Device Feature action lists what each device takes — a plug's power-on behaviour, a sensor's sensitivity — and checks the value before it is sent, so there is no JSON to type.
- **Changes zigbee2mqtt's own options for a device,** such as a temperature offset, the number of decimal places or how long occupancy is held, from a list that shows what each is set to now. It is built from the documents, not yet proven.
- **Cools, sets a fan and chooses a preset** on a thermostat that has them. A radiator valve that only heats works as it always did. It is built from the documents, not yet proven.
- **Says when a device did not take a command.** The device shows what was sent and why it was not taken, a trigger runs, and a setting puts it in the Event Log as well.
- **Keeps settings on the device where you put them.** Some sensors forget their settings after a battery change, and the plugin notices and puts them back.
- **Holds a device's reporting figures.** zigbee2mqtt sets its own again when a device is paired again or set up again. The plugin keeps the figures you give it, says when they differ and puts them back when you ask, or by itself if you turn that on.
- **Changes a device's kind in place** when it came in as the wrong one, keeping its id, name and settings, and lists the triggers that would stop before it does. It is not yet proven, so back up first.
- **Replaces a failed device and keeps its Indigo device.** When a new Zigbee device takes the place of a dead one, the Indigo device keeps its id, name, triggers and settings and follows the new one. Nothing is deleted. It is built from the documents, not yet proven, so back up first.
- **Turns zigbee2mqtt groups into devices,** so a group of lights switches together with one message, and stores and recalls Zigbee scenes in the lights themselves.
- **Gives a sensor's extra readings their own devices** — a presence sensor that also measures temperature can have its temperature as a proper Indigo temperature sensor.
- **Handles firmware updates**, telling you when one is waiting and installing it only when you ask.
- **Runs triggers** when a button is pressed, a device joins or leaves the network, a firmware update finishes, devices go offline, or zigbee2mqtt itself does.
- **Looks after zigbee2mqtt itself** — backs it up to the Mac, restarts it, and checks it for routers that have stopped answering.
- **Helps you find out what is wrong.** Report Device Details writes everything zigbee2mqtt and Indigo know about one device to the log, Debug Devices logs every message to and from the devices you choose, Test MQTT Connection checks the zigbee2mqtt settings the plugin relies on, and the plugin notes it when zigbee2mqtt starts describing a device differently.
- **Works with several zigbee2mqtt set-ups at once,** such as a second Zigbee network in an outbuilding, and all feed the same plugin. Two are proven here. A third and beyond, up to eight, and a name for each, are built from the documents, not yet proven.

## Where to go next

| If you want to... | Read |
|---|---|
| Install the plugin and bring in your devices | [Getting started](getting-started.md) |
| Know what each kind of device shows in Indigo | [Your devices](devices.md) |
| Understand what the plugin is doing behind the scenes | [How it works](how-it-works.md) |
| Use the plugin's actions and triggers | [Actions and triggers](actions-and-triggers.md) |
| Check for and install firmware updates | [Firmware updates](firmware-updates.md) |
| Know what every setting does | [Settings](settings.md) |
| Know what each item in the Plugins menu does | [The plugin menu](plugin-menu.md) |
| Sort out a problem | [When something goes wrong](troubleshooting.md) |
| See what changed in each version | [Version history](changelog.md) |

## Download

The latest version is always on the [Releases page](https://github.com/Highsteads/Zigbee2MQTTBridge/releases/latest).
