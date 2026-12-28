---
title: Version history
nav_order: 10
---

# Version history

The newest version is at the top.

## 2.27.4 — 28 December 2026

- **A lock on a named endpoint shows whether it is locked.** Some locks report their state under a second name, such as `state_l1`. The plugin sent commands to that name but read the state from the plain one, so the device never followed the lock. It now reads the name it commands, and falls back to the plain one if the other is absent or blank. On a device with several locks only the first is followed, as before. Tested on made-up messages only, not on a real lock.

## 2.27.3 — 17 December 2026

A patch with comments only. Three places that deliberately do not leave out a device that Replace a Device switched off and kept now say why in the code. Nothing the plugin does changes.

## 2.27.2 — 17 December 2026

A patch that finishes what 2.27.1 began for replaced devices.

- The lists in **Report Device Details** and in the reporting menus (held settings, copy settings from another device) no longer show a device that **Replace a Device** switched off and kept. It holds the same radio as the device that took over, so a reporting setting could be read from or sent to that radio by way of the old copy.
- A reporting action pointed at a switched-off copy is refused as it is for any device that is not a radio.

## 2.27.1 — 17 December 2026

A patch that stops the firmware check counting a replaced device twice.

- When **Replace a Device** gives a radio to another Indigo device, the old Indigo device is switched off and kept, and it still holds that radio's address. **Check for Firmware Updates** therefore asked the radio twice, and **Show Firmware Status** listed it twice. Both now leave the switched-off copy out, as they already leave out a split-out device.
- The **Update Device Firmware** list also leaves the copy out, so it can no longer be picked to start an update on a radio that the kept device holds.
- Nothing else changes. A device that has not been replaced is checked and listed as before.

## 2.27.0 — 16 December 2026

A feature release with four parts. None of the hardware is in this house, so each is built from zigbee2mqtt's documents and not yet proven, and a report of how it behaves is welcome.

- Soil moisture sensors, such as the HOBEIAN ZG-303Z and the Third Reality 3RSM0347Z, now come in as a **Z2M Soil Moisture Sensor**, which shows the soil moisture as a percentage, with its temperature, humidity and battery as readings beside it. The first time one is made, the Event Log says the support is not yet proven and asks for a report. A sensor made by an earlier version keeps its kind, and **Change Device Type...** can move it across.
- A Shelly BLU H&T Display ZB shows how light the room is (dark, twilight or bright) as **lightLevel**. zigbee2mqtt also sends that reading on its own to a topic ending in `/level`. The plugin lets that one go without a word, and a device whose own name ends in `/level` still works.
- A white temperature set from Indigo now reads back as the Kelvin you set. zigbee2mqtt works in whole mireds, so 2050 K came back as 2049 K, and 81 of the 91 settings from 2000 K to 6500 K in steps of 50 came back 1 to 3 K out. A change made in the bulb's own app or a scene still shows the bulb's own figure.
- A dial or rotary remote's turns now have names of their own in **Last Action**, such as **Rotate Left**, **Rotate Right** and **Colour Temp Step Up**, where they used to read **Other**. How far it was turned (its step size, rate and transition time) is now written before **Last Action**, so a trigger on the press, and the **Zigbee Button Pressed** trigger, read the step of that turn and not the one before. An existing button is given the new names when the plugin starts.
- No existing device changes its kind.

## 2.26.0 — 10 December 2026

A feature release that brings in multi-gang dimmers. It is built from zigbee2mqtt's documents and not yet proven on a real dimmer, so a report of how it behaves is welcome.

- A dimmer with two or more channels, such as a two-gang Tuya wall dimmer, reports and takes each channel under its own name (`state_l1`, `brightness_l1`, `state_l2` and so on). Its device used to read and send the plain names, which such a dimmer never reports, so it showed nothing and its commands went to whichever channel zigbee2mqtt chose. Its device now follows and dims its first channel, as a two-gang switch has done since 2.12.0.
- Each further channel can have a dimmer of its own. Double-click the dimmer, tick **Channel L2** (or the next one) under **Separate Devices** and click **Save**, and the plugin makes a **Z2M Dimmer Channel** device, such as **Hall Dimmer [Channel L2]**, which turns on and off and dims with Indigo's usual controls and follows that channel alone. The first time one is made, the Event Log says the support is not yet proven and asks for a report.
- Fade Light, Set Brightness and Set Color Temperature go to the first channel too.
- A dimmer channel has no colour of its own, so a colour command sent to one is refused with a warning.
- Replace a Device names a dimmer channel that the new device does not have, as it does a switch channel.
- An ordinary bulb is not affected, and no existing device changes its kind or its states.

## 2.25.2 — 9 December 2026

A patch that keeps each device's make and model right.

- The make and model the plugin keeps for each device now follow what zigbee2mqtt reports for it. They used to be written only when the device was made, so a device given a new Zigbee radio by name, the old one removed in zigbee2mqtt and the new one given its name, went on naming the old radio for good, and a device made by hand had none at all. Each one is put right the next time the plugin receives the list of devices, with one line in the Event Log saying what it now is.
- A device's kind, what it can do and its readings are still never changed by this. **Refresh Device Capabilities** is still the way to pick up a new or lost feature.
- A device whose interview in zigbee2mqtt has not finished is left alone, and the power source the plugin keeps is still only filled in where it is missing.

## 2.25.1 — 9 December 2026

A patch that makes a rename in zigbee2mqtt stick.

- A device renamed in zigbee2mqtt now always takes its new name in Indigo. The plugin used to save the device's new settings first and its name second, and a device restarts when its settings change. The plugin could then save the device again as it started, and that put the old name back a moment after the log said the rename had happened. The name now goes first.
- If a device happens to start at the very moment it is renamed and puts the old name back, the plugin notices straight after and renames it again.
- The same applies to a zigbee2mqtt group's Indigo device.
- When the plugin sets a device's kind (door or window sensor, motion sensor, outlet and so on) as the device starts, it now saves from a fresh copy of the device, so that save can never carry an old name or other old details back.

