---
title: When something goes wrong
nav_order: 9
---

# When something goes wrong

Each section starts with what you see, then what it means and what to do. A good first step for almost anything is **Plugins → Zigbee2MQTT Bridge → Test MQTT Connection**, which says in one go whether the plugin is connected and whether zigbee2mqtt is online.

## The log says "MQTT broker not configured yet"

The plugin does not know where your broker is. Fill in **Broker Host** in **Plugins → Zigbee2MQTT Bridge → Configure** and click **Save**, or put the address in `IndigoSecrets.py` as the [Settings](settings.md) page describes.

## The log says "MQTT broker unreachable"

The plugin cannot reach the broker at the address it has.

- Check **Broker Host** is the right address, and that the broker is running.
- If your broker uses a port other than 1883, check **Broker Port** in **Configure**, and the `MQTT_PORT` line if you keep the broker's details in the shared settings file — see [Settings](settings.md).
- The plugin keeps trying by itself, quietly, and connects as soon as the broker answers. Once messages arrive again, the log says the connection is working again, and how long it was out.

If the broker turns away the username or password, the log says **MQTT connect failed** with the broker's reason instead, once, not at every try. Check them in **Configure**, or in `IndigoSecrets.py` if you use it, because the file wins over the Configure window.

## The log says the broker refused the plugin's subscription

The broker let the plugin connect, but will not pass on zigbee2mqtt's messages, so nothing from that zigbee2mqtt can arrive. A broker does this through its access list, often called an ACL, which says which topics each user may use. Allow the user the plugin connects as to read and write everything under the topic prefix, such as `zigbee2mqtt/#`, then restart the plugin with **Plugins → Zigbee2MQTT Bridge → Reload**.

The log says this only if the broker refuses the subscription. A broker can also accept it and then pass on nothing the user may not read, without a word. That looks like the two sections on **MQTT silent** and **Test MQTT Connection** below.

## The log says it could not read IndigoSecrets.py

The shared settings file has a mistake in it, often a quote mark or bracket lost in an edit. The plugin carries on with the broker settings in its own Configure window, which may be blank, so it may not connect. The log names the line at fault where it can. Correct the file in a text editor, then restart the plugin with **Plugins → Zigbee2MQTT Bridge → Reload**.

## Discover & Create Devices says "No bridge device data yet"

The plugin has not yet had zigbee2mqtt's list of devices.

- Wait a few seconds after the plugin starts, then try again.
- Choose **Plugins → Zigbee2MQTT Bridge → Refresh Device List from MQTT** to ask for it. zigbee2mqtt leaves its list with the MQTT broker when it starts, and this asks the broker for it again.
- If the log then says **No device list has arrived from zigbee2mqtt**, the broker has lost the list, usually because it restarted. Restart zigbee2mqtt and it sends the list again.
- Check **Topic Prefix** in **Configure** matches zigbee2mqtt's base topic exactly. If they differ, the plugin connects to the broker but hears nothing from zigbee2mqtt.

## A device was skipped as "not yet interviewed"

zigbee2mqtt has not finished setting the device up after pairing, or its first attempt failed, so the plugin does not yet know what kind of device it is. Wake it — press its button, or set off its sensor — and let zigbee2mqtt finish. The plugin creates the device by itself once zigbee2mqtt has done so, or you can run **Discover & Create Devices** again.

If the log says zigbee2mqtt **could not finish interviewing** the device, waiting will not help. Interview it again with **Plugins → Zigbee2MQTT Bridge → Interview a Device Again...**, or pair it again. Once the interview works, the plugin creates the device by itself, or you can run **Discover & Create Devices**.

## A device shows "offline" in red

zigbee2mqtt has not heard from it for longer than it allows, and has marked it offline.

