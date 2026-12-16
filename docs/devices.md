---
title: Your devices
nav_order: 3
---

# Your devices

Each Zigbee device becomes one Indigo device. The plugin picks the kind from what zigbee2mqtt says the device can do, so a bulb becomes a light, a door sensor becomes a contact sensor, and so on. This page explains each kind and what it shows. If one comes in as the wrong kind, **Change Device Type...** in [the plugin menu](plugin-menu.md) gives it another without deleting it.

Each kind is also given the matching Indigo type — dimmer, outlet, door and window sensor, motion sensor, temperature sensor, blind or lock — so Indigo shows the right icon and a HomeKit plugin offers the right kind of accessory.

## What every device shows

Every Zigbee device, whatever its kind, carries these:

| Shown as | What it means |
|---|---|
| **Availability** | **Online** or **Offline**, as zigbee2mqtt reports it. When zigbee2mqtt says a device is offline, the device also turns red in Indigo's device list, and the Event Log says so. It clears by itself when zigbee2mqtt says the device is back. If the plugin cannot hear zigbee2mqtt at all for more than 3 minutes, the device shows **bridge down** instead, until the plugin hears from that zigbee2mqtt again. |
| **Link Quality** | How well the device's radio signal is coming through, from 0 to 255. Higher is better. |
| **LastSeen** | The date and time zigbee2mqtt last heard from the device, if zigbee2mqtt is set to report it. |
| **Messages / sec**, **Leave Count**, **Network Address Changes** | Figures from zigbee2mqtt's health report, which it sends every ten minutes. Leave Count goes up when a device drops off the network and joins again, and Network Address Changes when it takes a new place in the network. Both count from when zigbee2mqtt last started. |
| **Last Command Problem**, **Last Command Problem Time** | Empty while all is well. When zigbee2mqtt says the device did not take a command the plugin sent, the first says what was sent and why it was not taken, and the second when. Both are emptied the next time the device reports. A group has them too. See [Actions and triggers](actions-and-triggers.md). |
| **Firmware State**, **Firmware Update Available**, **Installed Firmware**, **Latest Firmware**, **Update Progress %** | Whether a firmware update is waiting, and how one is going. See [Firmware updates](firmware-updates.md). |
| **Battery %** | On a battery device, its charge. The plugin also fills in Indigo's own battery level, so anything in Indigo that looks at battery levels sees it. A device that zigbee2mqtt says runs on mains shows **Mains** here instead of a flat battery, unless zigbee2mqtt lists a battery reading for it: a few battery sensors wrongly report mains power. A battery device that has not yet sent a figure shows **Not reported yet**. The same goes for any other number a device has not sent yet, such as temperature, humidity, power or energy: Indigo holds a 0 in each from the day the device is made, and **Not reported yet** tells you that 0 is not a reading. A script that reads the bare number still sees 0 until the first report. |

**Everything else a device reports comes in too.** Whatever a device sends that is not covered below — a plug's voltage, a sensor's sensitivity setting, a presence sensor's distance reading — appears as its own state on the device the first time the device sends it, named after zigbee2mqtt's own name for it — a plug's power-on setting, for example, appears as **PowerOnBehavior**.

Indigo fixes what kind of value a state holds when the state is first made, so one of these states stays as it began: a number stays a number, a yes or no stays a yes or no, and text stays text. A number is always made as a decimal number, so it can hold 21 and 21.5 alike. If a device later sends something the state cannot hold, the state keeps its last value and the Event Log says so once for that state.

## Z2M Light

For bulbs, lamps and LED strips.

You control it with Indigo's usual **Turn On**, **Turn Off**, **Toggle**, brightness, and, on bulbs that have them, colour and white temperature controls. The device list shows it on or off with its brightness.

| Shown as | What it means |
|---|---|
| **Color Mode** | Whether the bulb is showing a colour or a shade of white. Only on bulbs that can do either. |
| **Color Temp K** | The shade of white, in Kelvin — about 2700 is a warm white, about 6500 a cold daylight white. Only on bulbs that can change it. |

zigbee2mqtt works in mireds, a whole number, so most settings do not come back exactly: 2050 K goes to the bulb as 488 mireds, and 488 mireds is 2049 K. From version 2.27.0 a bulb set from Indigo shows the Kelvin you set, as long as the bulb reports the mireds it was sent. A change made somewhere else, such as the bulb's own app or a scene, shows the bulb's own figure. The plugin keeps the setting in memory only, so the first report after the plugin restarts can show the bulb's own figure once, until the next time you set it.