## 2.25.0 — 8 December 2026

A feature release with the last four parts of the comparison with other zigbee2mqtt integrations. Each is built from zigbee2mqtt's documents and not yet proven on real hardware, so a report of how it behaves is welcome.

- More than two zigbee2mqtt networks. More Topic Prefixes in Configure takes a third and beyond, up to eight in all, and each network can have a name that menus and log lines show in place of its topic. A save that only changes a name keeps MQTT connected, and the two existing prefix fields work exactly as before.
- Replace a Device..., in the plugin's menu and as an action. When a Zigbee device fails and a new one is paired in its place, the old Indigo device is kept, with its id, name, triggers and settings, and pointed at the new one. The Indigo device made for the newcomer, if there is one, is switched off and renamed "(replaced, safe to delete)", never deleted, and the move itself sends nothing to zigbee2mqtt.
- zigbee2mqtt Device Options..., in the plugin's menu, and the Set zigbee2mqtt Device Option action. They change one of the settings zigbee2mqtt keeps about a device, such as a temperature offset or how long occupancy is held, from a list that shows each one's present value, and the log says what zigbee2mqtt changed and whether it needs a restart.
- Thermostats that can cool, have a fan or have presets now get Indigo's Cool mode, cool setpoint and fan modes, and a Set Thermostat Preset action, each only where zigbee2mqtt lists it. Radiator valves that only heat are unchanged. Two new states, Preset and Device Fan Mode, show the device's own words. A thermostat that already had a Fan Mode state made from its reports now updates Device Fan Mode instead, so a trigger on the old one wants moving across.
- A device's native battery or energy reading is written only when the device has that state, so a server that never gives a device one no longer logs an error for every report.
- A feature named preset is no longer marked as one that may restart or reset the device.

## 2.24.1 — 8 December 2026

A patch with fixes from the audit of 2.24.0, all in the two new features.

- With Put Held Reporting Back by Itself on, the plugin now waits until a device's entry in zigbee2mqtt's list has stood still for a minute before sending the held figures, so zigbee2mqtt's own set-up after pairing no longer undoes them.
- When zigbee2mqtt does not answer a reporting request the plugin sent by itself, the Event Log says so once, and later ones go to the plugin's own log.
- After Change Device Type, the device shows the newest report it has sent, never an older one.
- A device whose set-up fails after its type has changed is still marked as a type you chose.
- A feature that zigbee2mqtt describes in an odd shape no longer stops the Change Device Type window opening.

## 2.24.0 — 8 December 2026

A feature release: change a device's kind in place, and hold its reporting settings. Also fixes from the audit of 2.23.0. Both new features are built from the documents and are not yet proven, so back up first.

- Change Device Type... gives a device that came in as the wrong kind another kind in place, keeping its id, name and settings. It first lists the triggers that would stop working, and it runs only when you choose it.
- The plugin can hold a device's reporting figures, say when zigbee2mqtt's differ, and put them back when you ask, or by itself if you turn on the new setting. One window can set the same figures on every device of the same model. The menu items are Hold Reporting Settings..., Check Reporting and Re-apply Reporting....
- Refresh Device State opens a window with a note, like the Stop actions.
- A device that failed while offline now warns at its first failure after it comes back. A very long zigbee2mqtt log line is no longer searched, and an oddly described feature is left out of Set Device Feature.
- A second log level change sent while the first is still unanswered is refused with a warning, so an action group with two changes needs a short delay between them.
- A command stops counting as unanswered once the device reports the change.
- The limit for failures that arrive together counts devices, not lines, so one device that fails three times is not a burst.

## 2.23.0 — 8 December 2026

A feature release: the plugin now says when a device did not take a command, and you can set any feature a device offers. Also fixes from the audits of 2.21.0 and 2.22.0.

- When zigbee2mqtt says a device did not take a command the plugin sent, the device's Last Command Problem now says what was sent and why, and a new trigger, Zigbee Command Not Answered, runs once. A new setting, off to start with, also puts one warning in the Event Log, with several devices failing together as a single line.
- A new Set Device Feature action sets anything zigbee2mqtt says a device can be told. You choose it from a list, the value is checked before it is saved, and a feature the plugin's own Device Settings would put back is marked.
- A new setting, off to start with, copies zigbee2mqtt's other warnings and errors to the plugin's own log.
- Debug Devices stops on time and costs nothing for devices you did not choose. Report Device Details hides more kinds of code and password, and its lines are plain text. A Never Create pattern can no longer hold the plugin up.
- A number field given "inf" is refused cleanly. A second timed log level that zigbee2mqtt refuses no longer loses the first one's put-back. The Stop actions now open a window, which real Indigo may need before it accepts them in an action group (not yet seen in the Indigo client).
- The help now says which messages are built from zigbee2mqtt's documents and not yet seen on real hardware.

## 2.22.0 — 8 December 2026

A feature release: commands you choose, for pairing, identifying, dimming and troubleshooting. Each runs only when you pick it, and none repeats by itself.

