---
title: Settings
nav_order: 7
---

# Settings

## The plugin's settings

Open these with **Plugins → Zigbee2MQTT Bridge → Configure**. When you click **Save**, the plugin reconnects to the broker with the new settings, unless all you changed were the **New Devices** settings, the **Low Battery Below** figure or the two logging boxes at the bottom, which need no new connection.

### MQTT Broker

| Setting | What it does |
|---|---|
| **Broker Host** | The network address of your MQTT broker, such as `192.168.1.10`, or its name on your network. The plugin cannot connect until this is filled in, here or in the shared settings file described below. |
| **Broker Port** | The port the broker listens on, 1883 to start with, which is the usual one. If your broker listens on another port, type it here. A port in the shared settings file described below is used ahead of this one. |
| **Username** | The broker's username, if it has one. Leave it blank if your broker does not ask for one. |
| **Password** | The broker's password, if it has one. |

### Topic Configuration

| Setting | What it does |
|---|---|
| **Topic Prefix** | zigbee2mqtt's base topic — the word it starts every message with. It is `zigbee2mqtt` to start with, which matches zigbee2mqtt's own starting setting. It must match exactly, or the plugin hears nothing. It cannot be left blank. It can have several parts separated by `/`, such as `house/zigbee2mqtt`, but not `+` or `#`. |
| **Second Topic Prefix** | If you run a second zigbee2mqtt, its base topic, such as `zigbee2mqtt_2`. It can be a second Zigbee radio in another building, or a second network for any other reason. Leave it blank if you run only one. Devices on both come into the same plugin, and two devices with the same name on the two are kept apart. The two prefixes must be different, and one cannot start with the other, such as `zigbee2mqtt` and `zigbee2mqtt/second`. |
| **More Topic Prefixes** | For a third zigbee2mqtt and beyond. Type each base topic with commas between them, and add `=` and a name after one if you want it named, such as `zigbee2mqtt_3 = Workshop, zigbee2mqtt_4`. Leave it blank if you run one or two. The plugin listens to up to 8 zigbee2mqtts in all. Each prefix must be given once only, cannot hold a space, `+` or `#`, and cannot start with another prefix followed by `/`. The window will not save a list that breaks one of those rules, and says which entry is wrong. After adding one, run **Create Coordinator Devices** so it has its coordinator device. Taking a prefix out never deletes a device: its devices stay in Indigo and hear nothing until you put the prefix back. |
| **Name of the Main Network** and **Name of the Second Network** | A name for the zigbee2mqtt on **Topic Prefix** and on **Second Topic Prefix**, such as `Upstairs`. The plugin's menus and log lines then show the name in place of the topic prefix. Leave them blank to see the topic prefix, as before. A name can be up to 40 characters, cannot hold a comma or an equals sign, and no two networks can share one. Topics, device settings and the names of coordinator devices always use the prefix itself. |

The plugin reconnects to the broker when you save a change to which prefixes it listens to. A change of name alone, or the same prefixes typed in another order, keeps it connected.

**More Topic Prefixes** and the two names are built from the documents, not yet proven: the author's house runs two zigbee2mqtts with no names, and nobody has yet run the plugin with three. A report of how it goes is welcome.

### New Devices

| Setting | What it does |
|---|---|
| **Create New Devices by Themselves** | On to start with: a device or group that joins zigbee2mqtt gets its Indigo device at once, as it always has. Turn it off and nothing is made until you run **Discover & Create Devices**, so you can pair several devices and decide afterwards. A device that joined while it was off is not made later by itself, so run **Discover & Create Devices** for it. |
| **Folder for New Devices** | The Indigo device folder new devices go in. Leave it blank for the usual **Zigbee2MQTT** folder. The folder is made if it is missing, and if you rename it afterwards the plugin still uses it. Changing this setting moves nothing: devices already made stay where they are. |
| **Never Create** | zigbee2mqtt names or IEEE addresses, separated by commas, that never get an Indigo device, either by themselves or through **Discover & Create Devices**. A `*` matches anything, so `Kitchen*` covers every name that starts with Kitchen, and `*Remote` every name that ends with Remote. An entry must match the whole name, and capital letters do not matter. A comma always ends an entry, so a device whose zigbee2mqtt name has a comma in it goes on the list by its IEEE address. Each device it skips is named once in the plugin's own log each time the plugin starts. It never touches a device Indigo already has: delete that one yourself if you no longer want it. |

### Batteries

| Setting | What it does |
|---|---|
| **Low Battery Below (%)** | Each **Z2M Coordinator** device counts its own zigbee2mqtt's devices whose battery is below this figure, or that zigbee2mqtt says have a low battery, in **Low Battery Devices**, and names them in **Low Battery Device Names**. The **Low Battery Count Changed** event runs when the count goes up or down. It is 20 to start with, and takes a whole number from 0 to 100. A device that has not sent a battery reading yet is left out, and so is anything on mains power. Nothing is written to the log and no alert is sent: what to do about a low battery is up to your own trigger. |

### zigbee2mqtt Backups

