---
title: The plugin menu
nav_order: 8
---

# The plugin menu

These are under **Plugins → Zigbee2MQTT Bridge**. Most of them write their answer to the Indigo Event Log.

## Devices

| Menu item | What it does |
|---|---|
| **Discover & Create Devices** | Makes an Indigo device for every Zigbee device zigbee2mqtt knows about that does not have one yet, and puts them in the **Zigbee2MQTT** folder, or the one named in **Folder for New Devices**, along with a device for each zigbee2mqtt group of lights or switches. It never makes a second copy, so it is safe to run at any time. It works whether or not **Create New Devices by Themselves** is on, and it skips anything named in **Never Create**, saying how many at the end. A device zigbee2mqtt has not finished setting up, or could not set up, is skipped and named in the log. So is a Zigbee device that already has an Indigo device under an older name. Where Indigo already has a device of the same name, the new one gets the name of its zigbee2mqtt after it in brackets. |
| **Create Coordinator Devices** | Makes one **Z2M Coordinator** device for each zigbee2mqtt you connect, named such as **Z2M Bridge (zigbee2mqtt)**, if it does not have one already. |
| **Refresh Device List from MQTT** | Asks the MQTT broker to send zigbee2mqtt's list of devices again, so the plugin catches up without a restart. If no list arrives within half a minute, the log says so. |
| **Refresh Device Capabilities** | Looks again at what each of your existing Zigbee devices can do, and corrects what the plugin has stored — whether a bulb can change colour, say — and the sub-type Indigo shows for it, such as a colour bulb or a plug. It never changes a device into another kind: one that came in as the wrong kind has to be deleted and made again, as [When something goes wrong](troubleshooting.md) explains. Your devices keep their names, and every trigger and control page pointing at them carries on working. Use it after a zigbee2mqtt update has changed how it describes a device. A device zigbee2mqtt has not finished setting up is left exactly as it is, and so is one you have disabled in zigbee2mqtt. |
| **Report Orphaned Devices** | Lists any Indigo device whose Zigbee device zigbee2mqtt no longer knows about — removed, or paired again under a new identity. It only reports, it never deletes anything. A device you have disabled in zigbee2mqtt is still paired, so it is listed apart and not counted as orphaned. A device on a zigbee2mqtt that has not sent its list of devices since the plugin started is not judged at all, and the log says how many were left out, so run **Refresh Device List from MQTT** and try again. |
| **Report Network Health** | Lists, for each zigbee2mqtt, how long it has been running, how hard its computer is working, and which devices have dropped off the network and joined again or taken a new network address, worst first. It needs zigbee2mqtt's health report, which arrives every ten minutes. |
| **Report Device Details...** | Writes one block to the Event Log holding everything a helper on a forum usually asks about a device: its model and maker, firmware, power, how its interview went, its addresses, endpoints and clusters, bindings and reporting, every feature with whether it can be set or asked for, its options in zigbee2mqtt's settings, whether it is online, when it was last seen and its link quality. For a device Indigo has, it adds the Indigo side: its type and id, what the plugin found it can do, and each setting the plugin keeps on it with whether the device agrees. It says plainly when zigbee2mqtt does not support the device or has not finished interviewing it. The list also offers devices zigbee2mqtt knows that have no Indigo device. It reads what the plugin already holds, so it asks the device nothing. It never includes the network key or the broker password, but it does hold the device's addresses and names, so read it through before you post it anywhere public. |
| **Report Network Map...** | Has zigbee2mqtt ask every router which devices it can hear, then writes a report to the log: devices with no route or a weak one first, then each router with how many devices rely on it, then every device and the router it talks through, weakest first. If a router does not answer, the report says so, because a device that talks through it then shows no route even if it has one. Where the map gives no strength for a link, the report says so rather than showing 0. A light that devices rely on is pointed out, because switching it off at the wall cuts them off. zigbee2mqtt asks the routers a second apart, so a large network takes a few minutes — mine took just over two. Run it now and then, not every hour. |

## Firmware