- Interview a Device Again... asks zigbee2mqtt to interview a device whose first interview failed or never finished. The plugin then creates it as it does any new device.
- Enable Pairing... now opens one zigbee2mqtt or all of them, for the time you choose, and through a router near the new device if you want. New actions, Enable Zigbee Pairing and Disable Zigbee Pairing, do the same from a schedule or a control page.
- Identify, from the menu or an action, makes a device blink or beep so you can tell which one it is. Start Light Effect starts one of a light's own effects, such as candle or breathe.
- Set zigbee2mqtt Log Level... turns zigbee2mqtt's log up or down and puts it back by itself after 15 minutes or an hour, even across a restart, unless someone has changed it in the meantime.
- Start and Stop Brightening or Dimming, and Start and Stop Warmer or Cooler, let a held button dim a light or change its shade of white, with a stop of their own in case the release is lost.
- Set Cover Tilt sets the tilt of a blind's slats, on blinds that zigbee2mqtt says can tilt.
- Every trigger about a device can now watch one zigbee2mqtt and one device, and every trigger about zigbee2mqtt can watch one of them. Triggers saved before keep running for everything.

## 2.21.0 — 8 December 2026

A feature release: reports and settings for finding out what zigbee2mqtt knows, plus a fix from the review.

- A new menu item, Report Device Details..., writes everything zigbee2mqtt and Indigo know about one device to the Event Log, so you can read it before posting it when asking for help.
- A new menu item, Debug Devices..., logs every message to and from the devices you choose, for 15 minutes up to a day, in the plugin's own log.
- Test MQTT Connection now checks the zigbee2mqtt settings the plugin relies on, and Show Plugin Info lists each zigbee2mqtt's versions.
- The coordinator device shows its firmware, how many devices have a low battery and which ones. A new trigger, Low Battery Count Changed, runs when that number goes up or down.
- The plugin's own log notes when zigbee2mqtt starts describing a device differently, and Refresh Device Capabilities picks up the change.
- New settings let you stop the plugin creating new devices by itself, name the folder new devices go in, and list devices it should never create.
- The second prefix setting is now called Second Topic Prefix, for any second zigbee2mqtt network. Your saved value is kept.
- A device that keeps losing a setting gets one warning a day, not one for every message queued while the broker was down.

## 2.20.13 — 7 December 2026

The seventh and last batch of fixes from the full review, about the tests, the help pages and follow-ups from the sixth batch.

- A Save that changes the broker host, username or password only by a space now reconnects.
- A Save that changes only logging keeps the MQTT connection, even when some settings had never been saved.
- A battery device that will not keep a setting gets one send and one warning a day, naming every setting it refuses.
- A daily resend the broker refused is tried again at the device's next report.
- An IndigoSecrets.py that fails to load is reported as a fault in that file, with the line number for a syntax error.
- A bad MQTT_PORT in IndigoSecrets.py is no longer printed in the log.
- The coordinator keeps an error state through its routine updates.
- The help on the MQTT silence limit, Refresh Device Capabilities and refused subscriptions is corrected.
- The tests can no longer reach the network or read the real IndigoSecrets.py, GitHub now runs the tests that need the real MQTT library, and the test copy of Indigo's dictionary behaves as Indigo's own.

## 2.20.12 — 7 December 2026

The sixth batch of fixes from the full review, about the MQTT connection, the bridge tools, the Configure settings and logging.

- A refused broker login is reported once, not at every retry.
- A lost broker connection is reported once, however often the plugin starts it again, and once more when messages arrive again, with how long they were gone.
- A subscription the broker refuses is reported as an error naming the prefix and the broker's access list.
- A mistake in IndigoSecrets.py no longer stops the plugin loading. It uses the Configure settings and names the file and line once.
- Refresh Device List no longer gives a false "no device list" warning, and a firmware or bridge reply that comes back at once is no longer dropped.
- Report Network Map no longer calls a router that answered its neighbour table one that did not answer, shows an unknown link strength as unknown rather than 0, and claims in its all-clear only what it checked.
- Enable and Disable Pairing report what zigbee2mqtt answered, or that it did not answer.
- Report Orphaned Devices skips the devices on a zigbee2mqtt whose device list has not arrived yet, and says how many.
- Backups are named in UTC and pruned by when they were made, so the night the clocks go back cannot delete the backup just saved. A half-written backup is removed after an hour, and a Backup Folder that is not a full path, or is under Web Assets, falls back to the default folder with a warning.
- Check for Missing Routers and Report Network Map say so when their bridge is no longer set in Configure.
- A Save that changes only the logging boxes keeps MQTT connected. With both logging boxes ticked, each routine line appears once.
- Warnings and errors also go to the plugin's own log file, and Toggle Timestamps covers every line and is saved at once.
- Last Message and the connection test count only messages received.
- A coordinator's MQTT Prefix must be one set in Configure, and "All bridges" is offered with one bridge too.
- A device setting that will not stick is tried once a day after three tries, the count starts again only after half an hour of agreement, and a stored value the device cannot take is named once.
- A firmware request refused because zigbee2mqtt is busy is not a failure, and no longer holds the device for ten minutes.

## 2.20.11 — 7 December 2026

The fifth batch of fixes from the full review, about groups, scenes, firmware updates and managed device settings.

- A group device shows on when any of its members that are answering is on, and follows zigbee2mqtt's own group state once zigbee2mqtt publishes it. With no member answering, it keeps the state it had.
- A group that zigbee2mqtt no longer lists shows "not in zigbee2mqtt", sends nothing and warns once. It works again if the group comes back, and it never blocks a device rename.
- A group with the same name as a device can no longer be given that device's radio address.
- A new scene waits for zigbee2mqtt's scene list, never reuses a number it has just stored, and replaces a scene with the same name.
- Device Settings sends a setting that has drifted at most once every half hour, and ignores reports replayed by the broker. It gives up after three tries with one warning, except on a device that reports less often than every half hour, which kept being counted afresh until 2.20.12.
- Device Settings refuses nan, inf and numbers that are not on the device's step, and no longer offers a device's own controls, such as on/off, brightness or a blind's position, as settings.
- A pin from before 2.11.0, or a pin on a control, is named once in the log and removed when the device dialog is saved. Clearing a setting in the dialog now clears it.
- Update Device Firmware has moved out of Indigo's Device Actions and sits under the plugin's own name. It now installs at once on a mains device and the next time a battery device asks, unless you choose otherwise, and saved actions keep the choice they were saved with.
- Update Device Firmware refuses a device with no firmware version and a second request within ten minutes, treats "already in progress" as no failure, and matches zigbee2mqtt's reply to a device only by its address or name.
- Set Up Again now says that any reporting set by hand is back to the default.
- Lights, switches and blinds are asked for their state at start again, whatever zigbee2mqtt says powers them. 2.20.10 had stopped asking those not on mains power.
- A mains sensor whose state can be read is asked for it at start.
- The device dialog checks a Friendly Name only against the device's own bridge.
- A reading the device has sent since the plugin started is never labelled "Not reported yet" when the device restarts.

