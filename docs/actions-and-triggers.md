---
title: Actions and triggers
nav_order: 5
---

# Actions and triggers

## Indigo's usual controls

Lights, plugs, blinds, locks and radiator valves answer Indigo's standard controls wherever you use them — the device list, a control page, a schedule, a trigger or an action group:

- **Lights** — Turn On, Turn Off, Toggle, Set Brightness, Brighten By and Dim By, and on bulbs that have them, colour and white temperature.
- **Plugs and switches** — Turn On, Turn Off and Toggle.
- **Groups** — the same as a light or a switch, for every member at once.
- **Blinds** — Turn On opens, Turn Off closes, and Set Brightness sets how far open, from 0 (closed) to 100 (open).
- **Locks** — Lock and Unlock. Turn On locks and Turn Off unlocks, too.
- **Radiator valves** — set the heat setpoint, raise or lower it, and change the mode to heat, automatic or off. Raising or lowering needs a setpoint the valve has reported, so until it has reported one the plugin sends nothing and says so in the Event Log.

**Send Status Request** asks zigbee2mqtt to read the device's current state and send it. It only reads, and changes nothing on the device. A light, plug, blind, lock or valve is asked for its own state, where zigbee2mqtt says that state can be read. The plugin asks in the same way by itself when it starts and after it reconnects, and then only asks devices that can answer: a battery sensor or a button is asleep, so it is not asked. Any other device is asked for every reading zigbee2mqtt says it can read, so one that only sends its readings by itself, as most battery sensors do, is not asked at all, and the plugin's own log says so. A group has no state of its own, so the plugin works it out from the members that are answering instead, and leaves it as it was when none is. A repeater takes no other command.

## The plugin's own actions

These are under **Device Actions** when you add an action.