| Setting | What it does |
|---|---|
| **Backup Folder** | Where **Back Up zigbee2mqtt** saves its files. Leave it blank for a folder called **Zigbee2MQTT Backups** in `/Library/Application Support/Perceptive Automation`, beside your Indigo folder, so Time Machine keeps a copy and an Indigo upgrade leaves it alone. A backup holds your Zigbee network's key, so do not choose a shared folder, and it refuses anything under **Web Assets**, which anyone on your network can download from. If the setting ever holds something that is not a full path, or is under **Web Assets**, the backup goes to the **Zigbee2MQTT Backups** folder instead, and the Event Log says so. |
| **Backups to Keep** | For each zigbee2mqtt, how many backups to keep. It is 10 to start with. When a new one is saved, the oldest beyond that number are deleted, going by when each was made rather than by its name, and never the one just saved. Only files this plugin made are ever deleted. A backup the plugin was stopped part way through writing is left with a name ending `.part`. It holds the network key too, so it is deleted an hour later. |

### Held Reporting

| Setting | What it does |
|---|---|
| **Put Held Reporting Back by Itself** | Off to start with, and it does nothing for a device that holds no reporting figures. You give a device figures to hold with **Hold Reporting Settings...** in [the plugin menu](plugin-menu.md). With this ticked, when zigbee2mqtt's list of devices shows that such a device's reporting no longer matches the figures held, as it does after the device is paired again, set up again or interviewed again, the plugin waits until the device's entry in the list has stood still for a minute, so that zigbee2mqtt has finished setting its own figures, then sends the held figures once. If zigbee2mqtt takes longer than that, which a slow battery device can, run **Re-apply Reporting...** once it has finished. The plugin sends only while the device and its zigbee2mqtt are online, and at most once for each device in six hours. If zigbee2mqtt takes the figures and still shows something different, the plugin says so once in the Event Log and does not send them again while that difference stands. If a send fails, the Event Log says so once, and later failures go to the plugin's own log file until one works. Only reporting requests are sent, so no device is ever switched. It takes effect as soon as you click **Save**, with no restart and no new connection to the broker. Left off, nothing is sent until you run **Re-apply Reporting...** yourself. |

### Advanced

| Setting | What it does |
|---|---|
| **Watchdog Silence Limit (s)** | How many seconds can pass with no message from the broker before the plugin checks the connection, by sending a message the broker hands straight back, and makes a new connection if it does not come back. It is 300 — five minutes — to start with, and cannot be less than 60. A quiet Zigbee network does not set it off, so there is no need to raise it there: a higher figure only makes the plugin slower to notice a stuck connection. [How it works](how-it-works.md) explains more. |
| **Mark Devices When the Bridge Is Down** | If the plugin loses its connection to the MQTT broker, or zigbee2mqtt reports itself offline or does not answer the plugin's health check, for more than 3 minutes, every device on that bridge shows the error **bridge down**, because its states are then only the last ones heard. The error stays until the plugin hears from that zigbee2mqtt itself again. The broker coming back is not enough, because the broker keeps zigbee2mqtt's last messages and hands them out even when zigbee2mqtt is not running. On to start with. |
| **Show Command Problems in the Event Log** | When zigbee2mqtt says a device did not take a command the plugin sent, the device's **Last Command Problem** says so, the **Zigbee Command Not Answered** trigger runs and one line goes to the plugin's own log file. Tick this to have that line in the Event Log as a warning as well. Several devices failing together make one line with a count, and a device zigbee2mqtt already reports offline never warns. It is off to start with, and takes effect as soon as you click **Save**, with no restart and no new connection to the broker. [Actions and triggers](actions-and-triggers.md) explains more. |
| **Log Other zigbee2mqtt Warnings and Errors** | Copies zigbee2mqtt's other warnings and errors into the plugin's own log file, each at most once in ten minutes with a count of repeats. They stay out of the Event Log unless **Show Debug Info in Event Log** is ticked as well. It is off to start with, and takes effect as soon as you click **Save**. |
| **Log Routine Activity to the Event Log** | Every command the plugin sends, each status request, devices announcing themselves and the steps of connecting to the broker are written to the plugin's own log file. Tick this to see them in the Indigo Event Log as well. It is off to start with. With this and **Show Debug Info** both ticked, each line still appears once. Warnings and errors always appear in the Event Log whatever this is set to. |
| **Show Debug Info in Event Log** | Adds a great deal of detail to the Event Log, including the routine activity above. Only useful when chasing a problem. |

The plugin's own log file is in Indigo's **Logs** folder, in a folder named `com.clives.indigoplugin.z2mbridge`, and is called `plugin.log`. It is the place to look if a light did not respond, because it records every command the plugin sent. It also holds every warning and error the plugin writes to the Event Log, beside the commands that led up to them. To see every message from one or two devices there as well, use **Debug Devices** on the plugin's menu, described on the [Plugin menu](plugin-menu.md) page.

### Keeping the broker details in one file