## 2.20.10 — 7 December 2026

The fourth batch of fixes from the full review, about new devices, what a device shows before it has reported, and what the plugin asks at start.

- A reading a device has not sent yet now shows "Not reported yet" rather than a real-looking 0, and the energy meter backfill and Energy Reset no longer take such a 0 as a reading.
- At start the plugin no longer asks battery sensors and buttons for their state, and never asks a switch, blind or lock for a state zigbee2mqtt cannot read. A two-gang switch is asked for its own channel. It also stopped asking lights, switches and blinds that zigbee2mqtt does not list as mains-powered, which 2.20.11 puts back.
- A new device is no longer created when an Indigo device for the same radio already exists, disabled ones included, and a new device whose name is taken gets its bridge in brackets.
- New devices still go to the Zigbee2MQTT folder after it has been renamed.
- The device dialog refuses a Friendly Name that no bridge knows.
- A device disabled in zigbee2mqtt is listed as disabled, not as missing or orphaned.
- A remote whose brightness can only be read is created as a button, not a light, and a smoke alarm that also reads temperature is shown as a smoke sensor. Devices that already exist keep their type.
- Refresh Device Capabilities leaves a device alone while zigbee2mqtt is still interviewing it.
- A device that announces itself several times within a minute keeps what was known before the first announcement.

## 2.20.9 — 7 December 2026

The third batch of fixes from the full review, about sensors, buttons and how each message reaches Indigo.

- A button press now counts only when it arrives live. A press the broker replays when the plugin connects no longer moves Press Count, Last Action or Last Button, and runs no trigger.
- A button's on/off state is no longer set by a press. One left showing on goes off at its next live press.
- Gas and carbon monoxide alarms now turn a Z2M Sensor's on/off state on ("Gas!", "CO!"), and one alarm clearing no longer hides another that is still going. New gas and carbon monoxide devices are created as Z2M Sensor.
- A device is turned into a button only on complete evidence from its own zigbee2mqtt (a live message, a finished interview and an action in its description), and never if it reports presence, contact or an alarm.
- A Zigbee device listed by both bridges stays with the bridge its Indigo device is set up on, and the plugin says so once. Stopping one Indigo device no longer cuts off another set up for the same Zigbee device, and two Indigo devices set up for one Zigbee device get one warning.
- A split-out device is fed only by the device it was split from, so a copy of a device no longer writes into another's split-out devices. The illuminance device now reads illuminance_lux when the sensor sends it.
- A new number field is created as a decimal number. Indigo cannot change a state's type once it exists, so a fraction sent to a whole-number state is rounded, and a word sent to an on/off state is skipped, each with one warning, rather than written wrongly.
- Each message is now written to Indigo in one go, so a trigger never sees half a message, and SQL Logger records one row per message rather than one for each state.
- A motion source stops counting only when the device no longer lists it. An occupancy sensor that sends pir now shows it as a state.
- Settings the plugin writes to a device are read fresh first, so two writes at once no longer undo each other.
- A device that announces itself twice within a minute keeps what was known before the first announcement, for scripts that read Recent Announcements.
- The typed actions accept a whole number written as 50.0.

## 2.20.8 — 7 December 2026

The second batch of fixes from the full review, about commands and what a device shows.

- Zigbee locks now show as locks, and Indigo's Lock and Unlock work on them, sending the lock's own words from zigbee2mqtt. A lock made before this version picks this up when the plugin starts.
- Set Colour Temperature, Set Brightness / Position and Set Cover Position now say so when a command did not go, like every other command, and their windows check the numbers when you save.
- A command to a device that zigbee2mqtt reports offline, or through a zigbee2mqtt that is not answering, is still sent, and the Event Log now says once per outage that it may not arrive.
- A command caught by the broker link dropping now says it may still go, rather than FAILED.
- Send Status Request and Refresh Device State only ever read, and only what the device can be read for, so a sensor or repeater is no longer asked for a state it does not have. They now work on switch channels too.
- Raising or lowering a valve's setpoint before the valve has reported one is refused with a warning, rather than worked out from zero. Valves now drive Indigo's heating indicator from their running state.
- A light at its lowest level now shows on at 1%, not off.
- An unknown or nonsense reading (an unknown on/off, a brightness with no on/off, a colour of xy 0,0, a colour temperature of 0) no longer changes what a device shows, and white-only bulbs no longer get red, green and blue levels.
- The coordinator has three new states: Last Announced Device, Last Announcement Time and Recent Announcements. They change only when a device announces itself, so a trigger on Zigbee Device Announced Itself can read which device it was even if another event follows at once. Each recent entry says whether the device was on before it announced.
- After a broker restart, a zigbee2mqtt is asked twice before it is called not answering.
- No more "0 device(s) marked" warning at start for a topic prefix that has no devices.

Toggle and Brighten/Dim By still work from the state Indigo holds: zigbee2mqtt's own toggle and step commands fail on some devices, and a device's description cannot tell which.