| Action | What it does |
|---|---|
| **Set Color Temperature** | For a light that can change its shade of white. Set **Color Temperature (Kelvin)**, from 1000 to 10000 — about 2700 for a warm white, 4000 for a neutral white, 6500 for a cold daylight white. It switches the light on if it is off. |
| **Set Brightness / Position** | For a light, sets its brightness from 0 to 100%, where 0 switches it off. For a blind, sets how far open it is. |
| **Set Cover Position** | For a blind, sets how far open it is, from 0 (fully closed) to 100 (fully open). |
| **Refresh Device State** | The same as **Send Status Request**: asks zigbee2mqtt to read the device's current state. Its window holds a note and nothing to set. |
| **Hold Reporting Settings** | Gives the device reporting figures to keep, the same as **Hold Reporting Settings...** in [the plugin menu](plugin-menu.md), which explains the figures. It sends nothing unless **Send now** is ticked. A script can run it with `source`, `figures`, `copyTo` and `applyNow`. |
| **Set Device Feature** | Sets one thing a device can be told that no other action covers, such as a plug's power-on behaviour, a sensor's sensitivity or a siren's volume. Choose the feature from the list zigbee2mqtt gives for that device, then the value, and the window checks it before it saves — see below. |
| **Set zigbee2mqtt Device Option** | Changes one of the settings zigbee2mqtt keeps about a device, such as a temperature offset or how long it holds occupancy, the same as **zigbee2mqtt Device Options...** in [the plugin menu](plugin-menu.md) — see below. |
| **Set Thermostat Preset** | For a thermostat that has presets, such as manual, eco or away. The list shows that device's own presets, as zigbee2mqtt gives them, and the one you choose is sent once. A thermostat with no presets is refused with a warning. A script gives it the preset's name as `preset`. Built from the documents, not yet proven. |
| **Publish Custom Payload** | Sends a device a setting, or anything else, in the form zigbee2mqtt understands, for anything the other actions do not cover — see below. |
| **Cancel Device Firmware Update** | Cancels a scheduled update, or stops one that is installing. |
| **Stop Blind** | Stops a blind where it is, part way up or down. |
| **Store Zigbee Scene** | For a group or a light. Saves what the lights are doing right now — on or off, brightness and colour — as a scene, in each light's own memory. Choose **A new scene** and give it a name, or choose an existing scene to replace it. |
| **Recall Zigbee Scene** | Puts every light in the group back as the scene stored it, all at the same moment. |
| **Remove Zigbee Scene** | Deletes a stored scene from the lights. |
| **Fade Light to Brightness** | Changes a light to the brightness you set, gradually, over the number of seconds you set. 0% fades it off. The bulb does the fading itself. One that cannot fade simply changes at once. |
| **Identify** | Makes the device show which one it is, usually by blinking or beeping for a few seconds. It is accepted only for a device zigbee2mqtt says can do this. A battery device must be awake. |
| **Start Light Effect** | For a single light. Starts one of the effects zigbee2mqtt says that light has, such as blink, breathe or candle. The list shows only that light's own effects. Where it lists a stop or finish effect, choose that to end one early. |
| **Start Brightening or Dimming** | For a light or a group. The light gets brighter or dimmer, at the speed you set, until **Stop Brightening or Dimming** — made for a button held down to dim and let go to stop. Full brightness is 255, so the starting speed of 40 takes about six seconds from dim to full. Tick **Turn on from off** to let a light that is off come on as it brightens. In case the stop never arrives, the plugin sends a stop itself after the number of seconds you set, 10 to start with. Any other command from Indigo to the light cancels that safety stop and does not stop the light, so end a move with the Stop action. The safety stop is kept in the plugin's memory only, so a restart of the plugin in the middle of a move loses it. |
| **Stop Brightening or Dimming** | Stops the light where it has got to. |
| **Start Warmer or Cooler** | The same for the shade of white, on a light or group that can change it. The light gets warmer or cooler until **Stop Warmer or Cooler**, or until the plugin's own stop after the seconds you set, which works as it does for brightening and dimming. |
| **Stop Warmer or Cooler** | Stops the shade of white where it has got to. |
| **Set Cover Tilt** | For a blind with slats that tilt, sets the tilt from 0 to 100. It is accepted only for a blind zigbee2mqtt says can tilt. |
| **Set Up Zigbee Device Again** | Asks zigbee2mqtt to run the device's setup again, as it does when a device first pairs. It is the usual cure for a device that has stopped reporting. A battery device must be awake: press its button or set off its sensor first. |

These are under the plugin's own name, not **Device Actions**. Most act on zigbee2mqtt itself. **Update Device Firmware** is here so that an update, which can leave a device unusable if it is interrupted, is not filed beside Turn On and Toggle:

| Action | What it does |
|---|---|
| **Update Device Firmware** | Starts a firmware update on the device you choose, if one is waiting. To start with it installs now on a device that runs from the mains, and the next time a battery device asks for one. You can choose **Now** or **The next time the device asks** instead. It does nothing on a device with no update waiting. See [Firmware updates](firmware-updates.md). |
| **Back Up zigbee2mqtt** | Saves zigbee2mqtt's settings and list of devices to the backup folder set in the plugin's **Configure** window, for one zigbee2mqtt or all of them. Run it from a schedule once a week, say. See [Settings](settings.md). |
| **Report Zigbee Network Map** | Writes the network map report to the log — see [The plugin menu](plugin-menu.md). |
| **Check zigbee2mqtt for Missing Routers** | Asks zigbee2mqtt whether any router it knows about has stopped answering, and writes the answer to the log and the coordinator device. |
| **Restart zigbee2mqtt** | Restarts the zigbee2mqtt you choose. Every device on it stops answering for about half a minute. With the **Zigbee2MQTT Bridge Needs a Restart** trigger, it can restart zigbee2mqtt in the night after you change one of its settings. |
| **Enable Zigbee Pairing** | Lets new devices join one zigbee2mqtt, or all of them, for 1 to 254 seconds, through the coordinator or through a router you choose. It is the same as **Enable Pairing...** in the plugin menu, so a control page button or a schedule can open the network. |
| **Disable Zigbee Pairing** | Stops new devices joining one zigbee2mqtt, or all of them, straight away. |
| **Set zigbee2mqtt Log Level** | Sets zigbee2mqtt's own log level, and puts the old one back after 15 minutes or an hour, or never — see **Set zigbee2mqtt Log Level...** in [The plugin menu](plugin-menu.md). A second change asked for before zigbee2mqtt has answered the first is not sent, and the Event Log says so: leave a few seconds between two of these in one action group. |
| **Re-apply Reporting** | Sends the held reporting figures that differ from what zigbee2mqtt has, for one device or for every device that holds any. See **Re-apply Reporting...** in [The plugin menu](plugin-menu.md). Only reporting requests are sent, so it is safe on a schedule. |
| **Change Device Type** | Gives one device another kind in place, the same as **Change Device Type...** in [The plugin menu](plugin-menu.md), with the same checks. It is here for a script that has many devices to change. Run it only on purpose: it is not yet proven, and it changes which states the device has. |
| **Replace a Device** | Points one Indigo device at the zigbee2mqtt device that has taken the place of a failed one, the same as **Replace a Device...** in [The plugin menu](plugin-menu.md), with the same checks and the same **Yes, move it** tick. A script gives it the new device's IEEE address as `newDevice` and `confirm` as true. If a check fails it changes nothing and the Event Log says why. Nothing is sent to zigbee2mqtt or to a device. Run it only on purpose: it is not yet proven. |

If one of the actions that act on zigbee2mqtt itself names one the plugin no longer listens to, because a **Topic Prefix** has changed since you saved the action, it does nothing and the Event Log says so. Open the action and choose again.

### Zigbee scenes

A Zigbee scene is kept in the lights themselves, so recalling one is a single message and every light changes at once, however many are in the group. To make one, set the lights how you want them, then run **Store Zigbee Scene** once — from an action group, say. After that, **Recall Zigbee Scene** brings it back from a schedule, a trigger or a control page.

The scenes listed are the ones zigbee2mqtt says are stored, so a new one appears a moment after you store it. A group device's **Scenes** state lists them too.

**A new scene** takes the lowest number not in use. If you give it the name of a scene already stored, that scene is replaced instead, so an action group that stores **Evening** keeps one Evening however often it runs. With no name, each run makes another scene, until the lights have no room for more. Until zigbee2mqtt has sent its list of scenes, in the first moments after the plugin starts, say, the plugin cannot tell which number is free, so it stores nothing and says so in the Event Log. Replacing a scene you choose from the list works at any time.

### Set Device Feature

Every Zigbee device has things it can be told beyond on and off, and zigbee2mqtt lists them for each one. This action sets one of them, once, from a trigger, a schedule or a control page, without your having to know how zigbee2mqtt spells it.

1. Add the action and choose the device.
2. Choose the **Feature**. Under **Settings and controls** the list holds what zigbee2mqtt says that device can be told and reports back. Under **Commands** it holds the things the device can be told that report nothing back, such as a restart or a self-test.
3. Give the value. A feature with a fixed set of choices shows them in a list, an on or off feature shows a tick box, and a number shows what it takes: its range, its step, its unit and any names it also takes, such as **previous**.

The window checks the value against what zigbee2mqtt says the device takes, and will not save one it would refuse. When the action runs, it checks again and sends the value once. It never sends it a second time.

### Set zigbee2mqtt Device Option

*Built from the documents, not yet proven on a running zigbee2mqtt.*

zigbee2mqtt keeps some settings of its own about each device. They are not settings of the device: they change what zigbee2mqtt does with what the device sends. A temperature sensor has an offset to correct its reading and a number of decimal places, a motion sensor has the time occupancy is held, a light has a fade time, and every device has a few more, such as **debounce**, which joins a burst of messages into one. Until now they could only be changed in zigbee2mqtt's own pages.