A dimmer with two or more channels, such as a two-gang wall dimmer, comes in as one **Z2M Light** that turns on, off and dims its first channel. Each further channel can have a dimmer of its own — see [Separate devices](#separate-devices-for-extra-readings) below. *Built from the documents, not yet proven on a real dimmer.*

## Z2M Relay

For wall switches, smart plugs and in-wall switch modules. It switches on and off with Indigo's usual controls.

| Shown as | What it means |
|---|---|
| **Power W** | The power the plug is passing right now, in watts. Only on plugs that measure it. |
| **Energy kWh** | The energy used, in kilowatt hours. Only on plugs that measure it. |

A plug that measures power and energy also reports them into Indigo's own energy readings. Indigo's action to reset a device's energy total works too, even though the total itself lives on the plug: the plugin remembers the reading at the moment you reset it and counts on from there.

A switch with two or more channels, such as a two-gang wall switch, comes in as one **Z2M Relay** that switches its first channel. Each further channel can have a device of its own — see [Separate devices](#separate-devices-for-extra-readings) below.

## Z2M Cover

For blinds, curtains and shutters.

**Turn On** opens it, **Turn Off** closes it, and the brightness level sets how far open it is, from 0 (closed) to 100 (fully open). The device list shows **Open** or **Closed**.

| Shown as | What it means |
|---|---|
| **Cover State** | What the blind last reported: open, closed or stopped. |
| **Tilt** | The angle of the slats, on blinds that have them. |

## Z2M Lock

For Zigbee door locks. Indigo's own **Lock** and **Unlock** work on it wherever you use them — the device list, a control page, an action group or a script — and **Turn On** locks it and **Turn Off** unlocks it. The device list shows **Locked** or **Unlocked**.

| Shown as | What it means |
|---|---|
| **Lock State** | The lock's own report of its bolt: locked, unlocked, or not fully locked. A lock that is not fully locked shows as **Unlocked** in the device list. |

## Z2M Thermostat / TRV

For radiator valves and other Zigbee heating controls. It is a real Indigo thermostat, so the room temperature, the heat setpoint and the mode appear in Indigo's usual thermostat controls, and you can change the setpoint and the mode from there. The modes it understands are heat, automatic and off.

Raising or lowering the setpoint starts from the setpoint the valve last reported. Until a valve has reported one, the plugin sends nothing and says so once in the Event Log. **Set Heat Setpoint** gives it one.

| Shown as | What it means |
|---|---|
| **Running State** | Whether the valve is heating right now, as the valve reports it. Indigo's own heating indicator follows it, so its thermostat controls show when the valve is heating. |
| **Valve Position %** | How far open the valve is, on valves that report it. |
| **Preset** | The preset the device says it is in, such as manual, eco or away, in the device's own word. Empty on a device that has none. |
| **Fan Mode** | The fan mode the device reports, in its own word, such as auto, low or high. Empty on a device with no fan. |

### Cooling, presets and fan modes

*Built from the documents, not yet proven on a real device.*

Some Zigbee heating controls do more than heat: an air-conditioning controller cools and has a fan, and many radiator valves have presets. zigbee2mqtt lists what each device has, and the plugin follows that list. A radiator valve that only heats lists none of this, and it works exactly as it did before.

- **Cooling.** Where the device lists a cool mode, Indigo's **Cool** mode is sent to it, and **Heat Cool** is sent as the device's automatic mode, as it always was. Where it lists a cool setpoint, Indigo shows one and you can set it, raise it and lower it. Raising or lowering starts from the cool setpoint the device last reported, and sends nothing until it has reported one.
- **Fan.** Indigo has two fan modes, **Auto** and **Always On**. They are sent as the device's **auto** and **on**, where the device lists them. Its other fan modes, such as low or high, show in **Fan Mode** and can be sent with **Set Device Feature**.
- **Presets.** The **Set Thermostat Preset** action lists the device's own presets and sends the one you choose. See [Actions and triggers](actions-and-triggers.md).

Anything the device does not list is refused with a plain warning in the Event Log, and nothing is sent. Indigo's mode, setpoints and fan mode always show what the device last reported, never what was last sent, so a command the device did not take does not show as taken. A mode Indigo has no word for, such as dry or fan only, leaves Indigo's mode as it was.

A thermostat made before version 2.25.0 gains the two new states when the plugin starts, and **Set Thermostat Preset** lists its presets straight away. Indigo shows a cool setpoint and a fan control for it only after you run **Refresh Device Capabilities** from the plugin's menu, which never happens by itself. The first time a thermostat is found to have cooling, presets or fan modes, when it is made or when that menu item finds them, the Event Log says once that the support is not yet proven and asks for a report.

## Z2M Contact Sensor

For door and window sensors. The device list shows **Open** or **Closed**.

| Shown as | What it means |
|---|---|
| **Contact (closed=true)** | Ticked when the two halves of the sensor are together, meaning the door or window is shut. |

## Z2M Occupancy Sensor

For motion sensors and the newer radar presence sensors, which can tell someone is there even when they are sitting still. The device list shows **Detected** or **Clear**.

| Shown as | What it means |
|---|---|
| **Motion (PIR or mmWave)** | Someone has been detected by either kind of sensing. This is what the device list shows. |
| **PIR Occupancy** | Movement seen by an ordinary motion sensor. |
| **mmWave Presence** | Presence seen by a radar sensor. |
| **Illuminance lux**, **Temperature**, **Humidity %** | Light level, temperature and humidity, on sensors that measure them. |

A sensor that sends a separate `pir` reading shows it as a state of its own, **pir**, and it counts towards **Motion** like the others.

The device reads **Detected** while any of its kinds of sensing says so. If a device stops having one of them, for example when a motion sensor is replaced by a radar sensor under the same name, the plugin leaves the lost one out once zigbee2mqtt's own list of the device's readings no longer has it. A reading missing from one message is never taken as lost.

A Shelly BLU H&T Display ZB says how light the room is as **lightLevel**: dark, twilight or bright. zigbee2mqtt also sends that reading by itself to a topic of its own ending in `/level`, and the plugin lets that one go without a word, as the same reading arrives with the rest. *Built from the documents, not yet proven on a real sensor.*

## Z2M Water Leak Sensor

For water and flood sensors. The device list shows **OK**, or **Leak!** when it finds water.

| Shown as | What it means |
|---|---|
| **Water Leak** | Ticked while the sensor detects water. |
| **Temperature** | The temperature, on leak sensors that measure it. |

## Z2M Temperature Sensor

For temperature and humidity sensors and small weather sensors. The device list shows the temperature.

| Shown as | What it means |
|---|---|
| **Temperature C**, **Humidity %**, **Pressure hPa**, **Illuminance lux** | Whichever of these the sensor measures. |

## Z2M Soil Moisture Sensor

*Built from the documents, not yet proven on a real sensor.*

For plant and soil sensors, such as the HOBEIAN ZG-303Z and the Third Reality 3RSM0347Z. The device list shows the soil moisture as a percentage.

| Shown as | What it means |
|---|---|
| **Soil Moisture %** | How wet the soil is. |
| **Temperature C**, **Humidity %**, **Illuminance lux** | Whichever of these the sensor also measures. Some sensors report the soil moisture as humidity as well, so the two can read the same. |
| **Battery** | The battery level. |

A sensor is made this kind only when it is first created, from version 2.27.0. One made before then as a **Z2M Temperature Sensor** stays as it is, and **Change Device Type...** in the plugin menu can move it across when you want. The first time a soil moisture sensor is made, the Event Log says that this support is not yet proven and asks for a report.

## Z2M Sensor

For any sensor that does not fit one of the kinds above, such as smoke alarms and sensors that measure several different things. It carries whichever of these the device reports:

| Shown as | What it means |
|---|---|
| **Smoke** | Ticked while a smoke alarm is sounding. |
| **gas**, **carbonMonoxide** | Ticked while a gas or carbon monoxide alarm is sounding. These appear the first time the device reports them. |
| **Water Leak**, **Motion**, **Contact** | As on the sensors above. |
| **Temperature**, **Humidity %**, **Pressure hPa**, **Illuminance lux** | As on the sensors above. |

The device list shows the most important of these. An alarm comes first: the device is on, and shows **Smoke!**, **CO!**, **Gas!** or **Leak!**, while any one of them is sounding, and it shows **OK** only when none is. One alarm clearing does not cancel another that is still sounding. With no alarm reading at all, the device follows motion, then a door or window.

Every smoke, gas and carbon monoxide alarm comes in as a **Z2M Sensor**, even one that also measures temperature and humidity, because this is the kind whose on and off follows the alarm. Versions before 2.11.0 made such an alarm a **Z2M Temperature Sensor**, whose on and off never moves. If you have one, the log shows an error each time it reports smoke. Its **Smoke** reading still works, so a trigger on that still fires. To make it a proper alarm, delete it and run **Discover & Create Devices**, but it gets a new device number, so anything pointing at it must be pointed at the new one.

## Z2M Button / Scene

For wireless buttons, remotes and scene switches. They send a press rather than holding a state, so the device shows the last thing that happened.

| Shown as | What it means |
|---|---|
| **Last Action** | The last press, such as **Single**, **Double**, **Hold** or **Release**, or a remote's own actions such as **Brightness Move Up**, **Arrow Left Click** or, on a dial, **Rotate Left** and **Rotate Right**. Anything the plugin does not have a name for shows as **Other**. This is what the device list shows. |
| **Last Button** | Which button was pressed, on a remote with several. |
| **Press Count** | Goes up by one with every press, so you can trigger on a second press that is the same as the first. |

A press is something that happens, not something that stays, so a button's own on and off state is not used and stays off. Before 2.20.9 it turned on at the first press and never turned off again. A button left showing on goes off at its next press. Trigger on **Press Count**, or better, use the **Zigbee Button Pressed** trigger.

Only a press that arrives live counts. The broker can keep a device's last message and hand it back each time the plugin connects, and a press in one of those is old news: it does not move **Press Count**, **Last Action** or **Last Button**, and it runs no trigger.

A dial or rotary remote, such as the Tuya ERS-10TZBVK-AA or an IKEA SYMFONISK, says how far it was turned as well as which way. Those figures arrive as states of their own, such as **actionStepSize**, **actionRate** and **actionTransitionTime**, and from version 2.27.0 they are written before **Last Action**, so a trigger on the press reads the step of that turn. zigbee2mqtt sends them only with a turn, so a plain press leaves the last turn's figures in place. *Built from the documents, not yet proven on a real dial.*

The [Actions and triggers](actions-and-triggers.md) page shows how to run something on a particular press.

## Z2M Repeater

For Zigbee repeaters and range extenders, and for coordinator boxes such as the SMLIGHT SLZB-06 and SLZB-07 when they act as repeaters. A repeater only passes messages on, so the device list shows **Online** or **Offline** rather than on and off, and it takes no commands.

## Z2M Group Light and Z2M Group Switch

A group made in zigbee2mqtt's web page becomes one Indigo device. Switching it sends one Zigbee message to every member at once, so the lights in it change together rather than one after another, and on a control page, in a schedule or in HomeKit it is just one more light or switch.

- A group with at least one light in it is a **Z2M Group Light**, with brightness, and colour or shade of white if any member can do them. A member that cannot simply ignores that part.
- A group of switches and plugs is a **Z2M Group Switch**.
- A group of sensors or blinds is left alone, and so is zigbee2mqtt's own **default_bind_group**.

The plugin makes the device by itself as soon as you add the first member to a new group, or you can run **Discover & Create Devices**. Rename the group in zigbee2mqtt and the Indigo device follows, unless you have given it a name of your own.

| Shown as | What it means |
|---|---|
| **Members**, **Member Names** | How many devices are in the group, and which. |
| **Availability** | **online** while any member is. |
| **Scenes** | The Zigbee scenes stored for the group, with their numbers. See [Actions and triggers](actions-and-triggers.md). |

zigbee2mqtt shows a group as on when any member is on, and off only when they all are. The plugin works a group's state out the same way from its members when zigbee2mqtt sends its list of groups, as it does when the plugin starts or reconnects, and again whenever a member turns on or off. Once zigbee2mqtt has sent the group's own state since the plugin last connected, the plugin follows that instead. Only members that are answering count, so a lamp switched off at the wall is left out the next time the state is worked out. If none is answering, the state is left as it was. A group has no state of its own to ask for, so **Send Status Request** works it out from the members too.

If you delete a group in zigbee2mqtt, its Indigo device shows the error **not in zigbee2mqtt**, sends nothing, and the Event Log says so once. Delete the device, or make the group again in zigbee2mqtt and the device is used again. Its name is free meanwhile, so a device renamed to it in zigbee2mqtt takes it.

## Z2M Coordinator

One for each zigbee2mqtt you run, made with **Plugins → Zigbee2MQTT Bridge → Create Coordinator Devices**. The device list shows zigbee2mqtt's status, such as **online**.

| Shown as | What it means |
|---|---|
| **Status** | Whether zigbee2mqtt is **online** or **offline**. **not answering** means the plugin asked zigbee2mqtt for a health check and had no reply within 30 seconds, which is how a zigbee2mqtt that has stopped is found after the broker restarts. |
| **MQTT Connected** | Whether the plugin is connected to the MQTT broker. While it is false, everything else here is the last value heard. |
| **Availability Tracking** | Whether zigbee2mqtt reports devices going offline: **enabled**, **some devices**, **disabled**, **probably off** or **unknown**. Without it a dead device never turns red. |
| **Battery Device Offline After** | How long zigbee2mqtt lets a battery device stay silent before it calls it offline, for example **25 h**. Empty when zigbee2mqtt does not say. |
| **Z2M Version**, **Coordinator Type**, **Coordinator Firmware** | The version of zigbee2mqtt, the kind of Zigbee radio it runs, and the firmware revision the radio reports, such as **20240710** for a Texas Instruments radio. Firmware stays empty when zigbee2mqtt does not say. |
| **Permit Join**, **Permit Join End** | Whether pairing is open, and when it closes. |
| **Network Channel**, **PAN ID**, **Extended PAN ID** | The radio channel and identity of your Zigbee network. |
| **Device Count** | How many devices zigbee2mqtt has. |
| **Restart Required** | Ticked when zigbee2mqtt says it needs restarting for a setting to take effect. |
| **Log Level** | How much zigbee2mqtt is writing to its own log. |
| **Last Update** | When the plugin last updated this device. |
| **Host Memory %**, **Host Load (1 min)** | How hard the computer running zigbee2mqtt is working. |
| **Z2M Memory MB**, **Z2M Uptime** | How much memory zigbee2mqtt is using, and how long it has been running. |
| **MQTT Queued**, **MQTT Published**, **MQTT Received** | How many messages zigbee2mqtt has waiting, has sent and has received. |
| **Health Reported** | When zigbee2mqtt last sent a health report with its host's memory use in it, which it does every ten minutes. It says how old **Host Memory %** is, so it does not move for a report that left the figure out. |
| **Last Event**, **Last Event Device**, **Last Event Time** | The last network event on this zigbee2mqtt — a device joining or leaving, say — which device it was about, and when. |
| **Last Announced Device**, **Last Announcement Time** | The last device to announce itself on this zigbee2mqtt, and when. Only an announcement changes them, so a later event cannot overwrite them before a trigger's actions read them. |
| **Recent Announcements** | The announcements of the last 15 minutes, newest first and at most ten, as JSON text for a script to read. See [Actions and triggers](actions-and-triggers.md#knowing-which-device-it-was). |
| **Offline Devices**, **Offline Device Names** | How many of your devices on this zigbee2mqtt are offline right now, and which. One place to watch the whole network from, on a control page or in a trigger. |
| **Missing Routers**, **Missing Router Names** | What **Check for Missing Routers** last found. |
| **Low Battery Devices**, **Low Battery Device Names** | How many of your devices on this zigbee2mqtt have a battery below the **Low Battery Below** figure in the plugin's settings, 20% to start with, or that zigbee2mqtt says is low, and which. A device that has not sent a battery reading yet is left out. The names are cut short with a count of the rest once they pass 200 characters. Read again every minute. |
| **Last Backup** | When **Back Up zigbee2mqtt** last saved a backup of this zigbee2mqtt. |

## Separate devices for extra readings

A presence sensor that also measures temperature, humidity and light keeps all of it on one device. If you would rather have, say, its temperature as a proper Indigo temperature sensor — to show on a control page, or to offer to HomeKit — you can split it out.

Double-click the device, and if it measures anything that can be split out, a **Separate Devices** section at the bottom lists it: **Temperature**, **Humidity**, **Illuminance** or **Pressure**. Tick one and click **Save**.

The plugin makes a new device with the original's name and the reading added, such as **Hall Sensor [Temperature]**, grouped with the original in the device list. The original device keeps everything it had, so every trigger, script and control page pointing at it carries on as before.

The same goes for a switch with more than one channel. Its own device switches the first channel, and the section offers each of the others, such as **Channel L2**. Tick it and click **Save**, and the plugin makes a **Z2M Switch Channel** device, such as **Landing Switch [Channel L2]**, that switches on and off with Indigo's usual controls and follows that channel alone.

A dimmer with more than one channel works the same way. Its own device dims the first channel, and the section offers each of the others. Tick one and click **Save**, and the plugin makes a **Z2M Dimmer Channel** device, such as **Hall Dimmer [Channel L2]**, that turns on, off and dims with Indigo's usual controls and follows that channel alone. It has no colour or white temperature of its own. The first time one is made, the Event Log says that this support is built from zigbee2mqtt's documents and not yet proven, and asks for a report. *Built from the documents, not yet proven on a real dimmer.*

A split-out device turns red with the original. When zigbee2mqtt says the original is offline, or the plugin marks it **bridge down**, the split-out device shows the same, so its last reading never passes for a live one. It clears when the original does.

If you untick the box later, the plugin does not delete the new device, in case something points at it. It takes it out of the group and adds **[UNUSED** and the date to its name, so you can delete it yourself when you are sure.