## 2.20.7 — 7 December 2026

The first batch of fixes from a full review of the plugin. They are all about knowing when a zigbee2mqtt bridge can really be heard.

- After the MQTT broker restarts, **bridge down** now stays on each device until its zigbee2mqtt is heard from again, which usually takes seconds. Before, the broker's stored "online" messages lifted it at once, even for a bridge that had not come back. One line per bridge now says how many devices it really lifted.
- A zigbee2mqtt that has stopped while the broker still holds its "online" message is now caught. The plugin asks it for a health check, and if no answer comes within 30 seconds its coordinator shows **not answering** and the Zigbee2MQTT Bridge Went Offline trigger fires. After 3 minutes its devices show **bridge down**.
- An empty availability message no longer turns a device red or fires the device offline triggers.
- Devices split out from another device now show **offline** and **bridge down** along with the device they come from.
- Devices on a topic prefix that has been taken out of the settings show **bridge down** after 3 minutes.
- When one zigbee2mqtt comes back, the plugin asks its mains devices for their current state.
- The bridge's health report no longer keeps a dead device's last-heard time fresh, and one bad entry in it no longer stops the rest. Its figures are written only when they change, and healthLastUpdate moves only with the memory figure.
- Zigbee2MQTT Bridge Needs a Restart no longer fires every time the plugin starts.
- A connection that goes silent now marks devices **bridge down** after 3 minutes, and waking the Mac from sleep no longer logs a false outage.
- Test MQTT Connection now names a bridge that does not answer, or that has not been heard from since connecting.

If a trigger or script of yours reads the coordinator's status, it can now read **not answering** as well as online and offline.

## 2.20.6 — 3 December 2026

Two fixes to the firmware update menu. With nothing waiting, the device list used a blank entry, which Indigo refuses: it logged "UI dynamic list function returned illegal ID string". And a device that reports no firmware version at all, which cannot take an update, is no longer offered in that list or announced in the Event Log as having an update available.

## 2.20.5 — 30 November 2026

Housekeeping only: nothing changes in how the plugin works. The long version history at the top of plugin.py now lives only in the changelog.

## 2.20.4 — 25 November 2026

A battery sensor that tells zigbee2mqtt it runs on mains no longer has its battery reading labelled "Mains". The Third Reality temperature and humidity sensor (3RTHS24BZ) does this, although it runs on two AAA cells. If zigbee2mqtt lists a battery reading for a device, the plugin now treats it as battery powered. Its reading says "Not reported yet" until the sensor sends its first figure, which can take some hours.

## 2.20.3 — 19 November 2026

**Fix: a newly paired device could be created as a repeater.** When zigbee2mqtt's first attempt to set a new device up failed, it still listed the device, with nothing known about it but its link quality. The plugin created the Indigo device from that straight away, as a repeater, and a device's type cannot be changed afterwards, so a smart plug could not be switched from Indigo. The plugin now waits until zigbee2mqtt has finished setting the device up. If you have a device this happened to, delete it in Indigo and run **Discover & Create Devices**.

## 2.20.2 — 1 November 2026

**Fix: a "bridge down" error could stay on a device for good.** If the plugin or Indigo restarted while devices showed **bridge down**, the error could stay after the bridge was back, because the plugin only remembered which devices it had marked while it was running. With availability turned off in zigbee2mqtt, nothing else cleared it — and a leak monitor that ignores sensors in error would stop watching. Each device now loses a leftover **bridge down** when it starts. If the bridge really is still down, it shows **bridge down** again after 3 minutes.

## 2.20.1 — 1 November 2026

**Fix: a device that was already offline could stay green after a restart.** When the plugin starts, the broker sends zigbee2mqtt's last word on every device straight away, and it could arrive before Indigo had started that device. The plugin then ignored it, so a sensor that had died — a leak sensor with a flat battery, say — stayed green, because zigbee2mqtt does not say it again until something changes. The plugin now remembers what it heard and applies it as each device starts. A new device made with **Discover & Create Devices** also shows whether it is online straight away.

## 2.20.0 — 1 November 2026

- **Battery readings with a decimal point are no longer lost.** A device that sent its battery as text such as "87.5" had the reading skipped. Every device now reads battery the same way: rounded to a whole percentage and kept between 0 and 100. The **Battery** state and Indigo's own battery level now always match.
- **An empty leak or smoke report no longer cancels an alarm.** If a leak sensor or smoke alarm ever sent an empty value, the plugin read it as "all clear". It now ignores it and keeps the last real reading.

## 2.19.0 — 1 November 2026

- **A warning when zigbee2mqtt is not tracking availability.** The plugin only knows a device has died — a leak sensor with a flat battery, say — because zigbee2mqtt reports it offline, and zigbee2mqtt only does that when its **Availability** setting is on. The plugin now reads that setting and warns in the Event Log if it is off. If zigbee2mqtt does not say, and no availability reports have arrived 10 minutes after connecting, it warns that availability is probably off. **Test MQTT Connection** lists it as a problem too.
- **Availability Tracking** and **Battery Device Offline After** — two new states on the coordinator device. The second is how long zigbee2mqtt lets a battery device stay silent before calling it offline, for example **25 h**.

## 2.18.0 — 1 November 2026

- **Devices say when the bridge is down.** If the plugin loses its connection to the MQTT broker, or zigbee2mqtt reports itself offline, for more than 3 minutes, every device on that bridge shows the error **bridge down**, because its states are only the last ones heard. Other plugins that watch for devices in error (such as a leak or device-health monitor) now see it. When the bridge returns the error goes; a device zigbee2mqtt had already reported offline stays **offline**. A short blip, or zigbee2mqtt restarting, does not set it off. Untick **Mark Devices When the Bridge Is Down** in Configure to turn this off.
- **States refreshed after a reconnect.** zigbee2mqtt does not keep device states on the broker unless told to, so a light switched while the connection was down used to show its old state until it next reported. Mains-powered devices are now asked for their state each time the plugin connects. Battery devices are asleep and are left alone.
- **MQTT Connected** — a new state on the coordinator device, true while the plugin is connected to the broker.