1. Add the action and choose the device.
2. Choose the **Option**. The list shows the device's own options first, then the ones every device has. Each row says what the option takes and what it is set to now.
3. Give the new value. A list is typed with commas between its items.

The window checks the value against the option: its kind, its range and its step. When the action runs it checks again, then sends zigbee2mqtt one request, once. zigbee2mqtt answers with what the option was and what it is now, and whether zigbee2mqtt has to be restarted for the change to take effect. For the action, that answer goes to the plugin's own log file. A restart that is needed, an answer that does not match what was asked, and an error all go to the Event Log. If zigbee2mqtt has not answered within a minute the Event Log says so, and the request is not sent again.

A script gives the option's name as `option` and its value as `value`.

Some options are never offered, whatever zigbee2mqtt lists: **disabled** and **friendly_name**, which change the device in zigbee2mqtt itself, **retain**, **qos** and **retention**, which change what the MQTT broker does with the device's messages, and any option to do with a secret, such as a lock's PIN. An option made of several values together cannot be set from here, and an option cannot be cleared. Use zigbee2mqtt's own pages for those.

Take care with the options that filter values out: a value zigbee2mqtt no longer publishes is a value the Indigo device no longer hears. Turning **availability** off for a device means it never shows as offline.

- A feature the plugin already keeps at a value, in the device's own **Device Settings**, is marked **held** in the list. Change it here and the plugin puts its own value back the next time the device reports, and the plugin's own log says so. To change the value kept, use the device's **Device Settings** section, described on the [Settings](settings.md) page.
- The list cannot show a value kept by a script of your own, or by a lock on the device itself. Those put the value back in the same way.
- A feature whose name suggests it restarts or resets the device is marked **take care**. Think twice before putting one in a schedule.
- A battery device must be awake to take a change: press its button or set off its sensor first.
- The list also holds what Indigo's own controls cover, such as on and off and brightness, because zigbee2mqtt lists them too. Indigo's own actions are the easier way to those.
- A group is not offered, and neither is one half of a light's colour or a feature that takes a list of values. Use **Publish Custom Payload** for those.
- If zigbee2mqtt has not yet sent its description of the device, or no longer lists the feature, the action sends nothing and the Event Log says why.

A script can run it too, giving the feature's zigbee2mqtt name and a plain `value`. A feature that sits inside another joins the two names with two underscores, as in `color_options__execute_if_off`:

```python
plugin = indigo.server.getPlugin("com.clives.indigoplugin.z2mbridge")
plugin.executeAction("setDeviceFeature", deviceId=123456789,
                     props={"feature": "power_on_behavior", "value": "previous"})
```

Built from zigbee2mqtt's documents, not yet proven on hardware: a feature that sits inside another, such as **Color options: Execute if off**, and the write-only commands. The window itself has not yet been seen in the Indigo client.

### Publish Custom Payload

Every Zigbee device has settings zigbee2mqtt can change — a sensor's sensitivity, the brightness of a plug's indicator light, a child lock. zigbee2mqtt's web page shows them under each device, with their names. This action sends one or more of them.

Type the settings into **JSON payload**, written the way zigbee2mqtt names them, in curly brackets, such as:

```
{"motion_sensitivity": "high"}
```

The action window checks the text is in the right form when you click **Save**, so a mistake shows there rather than when the action runs.

A battery device only listens while it is awake, so a setting sent to a sleeping sensor may not arrive. Pressing its button, or setting off its motion sensor, usually wakes it. For a setting you want kept, the **Device Settings** section of the device's own settings window is the better choice, because it puts the setting back whenever the device forgets it — see [Settings](settings.md).

## Running something on a button press

