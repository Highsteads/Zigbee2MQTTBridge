---
title: How it works
nav_order: 4
---

# How it works

You do not need to know any of this to use the plugin. It is here for anyone who likes to know what is going on.

## Listening to the broker

When the plugin starts, it connects to your MQTT broker and asks to hear every message zigbee2mqtt sends under its base topic — `zigbee2mqtt` unless you changed it. zigbee2mqtt sends a message each time a device changes or reports a reading, so the plugin hears about a door opening or a light switching at the same moment zigbee2mqtt does, and updates the Indigo device straight away. There is no polling and no delay built in.

To switch something, the plugin sends zigbee2mqtt a message asking it to, and zigbee2mqtt passes it over the Zigbee radio. When the device confirms the change, zigbee2mqtt reports it back and Indigo shows it.

If a message cannot be sent — because the broker has gone, say — the Event Log says the command was not delivered, naming the device.

## Knowing which device is which

zigbee2mqtt keeps a list of every device it has paired, with the name you gave it, the make and model, and a description of everything the device can do and report. The plugin fetches that list as soon as it connects, and zigbee2mqtt sends it again whenever it changes.

From that list the plugin works out what kind of Indigo device each Zigbee device should be:

- a device that describes itself as a light, or has a brightness level, becomes a **Z2M Light**
- a heating control becomes a **Z2M Thermostat / TRV**, and a lock a **Z2M Lock**
- a blind, or anything with a position you can set, becomes a **Z2M Cover**
- a device that only sends presses, with nothing to switch, becomes a **Z2M Button / Scene**
- anything with an on/off you can switch becomes a **Z2M Relay**
- a repeater, or a device that reports nothing but its signal strength, becomes a **Z2M Repeater**
- a sensor becomes the kind that fits what it measures — contact, occupancy, water leak or temperature — or a general **Z2M Sensor** if it measures a mixture

A wall switch that can also send scene presses is made a **Z2M Relay**, so you can still switch its load from Indigo.

Each Indigo device remembers the Zigbee device's own permanent identity number, so it stays tied to the right one. **If you rename a device in zigbee2mqtt, the plugin renames the Indigo device to match** and carries on. If you move a device from one zigbee2mqtt to the other, the plugin follows it there.

If a device first made as a general sensor later turns out to be a button — some remotes only describe themselves fully after their first press — the plugin replaces it with a **Z2M Button / Scene** device. It never does this to a light, a switch, a blind, a lock, a thermostat or a presence sensor, because that would lose their controls.

## New devices

When zigbee2mqtt sends a new list with a device the plugin has not seen before, the plugin creates its Indigo device by itself, in the **Zigbee2MQTT** folder. zigbee2mqtt has to finish setting a new device up — it calls this the **interview** — before the plugin knows what the device can do, so a device part-way through pairing is created as soon as its interview is complete. If zigbee2mqtt says the interview failed, the Event Log says so, and the device is created once you have had zigbee2mqtt interview it again, with **Plugins → Zigbee2MQTT Bridge → Interview a Device Again...**.

The plugin only creates a device by itself when it sees it arrive. A device that finished pairing while the plugin was stopped is not new to it when it starts, so run **Discover & Create Devices** for that one. This is deliberate: creating everything in the first list would bring back any Indigo device you had deleted on purpose.

The readings of a new device show **Not reported yet** until the device sends them, in place of a 0 that looks like a real reading.

## Everything a device says

Each kind of device has the readings you would expect, listed on the [Your devices](devices.md) page. Beyond those, any other field a device sends is kept as a state of its own, as a number, a word or a tick box to match what the device sent, so a reading the plugin has no special place for still reaches Indigo.

## Staying connected

The plugin checks every 30 seconds that messages are still arriving. If nothing has come in for five minutes, it sends a small message under zigbee2mqtt's topic prefix, where it listens, so the broker hands it straight back. If even that has not come back by the next check, it drops the connection and makes a new one. This catches a connection that has stopped working without saying so, which can happen after a network hiccup.

However many times it has to start the connection again, the Event Log says so once, and once more when messages arrive again, with how long they were gone. A broker that turns the plugin away, over a wrong password, say, is reported once too, not at every try. It takes a message, not just a connection, to count as working again, because a broker can let the plugin in and still pass on nothing.