- For a battery device, check the battery.
- Check it has power, and is not too far from the nearest mains-powered Zigbee device, which passes messages on.
- A device that drops off and comes back often shows up in **Plugins → Zigbee2MQTT Bridge → Report Network Health**.
- If several go offline together, run **Check for Missing Routers...**. A router switched off at the wall leaves the devices that relied on it cut off until they find another way.
- **Report Network Map...** shows which router each device talks through and how good the link is. A device on a weak link (below 50 out of 255) drops out more often. Moving it, or putting a plug-in repeater between it and its router, usually cures it.

The red clears by itself when the device is heard from again. The coordinator device's **Offline Devices** shows how many are offline at once.

## Devices show "bridge down" in red

The plugin has not heard from that zigbee2mqtt for more than 3 minutes, so what the devices show is only the last thing heard.

- Run **Test MQTT Connection**. It says whether the plugin is connected to the broker, and whether each zigbee2mqtt reports itself offline, does not answer a health check, or has not been heard since the plugin connected.
- If zigbee2mqtt has stopped, start it again. The red lifts by itself once the plugin hears from it, and the plugin asks the mains-powered devices for their current state.
- If you have changed or cleared a **Topic Prefix** in **Configure**, the devices still on the old prefix show **bridge down** after 3 minutes, because the plugin no longer listens there. Put the prefix back, or move the devices to a zigbee2mqtt the plugin listens to.

## The coordinator says "not answering"

The plugin asked zigbee2mqtt for a health check and had no reply within 30 seconds. Usually zigbee2mqtt has stopped, or did not connect again after the broker restarted, which the broker cannot tell the plugin. Look at zigbee2mqtt's own web page or log, and restart it if need be. The status goes back to **online** as soon as zigbee2mqtt answers.

## A device has stopped reporting, but is not offline

First check the coordinator device's **Availability Tracking**. If it says **disabled** or **probably off**, zigbee2mqtt is not reporting dead devices at all, so none will ever turn red. Turn it on in zigbee2mqtt (**Settings → Availability**, or `availability: enabled: true` in `configuration.yaml`) and restart zigbee2mqtt. Even when it is on, a battery device is only called offline after it has been silent for a long time. **Battery Device Offline After** says how long.

Choose **Plugins → Zigbee2MQTT Bridge → Set Up a Device Again...**. It asks zigbee2mqtt to run the device's setup again, which often brings back the readings after a firmware update or a change of Zigbee radio. A battery device must be awake: press its button or set off its sensor first. The log says whether it worked. Setting a device up again makes zigbee2mqtt set its own reporting figures, so if the device holds figures of yours the log reminds you to run **Re-apply Reporting...** afterwards.

## A plug or sensor reports far more often, or far less often, than it did

zigbee2mqtt sets a device's reporting figures again whenever the device is paired again or set up again, so figures you had changed are lost. Choose **Plugins → Zigbee2MQTT Bridge → Hold Reporting Settings...** to give the device the figures to keep, then **Re-apply Reporting...** whenever **Check Reporting** says they differ. To have the plugin put them back by itself, tick **Put Held Reporting Back by Itself** in **Configure**. [The plugin menu](plugin-menu.md) explains the figures.

## A light or plug does not respond

- Look in the Event Log for a line saying the command was **not delivered**. If there is one, the plugin could not reach the broker — see the sections above.
- If there is no such line, the command reached zigbee2mqtt. Look at the device's **Last Command Problem**. If zigbee2mqtt said the device did not take the command, it says what was sent and why, such as the device not answering in time. To see these in the Event Log as they happen, tick **Show Command Problems in the Event Log** in the plugin's **Configure** window.
- Check whether the device responds from zigbee2mqtt's own web page. If it does not, the trouble is between zigbee2mqtt and the device, often power or range.
- The plugin's own log file records every command it sent. The [Settings](settings.md) page says where it is.
- To watch one device closely, choose **Plugins → Zigbee2MQTT Bridge → Debug Devices...**, tick it and try again. Every message from it and every command to it then goes to the plugin's own log file, for the time you chose.

## The plugin's own log says zigbee2mqtt now describes a device differently