## 2.17.1 — 5 October 2026

**Fix: group lights could not be switched from Indigo.** Turning a group light on or off, toggling it or setting its brightness failed with an error every time, because the plugin checked the action against a name Indigo does not have. It checks the right one now. **Send Status Request** on a group, from either route, works the group's state out from its members rather than asking zigbee2mqtt for a state a group does not have.

## 2.17.0 — 2 October 2026

**Report Network Map.** A new menu item and action that have zigbee2mqtt ask every router which devices it can hear, then write a plain report to the log. It starts with what needs attention — a device with no route, a device on a weak link and the router it uses, a router that did not answer — then lists each router with how many devices rely on it, and every device with the router it talks through, weakest first. A light that devices rely on is pointed out, because switching it off at the wall cuts them off. On my house network it took just over two minutes and found a motion sensor hanging on to a light in the garage by a thread.

## 2.16.0 — 2 October 2026

- **Firmware updates for battery devices.** **Update Device Firmware** now asks when to install: **Now**, or **The next time the device asks**. The second waits until the device wakes and asks for new firmware by itself, so a sleeping sensor no longer misses the update. If an attempt fails, zigbee2mqtt tries again next time, and the Failed trigger waits until the update is really over.
- **Cancel Firmware Update** — a menu item and an action that cancel a scheduled update or stop one that is installing. Stopping one you asked to stop is not counted as a failure.
- **Release notes.** Where the maker publishes notes on what an update changes, the start of them appears in the log when the update becomes available, and in **Report Firmware Status**.
- A device whose update failed or was stopped no longer runs the **Firmware Update Available** trigger again for the same update.

## 2.15.0 — 2 October 2026

**Zigbee scenes.** Three new actions for a group or a light: **Store Zigbee Scene** saves what the lights are doing now — on or off, brightness and colour — in each light's own memory, **Recall Zigbee Scene** puts every light back that way at the same moment, and **Remove Zigbee Scene** deletes one. The scenes are picked from a list of the ones stored, and a group device shows them in a new **Scenes** state.

## 2.14.0 — 2 October 2026

**zigbee2mqtt groups are now Indigo devices.** Make a group in zigbee2mqtt's web page, add your lights or plugs to it, and the plugin makes a **Z2M Group Light** or **Z2M Group Switch** for it. Switching the group sends one message to every member at once, so the lights change together instead of one after another, and the group works anywhere a light or switch does — control pages, schedules, triggers and HomeKit. **Discover & Create Devices** makes them too. A group follows a rename in zigbee2mqtt, shows its members, and gains colour controls when a member that has colour joins.

## 2.13.0 — 2 October 2026

Five things other home automation systems do with zigbee2mqtt that this plugin did not.

- **A Zigbee Button Pressed trigger.** Choose the device and the press, or any press, and it runs on every press, the same press twice in a row included. Before, a trigger on the button's state ran only when the kind of press changed.
- **The whole network at a glance.** Each coordinator device now shows how many devices are offline and which, and a **Number of Offline Zigbee Devices Changed** trigger runs when that changes.
- **Back Up zigbee2mqtt.** A menu item and an action save zigbee2mqtt's settings and device list to a folder on the Mac, keeping the newest ten. It is everything you need to set zigbee2mqtt up again on new hardware. The file holds your Zigbee network's key, so it is saved where only your Mac account can read it.
- **Looking after zigbee2mqtt from Indigo.** **Restart zigbee2mqtt**, **Check for Missing Routers** (a mains-powered device that has stopped answering) and **Set Up a Device Again** (the usual cure for a device that has stopped reporting), each as a menu item and an action.
- **Stop Blind** and **Fade Light to Brightness** actions. The fade is done by the bulb itself, over the seconds you choose.

## 2.12.0 — 2 October 2026

- **Switches with more than one channel now work.** A two-gang wall switch, such as a Tuya TS0002, used to come in as one device that never showed on or off, and whose On and Off went to whichever channel zigbee2mqtt chose. The device now follows and switches its first channel, and each other channel can have a device of its own from the **Separate Devices** section of its settings window.
- **Device Settings take a device's named choices.** Where a device lists named values for a number, such as a Hue bulb's **previous** for the colour it comes back at after a power cut, you can type the name, and a value outside the ordinary range is accepted when it is one of those choices. The window lists them, and shows the name beside what the device reports.

## 2.11.0 — 2 October 2026

Nine faults found by a second, independent review, all fixed. None of them was causing trouble in my house, but each would have caught somebody out.

- **Separate devices now work.** Splitting a reading out into a device of its own stopped the original device updating, because the new device took over the messages meant for the original. The original now keeps them and passes the reading on, as it was always meant to, and switching the new device off or deleting it no longer cuts the original off.
- **A smoke alarm that also measures temperature is now made as an alarm.** It used to come in as a temperature sensor, whose on and off never moved, so a trigger watching for it to turn on would never fire. One already made that way by an older version writes an error to the log every time it reports smoke, telling you how to make it again as an alarm.
- **Refresh Device List from MQTT now works.** It used to ask zigbee2mqtt for something zigbee2mqtt does not offer, so nothing came back. It now asks the MQTT broker to send the list zigbee2mqtt left there, and says so in the log if none arrives.
- **Device Settings that belong to a group are sent the way the device expects.** A bulb's colour options, for example, live inside a group, and the plugin was sending them on their own, which the device ignores. They now show the group's name in front and go to the device inside their group.
- **A failed firmware update fires the Firmware Update Failed trigger once,** not twice with the second naming a device called "unknown".
- **A firmware check now says whether an update is waiting,** not just that it finished.
- **A device renamed in zigbee2mqtt can no longer undo Refresh Device Capabilities** if the two happen at the same moment.
- **Motion cannot clear by mistake after a restart.** A sensor with both a motion detector and a presence radar could show the room empty when one of them reported on its own, while the other still saw someone there.
- **Topic Prefix can now have several levels,** such as `house/zigbee2mqtt`, which zigbee2mqtt allows. The plugin used to accept one and then ignore every message under it. It now refuses a prefix with `+` or `#` in it, and two prefixes where one sits inside the other.
- **The first device on a brand new Zigbee network is made by itself,** even when it joined while the plugin was not connected.

