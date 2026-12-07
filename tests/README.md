# Zigbee2MQTT Bridge — the tests

A pytest suite for the plugin. It runs without Indigo: `indigo_stub.py` stands in for the `indigo` module, so the suite runs anywhere with Python 3.13 and pytest.

## Running

From the top folder of the clone, such as `~/GitHub/Zigbee2MQTTBridge`:

```bash
python3 -m pip install pytest                # once
python3 -m pytest tests -q                   # every test
python3 -m pytest tests -q -k brightness     # only tests whose names match
```

Every test should pass, and a few skip where something they need is missing, such as paho or a time zone. Run with `-rs` to see why each one skipped.

On a Mac that runs Indigo, point `HOME` at a scratch folder and run from inside it, so nothing in a test can find the real home folder:

```bash
( R="$PWD"; S="$(mktemp -d)"; export HOME="$S"; cd "$S" && python3 -m pytest "$R/tests" -q -p no:cacheprovider; echo "exit=$?" )
```

Read the exit code itself, 0 for a pass. A pipe after pytest hides it.

## What keeps a test away from the house

- `conftest.py` puts a made-up `IndigoSecrets` module in place before the plugin is imported. Every key in it is blank, and the real file is never opened.
- It also refuses any connection to another machine, and any lookup of a name other than `localhost`, and the test that tried fails, even when the code that tried swallowed the refusal, as paho does. A test that asserts on the refusal itself is marked `expects_refused_connection`. A fake broker on `127.0.0.1` is still allowed. `test_harness_network_guard.py` proves the guard can fail.
- Each test's Indigo install folder, and so the default backup folder beside it, is a folder of its own under pytest's temporary folder.

## Real paho

Most tests use stand-ins for paho. The files whose names end `_real_paho.py`, and one test of the guard, use the real paho-mqtt against a small fake broker on `127.0.0.1`, and skip where paho 2.x cannot be imported. CI installs the version the plugin pins in `requirements.txt`, so they run there, and on GitHub `test_real_paho_in_ci.py` fails if they could not.

## Layout

- `conftest.py`: the made-up secrets, the network guard, and the shared fixtures (`plugin`, `plugin_mod`, `make_device`, `make_action`, `logs`, `local_time_zone` and others).
- `indigo_stub.py`: the fake `indigo` module. Its `indigo.Dict` behaves like the real one, which is not a Python `dict`, and its device state writes clear an error unless told not to, as Indigo's do.
- `test_*.py`: one file for each part of the plugin, or for each release's fixes. The first lines of each say what it covers.
- `zoo_manifest.py` and `zoo_real/`: the device zoo, a table of zigbee2mqtt device descriptions and the Indigo device each must become, used by `test_zoo.py`.

## Adding a test

1. Add to the file that covers that part, or start a new `test_<what it covers>.py`.
2. Use the fixtures in `conftest.py`. `make_device(id, name, deviceTypeId, ...)` registers a device in the stub's `indigo.devices`.
3. Patch `plugin._publish` wherever the code would send to MQTT.
4. A test of local time must pin its zone with `local_time_zone("Europe/London")`, or it passes or fails by where it runs.
5. Use made-up identifiers: addresses such as `192.168.1.10`, IEEE addresses such as `0x00124b00deadbeef`, and no real names.