After a zigbee2mqtt update, or after a device is interviewed again, zigbee2mqtt can describe a device differently: a new feature such as power-on behaviour, one that has gone, or a new model. The plugin notices when it next receives the list of devices and writes one line about it to its own log file, naming the device and what changed. It does not change the device's kind or what it can do, though from version 2.25.2 the make and model the plugin stores for it follow zigbee2mqtt by themselves. To pick up a new or lost feature, choose **Plugins → Zigbee2MQTT Bridge → Refresh Device Capabilities**. The first list after the plugin starts is only taken as the starting point, so a change made while the plugin was stopped is not noted.

## A device has come in as the wrong kind

Choose **Plugins → Zigbee2MQTT Bridge → Refresh Device Capabilities**, which looks again at what each device can do and corrects what it can without replacing the device.

If it is still wrong, choose **Plugins → Zigbee2MQTT Bridge → Change Device Type...**. It gives the device another kind in place, from the kinds its features fit, and keeps its id, name, folder and settings. The window lists the triggers that watch a state the new kind does not have, which stop running until you point them at another state. Back up your Indigo database first, because this has not yet been proven on a real Indigo server. [The plugin menu](plugin-menu.md) says more.

The older way still works: delete the Indigo device and run **Discover & Create Devices** to make it again. That gives it a new identity in Indigo, so any trigger, script or control page that used the old one has to be pointed at the new one.

The plugin never changes or replaces a device by itself, with one exception. A device that came in as a **Z2M Sensor**, **Z2M Repeater**, **Z2M Relay** or **Z2M Temperature Sensor**, and then turns out to be a plain button, is replaced by a **Z2M Button / Scene** when it sends a live press. That happens only when zigbee2mqtt's own record of the device, on the same zigbee2mqtt, is complete and shows a button and nothing else. A device that reports presence, motion, a door or window, or any alarm is never replaced, and nor is one whose kind you chose with **Change Device Type...**.

## A thermostat can cool, or has a fan, and Indigo does not show the controls

A thermostat made before version 2.25.0 was made as heating only. Choose **Plugins → Zigbee2MQTT Bridge → Refresh Device Capabilities**, which reads what zigbee2mqtt says the device can do and gives it Indigo's cool setpoint and fan control where the device lists them. A device that lists none of these is left alone. Presets need no refresh: the **Set Thermostat Preset** action reads them from zigbee2mqtt's list each time. This is built from the documents and not yet proven, so if Indigo's controls do not change, say so on the [Indigo forum](https://forums.indigodomo.com) or as a GitHub issue, naming the device.

## A Zigbee device has failed and a new one has taken its place

Pair the new device in zigbee2mqtt, then choose **Plugins → Zigbee2MQTT Bridge → Replace a Device...**. It keeps the old Indigo device, with its id, name, triggers and settings, and points it at the new Zigbee device. If the plugin has already made an Indigo device for the new one, that device is switched off and renamed so you can tell it is safe to delete. It is never deleted for you. [The plugin menu](plugin-menu.md) page says what is checked first. It is not yet proven, so back up your database before you use it.

Remove the old device in zigbee2mqtt's own pages when you are ready. Until you do, **Discover & Create Devices** would make a new Indigo device for it, unless you name it in **Never Create**.

## The log says two devices are both bound to the same thing

Two Indigo devices point at one Zigbee device, usually because one was made by duplicating the other. Only one of them can receive the Zigbee device's messages, and the log names which one now does. Delete the one you do not want, or open its settings and give it the name of a different Zigbee device. If you delete or disable the one that was receiving, the other takes over again without a restart.

## The log says a device is listed by both zigbee2mqtt bridges

This happens when a Zigbee device has been moved from one zigbee2mqtt to the other and the first still has its old record. The plugin cannot tell which record is the live one, so the Indigo device stays with the zigbee2mqtt it was already bound to and nothing is moved. The log line says which record to remove. Once only one zigbee2mqtt lists the device, the Indigo device follows it there.

## A button trigger does not run on a second press