| Menu item | What it does |
|---|---|
| **Check for Firmware Updates** | Asks zigbee2mqtt to check every device that can take updates. It only looks, it installs nothing. Battery devices answer when they next wake. |
| **Report Firmware Status** | Lists every device that can take updates, its version, the newest version, and whether an update is waiting. |
| **Update Device Firmware...** | Lets you pick a device with an update waiting and install it. To start with it installs now on a device that runs from the mains, and the next time a battery device asks for one, since a battery device is asleep when asked now. You can choose **Now** or **The next time the device asks** instead. The [Firmware updates](firmware-updates.md) page explains what to expect. |
| **Cancel Firmware Update...** | Cancels a scheduled update, or stops one that is installing. |

## Looking after zigbee2mqtt

| Menu item | What it does |
|---|---|
| **Back Up zigbee2mqtt...** | Saves zigbee2mqtt's settings and list of devices — everything you would need to set it up again on new hardware — to the backup folder set in **Configure**, for one zigbee2mqtt or all of them. It takes up to a minute, and the log says where the file went. The file holds your Zigbee network's key, so it is saved where only your Mac account can read it. |
| **Check for Missing Routers...** | Asks zigbee2mqtt whether any router — a mains-powered device that passes messages on — has stopped answering, usually because it has been unplugged or switched off at the wall. The log names any it finds, and so does the coordinator device. It can take a minute or two on a big network. |
| **Set Up a Device Again...** | Asks zigbee2mqtt to run a device's setup again, as when it first paired. Try it on a device that has stopped reporting. A battery device must be awake: press its button or set off its sensor first. |
| **Restart zigbee2mqtt...** | Restarts the zigbee2mqtt you choose. Every device on it stops answering for about half a minute. |

## Pairing

| Menu item | What it does |
|---|---|
| **Enable Pairing (Permit Join, 254s)** | Asks every zigbee2mqtt you connect to let new devices join for 254 seconds — a little over four minutes, the longest zigbee2mqtt allows. The log says it has asked, then what each zigbee2mqtt answered: open, and for how long, or why it refused. If one does not answer within a minute, the log says that too. The coordinator device's **Permit Join** shows it as well. |
| **Disable Pairing (Permit Join Off)** | Asks every zigbee2mqtt you connect to stop new devices joining, straight away, and the log says what each answered. |

## Log and help

| Menu item | What it does |
|---|---|
| **Toggle Timestamps in Log (on/off)** | Every line the plugin writes to the log starts with the time to the thousandth of a second, which helps when lining events up. This turns that on or off, for every line the plugin writes. It is on to start with, and your choice is saved as soon as you make it. |
| **Debug Devices...** | Tick one or more devices and choose how long: 15 minutes, an hour, 4 hours or a day. Until then, every message the plugin receives from those devices, and every command it sends them, goes to the plugin's own log file, with a long message cut short. Every other device logs as before, so one awkward sensor can be watched without turning on **Show Debug Info** for the lot. Open it again to change the devices, which are ticked when it opens. Tick none, or tick **Stop debugging every device**, to end it, and a restart of the plugin ends it too. The Event Log says which devices and for how long, and the plugin's own log says when each one's time is up. |
| **Test MQTT Connection** | Writes the plugin's version and details of your Mac and Indigo to the log, then checks that a broker is set, that the plugin is connected to it, that messages have come in since it connected and are still coming, and that each zigbee2mqtt says it is online. For each zigbee2mqtt it then gives one plain line each on its version, its coordinator's type and firmware, and the four zigbee2mqtt settings the plugin depends on: **output**, which must send json, **retain**, which must not be forced off, **last_seen**, which Last Seen needs, and availability tracking. It reads these from the settings zigbee2mqtt has already sent, and asks it for nothing. A zigbee2mqtt that has not sent them yet is named as such. It ends with **Connection test PASSED**, or a line for each thing that failed, and output not sending json or retain forced off each fail it. It is the thing to include if you ask for help on the Indigo forum. |
| **Show Plugin Info** | Writes the plugin's version and details of your Mac and Indigo to the log, with each zigbee2mqtt's version and its coordinator's type and firmware. |