1. Create a new trigger and set its type to **Zigbee2MQTT Bridge Event**, then **Zigbee Button Pressed**.
2. Choose the device, and the press — **single**, **double**, **hold** and so on, or **Any press**. The presses listed are the ones zigbee2mqtt says that device can send.

It runs on every press, even the same press twice in a row. It works for wireless buttons and for wall switches that send presses as well as switching a light.

On a dial, choose **rotate_left** or **rotate_right**, or a step such as **brightness_step_up**. How far it was turned is in the device's **actionStepSize** state, with **actionRate** and **actionTransitionTime** where the dial sends them, and the trigger's actions can read them, as they are written before the trigger runs.

Before version 2.13.0 the way to do this was a **Device State Changed** trigger on the button's **Button Action** or **Press Count**. Those triggers still work, but a trigger on **Button Action** runs only when the kind of press changes, so pressing the same way twice runs it once.

## The plugin's triggers

These are under **Zigbee2MQTT Bridge** when you create a new trigger. To start with, each runs for any device on any zigbee2mqtt you connect, so none of them needs setting up. If you want, a trigger about a device can watch one zigbee2mqtt, one device, or both, and a trigger about zigbee2mqtt itself can watch one zigbee2mqtt. Choose **Any device** or pick one from the list, which also holds devices zigbee2mqtt knows that are not in Indigo yet. For a device that has not joined yet, choose **A name or address typed below** and type its zigbee2mqtt name, or its address (0x and 16 characters), which stays the same if the device is renamed. A trigger saved before version 2.22.0 holds no choice, and runs for any device on any zigbee2mqtt, as it always did.

| Trigger | When it runs |
|---|---|
| **Zigbee Device Joined the Network** | A new device joins. |
| **Zigbee Device Left the Network** | A device leaves the network. |
| **Zigbee Device Announced Itself** | A device says hello after a battery change, a power cut or a restart. This happens now and then without anything being wrong. To tell which device it was, see below. |
| **Zigbee Device Interview Failed** | zigbee2mqtt could not finish setting up a newly paired device. |
| **Zigbee Device Interview Succeeded** | zigbee2mqtt finished setting up a newly paired device. |
| **Zigbee Device Rejoined (leave count rose)** | zigbee2mqtt's health report shows a device dropped off the network and joined again. |
| **Zigbee Device Changed Network Address** | zigbee2mqtt's health report shows a device took a new place in the network. |
| **Zigbee Command Not Answered** | zigbee2mqtt says a device did not take a command the plugin sent. It runs once for each problem, which lasts until the device next reports — see below. |
| **Zigbee Device Firmware Update Available** | A device has a firmware update waiting. It runs once when the update appears, not again while it waits. |
| **Zigbee Device Firmware Update Finished** | A firmware update has finished and the device is running the new version. |
| **Zigbee Device Firmware Update Failed** | A firmware update ended with the device still on the old version. |
| **Zigbee2MQTT Bridge Went Offline** | zigbee2mqtt itself stops, or stops answering the plugin's health check. It does not run for where zigbee2mqtt already stands just after the plugin starts, only for a change after that. |
| **Zigbee2MQTT Bridge Came Online** | zigbee2mqtt comes back after going offline or not answering. It runs when the plugin hears from zigbee2mqtt itself, not when the broker hands back a message it kept from before, and not for where zigbee2mqtt already stands just after the plugin starts. |
| **Zigbee2MQTT Bridge Needs a Restart** | zigbee2mqtt says it needs restarting for a setting to take effect. It runs when zigbee2mqtt says so while the plugin is listening, not each time the plugin starts or reconnects while the request stands. The coordinator device's **Restart Required** shows a request that stands. |
| **Number of Offline Zigbee Devices Changed** | A device has gone offline, or come back. The coordinator device's **Offline Devices** says how many are offline now, and **Offline Device Names** which ones. |
| **Low Battery Count Changed** | The number of devices with a low battery has gone up or down: below the **Low Battery Below** figure in the plugin's settings, or flagged low by zigbee2mqtt. Choose one zigbee2mqtt, or **All bridges**. The coordinator device's **Low Battery Devices** says how many are low now, **Low Battery Device Names** which ones, and **Last Event Device** the device or devices that changed. The plugin checks every minute, and the first check after it starts only takes stock, so a battery that was already low does not set it off. The plugin itself logs nothing and sends no alert, so this trigger is where you decide what happens. |
| **Zigbee Button Pressed** | A button press — see above. Unlike the others, this one asks which device and which press. |