A **Device State Changed** trigger on **Button Action** runs when the kind of press changes, so the second of two identical presses does not run it. Use the **Zigbee Button Pressed** trigger instead, which runs on every press. The [Actions and triggers](actions-and-triggers.md) page shows how.

## A setting sent to a battery device does not take

Battery devices only listen while they are awake. Press the device's button or set off its sensor, then send the setting again. If you set it in the device's **Device Settings** section instead, the plugin sends it again by itself when the device reports something different, at most once every half hour. After three tries it says so, and from then on sends it only once a day: one send and one warning a day for the device, however many of its settings will not take. If it has come to that, check the device in zigbee2mqtt, then save the device's window to let it try again at once.

## Several devices stopped taking commands at the same moment

With **Show Command Problems in the Event Log** ticked, the Event Log says so in one line, with how many devices and some of their names. Devices that fail together usually share a router that has lost power or gone out of reach: a plug pulled out, or a light switched off at the wall. **Plugins → Zigbee2MQTT Bridge → Check for Missing Routers...** names a router that has stopped answering, and **Report Network Map...** shows which devices talk through which router.

## The log says "MQTT silent"

No message had come from the broker for longer than **Watchdog Silence Limit (s)**, and then either the plugin was not connected at all, or a test message it sent did not come back. The plugin sends that message under zigbee2mqtt's topic prefix, where it listens, so the broker hands it straight back even when zigbee2mqtt and every device are quiet. When it does not come back, the connection really is stuck. The plugin has already started it again, and keeps trying quietly until it works. The log says so once, then once more when messages arrive again, with how long they were gone.

A quiet Zigbee network does not cause this, so raising **Watchdog Silence Limit (s)** cures nothing. It only makes the plugin slower to notice the next time. If it happens often:

- Run **Test MQTT Connection**.
- Look in the broker's own log, and check how many connections it allows.
- Check that the Mac's network connection is steady.
- If it happens soon after every start, the broker may not be passing on messages under the topic prefix to the user the plugin connects as. Check its access list, as described above.

## Test MQTT Connection says output, retain or last_seen is wrong

These are zigbee2mqtt's own settings, read from what it sends the plugin, and the line says what to change.

- **output** must send json, which zigbee2mqtt does unless told otherwise. With output set to **attribute** alone, the plugin hears nothing from any device. Set it back to **json**, or to **attribute_and_json**, in zigbee2mqtt's settings and restart zigbee2mqtt.
- **retain** must not be forced off. With **force_disable_retain** on, the broker keeps nothing for the plugin, so after a restart the plugin has no list of devices until zigbee2mqtt sends one by itself. Turn it off in zigbee2mqtt's MQTT settings.
- **last_seen** off is allowed, but each device's **Last Seen** then never moves. Set it to **ISO_8601** in zigbee2mqtt's settings to have it.

If the line says zigbee2mqtt has not sent its settings yet, wait a moment and run the test again, or choose **Refresh Device List from MQTT** first.

## Test MQTT Connection says no message has arrived since it connected

The plugin reached the broker, but nothing has come in on that connection. A zigbee2mqtt that is running always leaves a few messages with the broker, so check that **Topic Prefix** in **Configure** matches zigbee2mqtt's base topic exactly. If it does, check the broker's access list for the user the plugin connects as, as described above. A broker that refuses the subscription makes the log say so, but one can also accept it and then pass on nothing, without a word.

## Report Network Health says "No health data yet"

zigbee2mqtt sends its health report every ten minutes, so wait for the next one. If none ever arrives, check that the health report is switched on in zigbee2mqtt's own settings.

## Still stuck?

Choose **Plugins → Zigbee2MQTT Bridge → Test MQTT Connection**, copy the lines it writes to the Event Log, and post them on the [Indigo forum](https://forums.indigodomo.com) with a description of what you see. If the trouble is with one device, add what **Report Device Details...** writes about it. Read both through before you post them: neither holds the network key or the broker password, but they do hold your broker's address, your devices' addresses and their names. You can also [raise an issue on GitHub](https://github.com/Highsteads/Zigbee2MQTTBridge/issues).