## 2.10.0 — 27 September 2026

When zigbee2mqtt reports a device offline, the plugin turns it red in Indigo so you and any plugin watching for failed devices can see it. That red could vanish within ten minutes while the device was still dead, because other updates the plugin writes to the device, such as its network counters, were clearing it. The red now stays until zigbee2mqtt hears from the device again, and nothing else about what the plugin shows has changed.

## 2.9.0 — 27 September 2026

The **Update Device Firmware** action never asked which device to update, so it could never do anything. It now shows a list of your Zigbee devices when you add it to a schedule or an action group, and it still refuses any device with no update waiting.

The **Broker Port** in the plugin's settings was ignored unless the shared settings file existed with a blank port line, so a broker on any port other than 1883 could only be set in that file. The number you type into **Broker Port** is now used whenever the shared file does not give a port of its own, and 1883 only when neither does.

The example shared settings file inside the plugin now holds just the four broker lines this plugin reads, rather than every setting for every one of my plugins.

## 2.8.3 — 23 September 2026

Zigbee devices no longer fill SQL Logger's history with radio housekeeping. Every message a device sends updates when it was last heard, its link quality and its message rate, and SQL Logger was saving a history row for those alone — about 29,000 rows a day in my house. The plugin now tells SQL Logger to skip those three. Every other reading is kept as before, anything you had already told SQL Logger to skip is kept, and existing history is untouched.

## 2.8.2 — 11 September 2026

The plugin carries a note of where its code lives on GitHub, and it now spells that note the same way other Indigo plugins do. Nothing else changed.

## 2.8.1 — 7 September 2026

The plugin's settings window was stretched far wider than its own window could show, so the help beside each setting was cut off. The longest help texts now sit in paragraphs that wrap. No setting changed.

## 2.8.0 — 6 September 2026

Each command the plugin sends, such as switching a lamp to 40%, is written to the plugin's own log file rather than the Indigo Event Log, where they added about 80 lines a day. A new **Log Routine Activity to the Event Log** setting puts them back. Failures, devices joining or leaving, and zigbee2mqtt going offline still appear in the Event Log.

## 2.7.3 — 2 September 2026

A new model of SMLIGHT coordinator box, the SLZB-06P10, was made a relay instead of a repeater. Every SLZB-06 and SLZB-07 model is now recognised as a repeater, including ones not yet made.

## 2.7.2 — 2 September 2026

- A device made by duplicating another in Indigo kept the original's identity number, which could have led the plugin to rename the copy after the original. The plugin now corrects the number from zigbee2mqtt.
- The plugin will not rename a device to a name another of your devices already has, and says so once in the log.
- A device first seen before zigbee2mqtt had finished setting it up is now created as soon as it has, rather than never.

## 2.7.1 — 15 August 2026

When a firmware update finishes, the log gives the new version in readable form, such as **now running 1.163.1 (build 16788992, 14 May 2026)**, and says so once rather than twice.

## 2.7.0 — 15 August 2026

New **Zigbee Device Firmware Update Finished** and **Zigbee Device Firmware Update Failed** triggers. An update counts as finished only once the device has restarted on the new version, not when the file has finished copying.

## 2.6.0 — 15 August 2026

New **Plugins → Zigbee2MQTT Bridge → Update Device Firmware...** menu item, which lists only the devices with an update waiting, with the version each is on and the version it would move to. Pick one and it starts.

## 2.5.1 — 15 August 2026

When you check for firmware updates, a battery device that is asleep and does not answer is no longer reported as an error. A real failure still is.

## 2.5.0 — 15 August 2026

A sensor's extra readings can have devices of their own. A presence sensor that also measures temperature, humidity or light gains a **Separate Devices** section in its settings, and ticking a reading gives it its own Indigo sensor device, grouped with the original. The original device is left exactly as it was, and unticking the box never deletes anything.

## 2.4.2 — 15 August 2026

Device settings you leave blank are no longer stored. A startup message about two devices showing an older state in the device list is now an ordinary note rather than a warning, because the only cure is to delete and recreate them.

## 2.4.1 — 15 August 2026

Fixed a comparison that could make a device setting that was already right look wrong, so the plugin would have sent it again every time the device reported. A setting the plugin cannot compare with confidence is now left alone.

## 2.4.0 — 14 August 2026

Firmware updates. Each device shows whether an update is waiting, the version it is on and the newest version, with a trigger for when an update appears and menu items to check for updates and report what is waiting. Nothing updates unless you ask.

## 2.3.0 — 14 August 2026

Device settings that stay put. Each device's settings window has a **Device Settings** section for the settings it keeps in its own memory. Set a value there and the plugin notices when the device loses it — after a battery change, say — and puts it back.

## 2.2.0 — 14 August 2026

Devices on mains power no longer show a battery reading of 0%, which looked like a flat battery. The plugin's code was also reorganised into smaller parts, with no change in use.

## 2.1.1 — 14 August 2026

The plugin has an icon.