If you run several of my plugins, you can keep the broker's details in one shared file instead of typing them into this plugin. The file is called `IndigoSecrets.py` and lives in `/Library/Application Support/Perceptive Automation/`.

1. Find `IndigoSecrets_example.py` inside the plugin. In the Finder, right-click the `Zigbee2MQTTBridge.indigoPlugin` you downloaded, choose **Show Package Contents**, and look in **Contents → Server Plugin**.
2. Copy it to `/Library/Application Support/Perceptive Automation/` and rename the copy `IndigoSecrets.py`. If you already have an `IndigoSecrets.py` from another of my plugins, add the four lines below to it instead.
3. Open it in a text editor and fill in the four lines with your own details:

```
MQTT_BROKER   = "192.168.1.10"
MQTT_PORT     = 1883
MQTT_USERNAME = ""
MQTT_PASSWORD = ""
```

Leave the username and password as `""` if your broker has none.

When the file has a value, it is used, whatever the Configure window says. Any value the file leaves blank, or leaves out, is taken from the Configure window instead, and the port is 1883 only when neither gives one. The plugin reads the file when it starts, so after changing it, restart the plugin with **Plugins → Zigbee2MQTT Bridge → Reload**.

If the plugin cannot read the file, because of a half-finished edit, say, it uses the Configure window's settings instead. The Event Log says so once when the plugin starts, naming the file, and the line at fault where it can, but never what the file holds. Correct the file, then reload the plugin.

## Each device's settings

Open these by double-clicking a Zigbee device in Indigo. The plugin fills most of them in itself.

| Setting | What it does |
|---|---|
| **Friendly Name** | The device's name in zigbee2mqtt. It must match exactly, because that is how the plugin finds the device's messages. The plugin fills it in, and changes it by itself if you rename the device in zigbee2mqtt. If you type a new name here that the device's own zigbee2mqtt does not have, the window says so and does not save. A device you make by hand listens to the zigbee2mqtt named in **Topic Prefix**, so add a device from the second one with **Discover & Create Devices**. |
| **IEEE Address** | The device's permanent identity number, which it was made with. It cannot be changed. |
| **Vendor**, **Model** | The make and model zigbee2mqtt reports. |
| **Capabilities** | A summary of what the plugin found the device can do. |

### Device Settings

Some devices have a **Device Settings** section at the bottom. It lists the settings that particular device keeps in its own memory and can report back — sensitivity, delays, how often it reports, and so on — with the allowed range for a number and, where the device has reported it, what it is set to now.

- Choose a value, or type one for a number, and click **Save**. The plugin sends it to the device, unless the device already has it. A number must be in the range shown and, where the device counts in steps, such as **Range 0 to 10 in steps of 0.5**, on one of them.
- From then on, if the device ever reports something different, after a battery change, say, the plugin writes a warning to the Event Log and sends your value again. It sends it at most once every half hour for each setting. If the device still reports something else after three tries, the plugin says so in the Event Log and from then on sends it only once a day, until the device keeps it, you save the device's window again or the plugin restarts. That is one send and one warning a day for the device, naming every setting it will not keep. The count of three starts again only after the device has reported your value, and nothing else, for half an hour. Only a fresh report from the device counts, not an old one the broker passes on when the plugin connects.
- Leave a setting on **-- not managed --**, or blank, and the plugin leaves it alone. That is how every setting starts. To stop the plugin managing a setting you set before, set it back to **-- not managed --**, or empty the box, and click **Save**.
- The things you switch from Indigo, such as on and off, brightness, white temperature, a blind's position or a valve's setpoint, are not listed. The plugin would put them back every time you used them.
- A setting saved under the name an older version of the plugin used, or one of those controls saved before they were left out, is named once in the Event Log, and saving the device's window removes it.
- A stored value the device cannot take, such as a number that is not on one of its steps, is never sent. The Event Log names it once, and for a number says what the device takes. Set it again in the device's window.
- A setting that belongs to a group shows the group's name first, such as **Color options: Execute if off**.
- Some number settings also have named choices, listed under the field. A Hue bulb's **Color temp startup**, for one, takes **warm** or **previous**, and **previous** brings the bulb back at the colour it had before the power went off. Type the name or the number.

A battery device only listens while it is awake. If it is asleep when you click **Save**, the plugin sends your setting again the next time the device reports and differs.

To change one of these once, from a trigger or a schedule, use the **Set Device Feature** action. A setting the plugin manages here is marked **held** in that action's list, because the plugin puts its own value back the next time the device reports. The [Actions and triggers](actions-and-triggers.md) page explains.

[How it works](how-it-works.md) explains why this exists.

### Separate Devices

Some sensors have a **Separate Devices** section, listing readings such as **Temperature** or **Humidity** that can be given a device of their own. Tick one and click **Save**. The [Your devices](devices.md) page explains what happens.

### Coordinator devices

A **Z2M Coordinator** device has one setting, **MQTT Prefix**, which says which zigbee2mqtt it shows. It must match one of the topic prefixes in the plugin's settings, and the window will not save one that matches none of them. **Create Coordinator Devices** fills it in.