The two health-report triggers can run up to ten minutes after the event, because zigbee2mqtt sends its health report every ten minutes.

### When a device does not take a command

A command can leave Indigo, reach zigbee2mqtt and still not reach the device, because the device is switched off at the wall, out of range or asleep. zigbee2mqtt says so in its own log, and the plugin listens for it.

When zigbee2mqtt says a device did not take a command the plugin sent in the last minute and a half:

- the device's **Last Command Problem** says what was sent and why it was not taken, in plain words with zigbee2mqtt's own words after them, and **Last Command Problem Time** says when (`lastCommandProblem` and `lastCommandProblemTime` in a script)
- the **Zigbee Command Not Answered** trigger runs, once, and the coordinator device's **Last Event Device** names the device
- one line goes to the plugin's own log file.

To have it in the Event Log, tick **Show Command Problems in the Event Log** in the plugin's **Configure** window, which is off to start with. With it ticked, the same line is a warning in the Event Log as well. Without it, the line is routine activity like any command the plugin sends, so it reaches the Event Log only if you have asked for routine activity or debug detail there.

The problem stands until the device next reports anything. While it stands, further commands it does not take are counted in the plugin's own log and neither run the trigger nor warn again. When the device reports, both states are emptied.

- If three or more devices fail within a few seconds of each other, as they do when a router they share loses power, they make one line with a count and some of the names, not one line each. The trigger still runs for each device.
- A device zigbee2mqtt already reports offline has its states filled in, and neither runs the trigger nor warns: you have been told about it once already.
- Only commands count that you or your automations sent through the plugin. The plugin asking a device for its state, and the plugin putting back a setting it keeps, never count.
- A command on one channel of a multi-way switch is marked on the switch's main Indigo device, because a channel's own device has no **Last Command Problem**.
- zigbee2mqtt's line does not say who sent the command. Once the device has reported the change the plugin asked for, the plugin no longer counts that command. Until then, if another program sends the device the same thing within a minute and a half of the plugin and that fails, it is taken for the plugin's.
- For a group, the trigger's **Device** list does not hold it, so choose **A name or address typed below** and type the group's zigbee2mqtt name.

zigbee2mqtt has to be publishing its log for this to work, which it does unless you have turned that off. It also leaves out a line that is the same as the one before it, so two identical failures in a row may arrive as one. The plugin reads the wording of zigbee2mqtt 2.x, taken from its source, and this has not yet been proven against a live failure.

The setting **Log Other zigbee2mqtt Warnings and Errors** copies zigbee2mqtt's other warnings and errors into the plugin's own log file, each at most once in ten minutes with a count of repeats. It is off to start with, and those lines stay out of the Event Log unless **Show Debug Info in Event Log** is ticked as well.

### Knowing which device it was

A trigger does not carry the device's name itself, so the plugin writes it onto the **Z2M Coordinator** device first: **Last Event** says what happened, **Last Event Device** names the device, and **Last Event Time** says when. If you have made the coordinator device with **Plugins → Zigbee2MQTT Bridge → Create Coordinator Devices**, your trigger's actions can read the device name from there — to put it in a notification, for example.

Every event writes those three, so on a busy network another event can change them before your actions have read them. For **Zigbee Device Announced Itself**, read **Last Announced Device** and **Last Announcement Time** instead (`lastAnnounceDevice` and `lastAnnounceTime` in a script). Only an announcement writes them, and they are written with the others, before the trigger runs.