## 2.1.0 — 14 August 2026

- Battery devices fill in Indigo's own battery level, and plugs that measure power and energy report into Indigo's own energy readings, including resetting the energy total.
- A device zigbee2mqtt reports offline turns red in Indigo.
- zigbee2mqtt's health report comes in, with **Report Network Health** in the Plugins menu.
- The first triggers: devices joining, leaving, announcing themselves, being set up or failing to be, rejoining or changing network address, and zigbee2mqtt going offline, coming back or needing a restart.

## 2.0.3 — 8 August 2026

The **About** item in the Plugins menu opens this project's page. It went nowhere before.

## 2.0.2 — 21 July 2026

Log lines no longer come out with the time printed twice.

## 2.0.1 — 21 July 2026

Warnings and errors appear in the Event Log as warnings and errors. Before, they all appeared as ordinary lines.

## 2.0.0 — 16 July 2026

The plugin moved to the newer version of the MQTT library it uses. Nothing changed in use.

## 1.10.0 — 16 July 2026

- New **Z2M Lock** and **Z2M Thermostat / TRV** device kinds, so locks lock and unlock and radiator valves work as Indigo thermostats.
- New **Publish Custom Payload** action, for sending a device any setting zigbee2mqtt understands.
- New menu items to open and close pairing, test the connection, and list devices zigbee2mqtt no longer knows about.
- Each device shows when zigbee2mqtt last heard from it.
- A broker that cannot be reached, or turns away the password, is reported once rather than not at all or over and over.

## 1.9.21 to 1.9.23 — 16 July 2026

Fixes from a full review.

- A wall switch that also sends scene presses is made a relay, so its load can be switched from Indigo.
- Smoke alarms reach Indigo. Before, an alarm changed nothing.
- Readings on devices of another kind, such as a door sensor's temperature, are no longer lost.
- Radiator valves are no longer made as blinds, and two devices with the same name on two zigbee2mqtt set-ups are kept apart.
- Colour bulbs report full colour correctly, and a command that could not be sent says so.
- On a quiet network the plugin checks the connection before rebuilding it, and the time it waits is a setting.

## 1.9.20 — 27 June 2026

Fixes from a review, all behind the scenes. A bulb that reports zero brightness shows as off, and colour readings reach a full 100%.

## 1.9.18 and 1.9.19 — 26 June 2026

- A presence sensor that also reports events, such as the Aqara FP1, could be rebuilt as a button, which broke anything pointing at it. That can no longer happen.
- Remotes with many buttons have their presses named, and anything else shows as **Other**.
- Bulbs that change only their shade of white get that control as soon as they are created.
- **Refresh Device State** works on every kind of sensor.
- The plugin reconnects more smoothly after the Mac wakes.

## 1.9.17 — 13 June 2026

A device that reports both presence and button events, such as the Aqara FP1, is made a presence sensor rather than a button.

## 1.9.16 — 10 June 2026

The plugin installs faster and takes up less space, because it no longer needs a large colour library. Nothing changed in use.

## 1.9.15 — 6 June 2026

**Send Status Request** works everywhere, a dimmer or switch that also sends scene presses is no longer rebuilt as a button, and one bad reading no longer throws away the rest of a device's update.

## 1.9.14 — 29 May 2026

The plugin notices when its connection to the broker has stopped working without saying so, and makes a new one.

## 1.9.13 — 28 May 2026

The extra readings a device sends are kept as numbers, words or tick boxes to match, rather than all as words.

## 1.9.12 — 28 May 2026

A trigger can run on a particular kind of button press — single, double, hold and so on — straight from Indigo's trigger window.

## 1.9.11 — 27 May 2026

The plugin disconnects from the broker cleanly when the Mac sleeps, and reconnects when it wakes.

## 1.9.8 to 1.9.10 — 25 May 2026

**Send Status Request** works on sensors, and the plugin no longer restarts a device every time it stores something about it.

## 1.9.7 — 23 May 2026

Every log line starts with the time to the thousandth of a second, with a menu item to turn that off.

## 1.9.6 — 23 May 2026

The broker's address, port, username and password can be typed into the plugin's settings window, as well as kept in `IndigoSecrets.py`.

## 1.9.0 to 1.9.5 — 22 May 2026

- New **Z2M Coordinator** device, one for each zigbee2mqtt, with **Create Coordinator Devices** to make it.
- New **Refresh Device Capabilities** menu item.
- Older sensors are given the right Indigo type, so HomeKit plugins see them as the right kind of accessory.

## 1.8.0 — 22 May 2026

Every device is given the right Indigo type — dimmer, outlet, door and window sensor, motion sensor, temperature sensor or blind — so Indigo shows the right icon. Temperature sensors and buttons show their most useful reading in the device list.

## 1.7.2 — 13 May 2026

A missing entry in `IndigoSecrets.py` no longer blanks the other broker details.

## 1.7 and 1.7.1 — 10 May 2026

Every reading a device sends comes into Indigo, and a device only shows the readings it actually has.

## 1.6 — 29 April 2026

New **Z2M Button / Scene** device kind, with the last press, the button number and a count of presses.

## 1.5 — 13 April 2026

SMLIGHT SLZB coordinator boxes are recognised as repeaters.

## 1.4 — 13 April 2026

New **Z2M Repeater** device kind, which shows online or offline.

## 1.3 — 11 April 2026

- New devices paired in zigbee2mqtt are created in Indigo by themselves, and renaming a device in zigbee2mqtt renames it in Indigo.
- A second zigbee2mqtt, such as one in a garage, can feed the same plugin.
- New contact, occupancy, water leak and temperature sensor kinds.

## 1.0 — 6 April 2026

The first release, with lights, relays, sensors and blinds.

Versions not listed here were not recorded.