A quiet Zigbee network does not set this off, because the broker hands the plugin's message back even when zigbee2mqtt and every device are silent. **Watchdog Silence Limit** on the [Settings](settings.md) page changes the five minutes, but a higher figure only makes the plugin slower to notice a stuck connection.

When the Mac goes to sleep, the plugin disconnects from the broker cleanly, and it reconnects when the Mac wakes. The time asleep does not count as zigbee2mqtt being away.

## When zigbee2mqtt cannot be heard

The MQTT broker keeps the last message zigbee2mqtt sent on many topics, and hands them to the plugin each time it connects. Those are a record of the past, not news. After the broker restarts it can still hold **online** for a zigbee2mqtt that has stopped, because zigbee2mqtt was not there to change it. So the plugin believes a zigbee2mqtt is running only when it hears something from it as it happens. The plugin's own requests, which the broker also passes back, do not count, and if you run more than one zigbee2mqtt, news from one says nothing about the others.

When the plugin connects and has nothing but the broker's stored **online** for a zigbee2mqtt, it asks that zigbee2mqtt for a health check, and it asks again whenever one has been quiet for the **Watchdog Silence Limit**. If no answer comes within 30 seconds, the coordinator device's **Status** reads **not answering**, the Event Log says so, and any **Zigbee2MQTT Bridge Went Offline** trigger runs. The first check after connecting is asked twice before that, because after the broker restarts zigbee2mqtt can take longer than the plugin to get back onto it. Just after the plugin starts, where each zigbee2mqtt stands is only recorded, with no line in the Event Log and no trigger, because the plugin has not seen it change.

If the plugin loses the broker, or a zigbee2mqtt reports itself offline or does not answer, for more than 3 minutes, every device on that zigbee2mqtt shows the error **bridge down**, and the Event Log says so in one line. A zigbee2mqtt with no devices in Indigo has nothing to mark, so it gets no such line. A device's split-out devices show it too. The plugin looks again every few seconds, so if anything else clears the error while that zigbee2mqtt is still silent, the plugin puts it back. The error lifts, again with one line in the Event Log, once the plugin hears from that zigbee2mqtt. A device zigbee2mqtt had called offline goes back to **offline** rather than looking healthy, and the plugin asks the mains-powered devices on that zigbee2mqtt for their current state, so anything that changed while it was away shows up. **Mark Devices When the Bridge Is Down** on the [Settings](settings.md) page turns the marking off.

A **bridge down** left from before the plugin restarted stays until the plugin hears from that zigbee2mqtt. If it does not come back, the error simply carries on, rather than clearing and coming back 3 minutes later.

## Offline devices

zigbee2mqtt decides for itself when a device has gone quiet for too long and reports it offline. When it does, the plugin sets the Indigo device's **Availability** to **Offline**, turns the device red in the device list, and writes one warning to the Event Log. Any plugin that watches for failed devices sees it too. It stays red until zigbee2mqtt hears from the device again, even while the plugin carries on updating the device's other readings. Then the red clears and the log says it is back online.

Only **online** and **offline** count. zigbee2mqtt sends an empty message when it removes or renames a device, and that changes nothing. Nor does an **online** the broker kept from earlier clear the red, until the plugin has heard from that zigbee2mqtt since the device went offline.

A command to a device zigbee2mqtt reports offline is still sent, in case the device is back before zigbee2mqtt notices, but the Event Log warns that commands to it may not arrive. It warns once, not for every command, until the device is back online. The same goes for the devices on a zigbee2mqtt that is not answering or reports itself offline. If the link to the broker drops at the moment a command goes, the Event Log says the command has not gone yet: it may still go when the link comes back.

## Network health

Every ten minutes, zigbee2mqtt sends a health report. The plugin copies the figures about the computer running zigbee2mqtt onto the **Z2M Coordinator** device, and each device's own figures onto that device. When a device's **Leave Count** goes up — it dropped off the network and joined again — the plugin writes a warning to the Event Log and runs any **Zigbee Device Rejoined** trigger. **Plugins → Zigbee2MQTT Bridge → Report Network Health** lists the devices that have done this most.

A health report is zigbee2mqtt talking about a device, not the device talking, and Indigo counts any change to a device as hearing from it. So the plugin writes a device's figures only when they have changed, and leaves its **Messages / sec** alone if the device has sent nothing since the last report, or is offline or **bridge down**. A dead device then does not look as if it was heard from every ten minutes. One device's figures that cannot be read do not stop the rest.

## Settings kept on the device