**Recent Announcements** (`recentAnnounces`) lists the announcements of the last 15 minutes, newest first and at most ten, as JSON text. Each entry gives `device` (the name zigbee2mqtt uses), `time` (as **Last Announcement Time** shows it), `epoch` (the same moment in seconds, which a script should use, because the clock change in October makes the local time run backwards) and `onBefore`. A device that announces itself again is listed again.

`onBefore` says whether a light or switch was on (`true`) or off (`false`) as the plugin knew it when the announcement arrived, before anything the device reported afterwards. A bulb that comes back after a power cut often switches itself on and reports that a second or two later, so `onBefore` tells a light somebody had on from one that lit itself. It is `null` when the plugin cannot say: the device is not in Indigo, is not a light or switch, was offline or in error, or had come back from being offline only moments before. A device can announce more than once as it powers up, and a later announcement may arrive after it has reported itself on. So an announcement within 60 seconds of the first one of its burst repeats that first entry's `onBefore`, `null` included, and the first announcement of the burst decides. The 60 seconds are counted from that first announcement, not from the latest one, so a device that keeps announcing is read afresh once a minute has passed.

## Not yet proven on real hardware

The plugin covers more than its author's own devices, so the parts below are built from zigbee2mqtt's documents and source alone, and nobody has yet seen them work on a real device. Each stays listed here until someone has. If you use one, a report on the [Indigo forum](https://forums.indigodomo.com) or as a GitHub issue, naming the device and saying what happened, is welcome whichever way it went.

| Part | Standing |
|---|---|
| **Start Brightening or Dimming** and **Start Warmer or Cooler**, with their stops, including **Turn on from off** | Built from the documents, not yet proven |
| **Start Light Effect** | Built from the documents, not yet proven |
| **Identify**, and the values a device takes for it | Built from the documents, not yet proven |
| **Set Cover Tilt** | Built from the documents, not yet proven |
| **Enable Zigbee Pairing** through a chosen router | Built from the documents, not yet proven |
| **Interview a Device Again...** | Built from the documents, not yet proven |
| **Set zigbee2mqtt Log Level**, and that zigbee2mqtt reports the new level straight away | Built from the documents, not yet proven |
| A trigger that watches one device or one zigbee2mqtt | Built from the documents, not yet proven |
| **Set Device Feature** | Built from the documents, not yet proven |
| **Zigbee Command Not Answered**, **Last Command Problem** and the Event Log warning | Built from zigbee2mqtt's source, not yet proven |
| **Hold Reporting Settings** and **Re-apply Reporting**, and the request under the newer name zigbee2mqtt 3.0 is to need | Built from zigbee2mqtt's source, not yet proven |
| **Change Device Type** | Built from Indigo's documents, not yet proven on a real Indigo server |
| **Replace a Device** | Built from the documents, not yet proven on a real Indigo server |
| **Set zigbee2mqtt Device Option**: the request, zigbee2mqtt's answer, and that its settings message holds each device's options | Built from the documents, not yet proven |
| **Set Thermostat Preset**, and a thermostat's **Cool** mode, cool setpoint and fan modes | Built from the documents, not yet proven |
| A multi-gang dimmer: its device following the first channel, and a **Z2M Dimmer Channel** for each further one | Built from the documents, not yet proven |
| A **Z2M Soil Moisture Sensor** | Built from the documents, not yet proven |
| A Shelly BLU H&T Display ZB's light level, and its separate `/level` message let go | Built from the documents, not yet proven |
| A dial's turn reaching **Last Action** and the **Zigbee Button Pressed** trigger, with its step size, rate and transition time | Built from the documents, not yet proven |
| The windows of **Refresh Device State** and the three Stop actions, which hold a note only | Not yet seen in the Indigo client |