Some Zigbee devices keep their settings in their own memory rather than in zigbee2mqtt — a presence sensor's sensitivity, how long it waits before saying a room is empty, how often a sensor reports. After a battery change some of them go back to their factory settings, and nothing tells you. Two presence sensors in my bedroom did exactly that and stayed wrong for four weeks.

So each device's settings window has a **Device Settings** section, built from the settings that particular device says it has. It only lists settings the device can both be told and report back, so the plugin can always tell whether the device still agrees. It leaves out the things you switch from Indigo, such as on and off or brightness, which the plugin would otherwise put back every time you used them. Choose a value and click **Save**, and the plugin sends it to the device.

From then on, every time the device reports, the plugin compares what it says with what you chose. If they differ, the plugin writes a warning to the Event Log and sends your setting again. It does this at the moment the device reports because a battery device only listens while it is awake, and a device that has just reported is awake. For the same reason it pays no attention to an old report the broker passes on when the plugin connects, which says nothing about whether the device is awake now. It sends a setting again at most once every half hour. After three tries that do not take, it says so and from then on tries once a day, so a device that will not keep a value is not sent it all day long, and one that reset and missed all three tries is not left wrong for good. The daily try is one send and one warning for the device, covering every setting it will not keep.

Leave a setting on **-- not managed --**, or blank, and the plugin leaves it alone. That is how every setting starts.

## Reporting figures the plugin holds

A Zigbee device sends a reading no sooner than a shortest gap after the last one, no later than a longest gap, and when it has changed by at least a smallest amount. zigbee2mqtt sets those three figures for each reading when a device pairs, and sets its own again whenever the device is paired again or set up again. So figures you have changed, to make a plug report its power less often, say, are lost without a word.

With **Hold Reporting Settings...** in the plugin's menu you give a device the figures to keep. They are stored with the Indigo device. zigbee2mqtt's list of devices says what reporting each device has now, so the plugin can compare the two without asking the device anything: **Check Reporting** says where they differ, and **Re-apply Reporting...** sends the entries that differ, one at a time, waiting for zigbee2mqtt's answer to each.

Nothing is sent by itself unless you tick **Put Held Reporting Back by Itself** in the plugin's settings. Then, when a new list of devices shows that a held device's reporting has changed, the plugin waits until what the list shows for that device has stood still for a minute, and then sends the held figures once, only while the device is online and at most once in six hours for each device. The wait is there because zigbee2mqtt sets its own reporting on a device just after pairing or interviewing it, and publishes its list again when it has done so. If zigbee2mqtt takes longer than a minute over that, as it can with a battery device that is slow to wake, its own figures can land after the plugin's and stay for up to six hours, so after pairing a device again it is worth running **Re-apply Reporting...** once zigbee2mqtt has finished with it. If zigbee2mqtt's own figures land while the plugin's requests are still being answered, the plugin warns once and does not send again by itself while that difference stands. Use **Re-apply Reporting...** then. An old list the broker passes on when the plugin connects is never acted on. If zigbee2mqtt takes the figures and its list still shows something different, the plugin says so once and leaves it there, so it cannot go round in a circle. The only thing ever sent is a request to set reporting. No device is switched.

## zigbee2mqtt's own options for a device

zigbee2mqtt keeps a few settings of its own about each device, such as an offset on a temperature reading or the time occupancy is held. They live in zigbee2mqtt, not in the device and not in Indigo. zigbee2mqtt's list of devices says which options each device has, and its settings message says what each is set to, so the plugin can show both without asking for anything.

**zigbee2mqtt Device Options...** in the plugin's menu, and the **Set zigbee2mqtt Device Option** action, change one option at a time. The plugin checks the value, sends zigbee2mqtt one request and writes down what zigbee2mqtt says it changed. It keeps no copy of the option and never sends it again: zigbee2mqtt is the only place the value lives. This is built from zigbee2mqtt's documents and not yet proven.

## Thermostats that do more than heat

zigbee2mqtt lists what each heating control can do: its modes, its presets, its fan modes and whether it has a cool setpoint. The plugin reads that list when it makes a thermostat, and gives the Indigo device a cool setpoint and a fan control only where the list has them. A command for something the device does not list is refused with a warning and nothing is sent. What Indigo shows always comes from the device's own reports. A radiator valve that only heats lists none of this, so nothing about it changes. This is built from zigbee2mqtt's documents and not yet proven.

## Changing a device's type

The plugin picks each device's kind when it makes it, and after that it leaves the kind alone. If one came in as the wrong kind, **Change Device Type...** in the plugin's menu gives it another, in place: the device keeps its id, name, folder and settings, where deleting it and making it again would break everything that points at it. Only the kinds the device's features fit are offered, the triggers that would stop are listed first, and nothing is sent to the device. The plugin never does this by itself. It has not yet been proven on a real Indigo server, so back up your database first.

## Replacing a failed device

When a Zigbee device fails and a new one is paired in its place, zigbee2mqtt sees a new device with a new address, so the plugin would make a new Indigo device for it and leave the old one hearing nothing. **Replace a Device...** in the plugin's menu keeps the old Indigo device and points it at the new Zigbee device. Its id, name, folder and settings stay, so every trigger, control page and action group that uses it carries on.

The move is made in Indigo only. The Indigo device takes the new device's zigbee2mqtt name, address, make and model, and which zigbee2mqtt it is on, and the plugin works out again what it can do, as **Refresh Device Capabilities** would. Messages from the new device reach it at once. Until the new device reports, it shows the old device's last readings.

If the plugin had already made an Indigo device for the new one, that device is switched off and renamed with **(replaced, safe to delete)** after its name. The plugin never deletes it, and never sends its messages to it again, even if you enable it. The plugin takes over only a device it made by itself in the last 7 days. One that is older, or that you made by hand, is refused, and the window says to delete it first if it is not wanted.

The move itself sends nothing to zigbee2mqtt or to either device. As at any start, the plugin then asks the kept device for its current state if it is a kind that can answer. Settings the plugin keeps on the device, and reporting figures it holds, stay on the Indigo device, but they were written for the old device. So the plugin stops putting them back by itself until you apply them: save the device's settings for the first, and run **Re-apply Reporting...** for the second.

The plugin does not rename the new device in zigbee2mqtt or remove the old one. Both are done in zigbee2mqtt's own pages. The Indigo device follows a rename by itself, as any device does.

It is built from the documents, and has not yet been proven on a real Indigo server, so back up your database first.

## Commands that do not arrive

When Indigo sends a command, the plugin hands it to the broker and zigbee2mqtt passes it to the device over the radio. If the device does not answer, because it is switched off at the wall, out of range or asleep, zigbee2mqtt says so in its own log and tells nobody else. The plugin listens to that log, and when a line names a device and a command the plugin sent in the last minute and a half, it writes what happened onto the device's **Last Command Problem**, runs the **Zigbee Command Not Answered** trigger and notes it in its own log file.

It is a warning in the Event Log only if you ask for that, with **Show Command Problems in the Event Log** in the plugin's settings. Then each problem is one warning, and it is not repeated while the problem stands, which is until the device next reports. Devices that fail together are one line. A device that zigbee2mqtt already calls offline never warns, since you have been told about that once.

The plugin acts on lines about its own commands. zigbee2mqtt's line names the device and what was being set, and does not say who asked, so the plugin goes by what it sent: a line counts when the plugin sent that device that same thing in the last minute and a half. Once the device has reported the change the plugin asked for, that command is no longer counted. A command for a value the device already had, such as switching on a plug that is already on, cannot be seen to arrive, so it stays counted for the full minute and a half. So what zigbee2mqtt logs about a command sent from its own web page, or from another program, is nearly always left alone. The exception is a command for the same thing, to the same device, that fails within a minute and a half of one of the plugin's, before the device has reported the plugin's change. That one is taken for the plugin's.

## What goes in the log

The Indigo Event Log only shows things you might need to know about: devices joining or leaving the network, a device going offline or coming back, a command that could not be delivered or may not arrive, a command a device did not take if you have asked to see those, a setting put back, a firmware update, and anything that went wrong. Routine activity — each command sent, each status request, the steps of connecting to the broker — is written to the plugin's own log file instead, so the Event Log does not fill up with it. The [Settings](settings.md) page shows how to have it in the Event Log as well. Every warning and error goes to the plugin's own log file too, so that file shows a problem beside the commands that led up to it.

The plugin also tells SQL Logger, if you use it, not to keep a history of **LastSeen**, **Link Quality** and **Messages / sec**, which change with every message a device sends and would otherwise fill the history with thousands of rows a day. Every reading you care about — temperatures, motion, doors, power — is kept as before.
