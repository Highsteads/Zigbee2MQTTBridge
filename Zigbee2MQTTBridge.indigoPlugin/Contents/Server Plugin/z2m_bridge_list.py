#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_bridge_list.py
# Description: Which zigbee2mqtt networks the plugin listens to, and what each
#              is called (v2.25.0).
#
#              One broker, several zigbee2mqtt base topics. Until 2.25.0 there
#              were two settings, a main prefix and an optional second one,
#              and about twenty places read the pair for themselves. Now every
#              one of them asks _bridge_list(), which gives the networks in
#              order as (topic prefix, name):
#
#                1. Topic Prefix               (mqtt_topic_prefix)
#                2. Second Topic Prefix        (mqtt_garage_topic_prefix)
#                3. More Topic Prefixes        (mqtt_more_topic_prefixes),
#                   a list in one field: "base_3 = Barn, base_4"
#
#              The two old settings keep their keys and their meaning, so an
#              install that never opens Configure again listens to exactly
#              what it did. A name is optional and is used in menus and log
#              lines in place of the bare topic; with no name the topic is
#              shown, as before. Topics, device props and the coordinator
#              devices are always keyed by the prefix, never by the name.
#
#              check_settings() is the Configure window's strict check and
#              refuses anything doubtful with a plain sentence. bridge_list()
#              is what the running plugin uses: it never raises, whatever the
#              prefs hold, and leaves out an entry of the list it cannot use.
#              It treats the two old settings exactly as the plugin always
#              has, apart from never listing the same prefix twice.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import z2m_helpers


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


# The most zigbee2mqtt networks the plugin listens to: the two fields and six
# more. Each is a subscription to <prefix>/# and a device list held in memory.
MAX_BRIDGES     = 8
MAX_NAME_LENGTH = 40

PREF_MAIN        = "mqtt_topic_prefix"
PREF_SECOND      = "mqtt_garage_topic_prefix"      # the key's old name stays
PREF_MORE        = "mqtt_more_topic_prefixes"
PREF_MAIN_NAME   = "mqtt_topic_prefix_name"
PREF_SECOND_NAME = "mqtt_second_topic_prefix_name"
DEFAULT_MAIN     = "zigbee2mqtt"

# Every Configure setting that says which networks there are or what they are
# called. A Save that changes these but leaves the SET of prefixes as it was
# keeps the MQTT connection (see plugin._save_keeps_connection).
BRIDGE_PREFS = frozenset({PREF_MAIN, PREF_SECOND, PREF_MORE,
                          PREF_MAIN_NAME, PREF_SECOND_NAME})


def _text(value):
    """A pref as stripped text, whatever was stored."""
    if value is None or isinstance(value, bool):
        return ""
    try:
        return str(value).strip()
    except Exception:
        return ""


def _get(values, key, default=""):
    try:
        return values.get(key, default)
    except Exception:
        return default


def prefix_fault(prefix, in_list=False):
    """Why a topic prefix cannot be used, as the end of a sentence, or None.
    A prefix is a literal topic: no wildcards, no empty levels. One in the
    list may not hold a space either."""
    if not prefix:
        return "is empty"
    if "+" in prefix or "#" in prefix:
        return "cannot contain + or #"
    if "" in prefix.split("/"):
        return "cannot start or end with / or contain //"
    if in_list and any(ch.isspace() for ch in prefix):
        return "cannot contain a space"
    return None


def name_fault(name):
    """Why a network's name cannot be used, or None. Blank is no name."""
    if len(name) > MAX_NAME_LENGTH:
        return f"is longer than {MAX_NAME_LENGTH} characters"
    if any(ch in name for ch in ",="):
        return "cannot contain a comma or an equals sign"
    if any(not ch.isprintable() for ch in name):
        return "holds a character that cannot be shown"
    return None


def nested(one, other):
    """True when one prefix sits inside the other: the broker would then send
    the plugin the inner one's messages twice."""
    return one != other and (one.startswith(other + "/")
                             or other.startswith(one + "/"))


def split_more(text):
    """The entries of More Topic Prefixes as (prefix, name, what was typed).
    Nothing is checked here. Blank text is no entries."""
    text = _text(text)
    if not text:
        return []
    rows = []
    for piece in text.split(","):
        typed = piece.strip()
        prefix, _eq, name = typed.partition("=")
        rows.append((prefix.strip(), name.strip(), typed))
    return rows


def check_settings(values):
    """The Configure window's check of the network settings: {field id: a
    plain sentence}, empty when all is well. Never raises."""
    errors = {}
    main        = _text(_get(values, PREF_MAIN))
    second      = _text(_get(values, PREF_SECOND))
    main_name   = _text(_get(values, PREF_MAIN_NAME))
    second_name = _text(_get(values, PREF_SECOND_NAME))

    if not main:
        errors[PREF_MAIN] = "Topic prefix is required."
    # The two long-standing fields keep their long-standing checks and
    # wording. A space inside one was always allowed, and stays so.
    for key, value in ((PREF_MAIN, main), (PREF_SECOND, second)):
        if value and ("+" in value or "#" in value):
            errors[key] = "A topic prefix cannot contain + or #."
        elif value and "" in value.split("/"):
            errors[key] = ("A topic prefix cannot start or end with / "
                           "or contain //.")
    if main and second and PREF_SECOND not in errors and (
            main == second or nested(main, second)):
        errors[PREF_SECOND] = ("The two topic prefixes must be different, and "
                               "neither can sit inside the other.")

    taken = [p for p in (main, second) if p]
    names = []                          # (field, name) in order
    if main_name:
        names.append((PREF_MAIN_NAME, main_name))
    if second_name:
        if second:
            names.append((PREF_SECOND_NAME, second_name))
        else:
            errors[PREF_SECOND_NAME] = ("Give the Second Topic Prefix as well, "
                                        "or clear this name.")

    more_fault = None
    for prefix, name, typed in split_more(_get(values, PREF_MORE)):
        if not typed:
            more_fault = ("There is an empty entry in the list. Take out the "
                          "extra comma.")
        elif typed.count("=") > 1:
            more_fault = (f"'{typed}' has more than one equals sign. Write a "
                          f"prefix, or a prefix = a name.")
        elif not prefix:
            more_fault = f"'{typed}' has a name but no topic prefix before the =."
        elif prefix_fault(prefix, in_list=True):
            more_fault = f"The topic prefix '{prefix}' {prefix_fault(prefix, in_list=True)}."
        elif prefix in taken:
            more_fault = (f"The topic prefix '{prefix}' is given more than once. "
                          f"Each network is listed once.")
        elif any(nested(prefix, other) for other in taken):
            inside = next(other for other in taken if nested(prefix, other))
            more_fault = (f"The topic prefixes '{prefix}' and '{inside}' cannot "
                          f"be used together: one sits inside the other, so "
                          f"its messages would arrive twice.")
        elif len(taken) >= MAX_BRIDGES:
            more_fault = (f"That is more than {MAX_BRIDGES} zigbee2mqtt networks "
                          f"in all, which is the most the plugin listens to.")
        elif "=" in typed and not name:
            more_fault = (f"'{typed}' has an equals sign but no name after it. "
                          f"Take out the = or add a name.")
        if more_fault:
            break
        taken.append(prefix)
        if name:
            names.append((PREF_MORE, name))
    if more_fault:
        errors[PREF_MORE] = more_fault

    # Names: usable, and no two alike, or a menu could not tell them apart.
    seen = {}
    for field, name in names:
        if field in errors:
            continue
        fault = name_fault(name)
        if fault:
            errors[field] = f"The name '{name[:MAX_NAME_LENGTH]}' {fault}."
        elif name.lower() in seen:
            errors[field] = (f"The name '{name}' is used twice. Give each "
                             f"network a name of its own.")
        elif any(name == p for p in taken):
            errors[field] = (f"The name '{name}' is the topic prefix of one of "
                             f"the networks. Choose another name, or leave it "
                             f"blank to show the topic prefix.")
        else:
            seen[name.lower()] = field
    return errors


def bridge_list(values):
    """([(topic prefix, name shown)], [entries of the list left out]) from the
    prefs as they stand. Never raises. A network with no usable name is shown
    by its topic prefix.

    The two long-standing settings are taken as the plugin always took them:
    stripped, used if not blank. Only the list is held to the strict rules,
    and an entry that breaks one is left out, never guessed at."""
    main   = _text(_get(values, PREF_MAIN, DEFAULT_MAIN))
    second = _text(_get(values, PREF_SECOND))
    rows = []
    if main:
        rows.append([main, _text(_get(values, PREF_MAIN_NAME))])
    if second and second != main:
        rows.append([second, _text(_get(values, PREF_SECOND_NAME))])
    dropped = []
    for prefix, name, typed in split_more(_get(values, PREF_MORE)):
        taken = [row[0] for row in rows]
        if (typed.count("=") > 1 or prefix_fault(prefix, in_list=True)
                or prefix in taken or any(nested(prefix, other) for other in taken)
                or len(rows) >= MAX_BRIDGES):
            dropped.append(typed or "an empty entry")
            continue
        rows.append([prefix, name])
    prefixes = {row[0] for row in rows}
    shown, used = [], set()
    for prefix, name in rows:
        if (not name or name_fault(name) or name.lower() in used
                or (name in prefixes and name != prefix)):
            name = prefix
        used.add(name.lower())
        shown.append((prefix, name))
    return shown, dropped


def prefix_set(values):
    """The set of topic prefixes the prefs give, for telling a Save that
    changed the networks from one that only renamed them."""
    return frozenset(prefix for prefix, _name in bridge_list(values)[0])


class BridgeListMixin:
    """See the file header above."""

    def _init_bridge_list(self):
        # (the five settings as stored, the list worked out from them): the
        # list is asked for on every message, the settings rarely change.
        self._bridge_list_cache  = None
        # Texts of More Topic Prefixes already warned about, once each.
        self._bridge_list_warned = set()

    def _bridge_list(self):
        """The zigbee2mqtt networks in order, as (topic prefix, name shown).
        The one place that reads the network settings."""
        prefs = self.pluginPrefs
        key = tuple(_text(_get(prefs, k, DEFAULT_MAIN if k == PREF_MAIN else ""))
                    for k in (PREF_MAIN, PREF_SECOND, PREF_MORE,
                              PREF_MAIN_NAME, PREF_SECOND_NAME))
        cached = getattr(self, "_bridge_list_cache", None)
        if cached is not None and cached[0] == key:
            return list(cached[1])
        shown, dropped = bridge_list(prefs)
        self._bridge_list_cache = (key, tuple(shown))
        if dropped:
            warned = getattr(self, "_bridge_list_warned", None)
            if warned is None:
                warned = self._bridge_list_warned = set()
            if key[2] not in warned:
                warned.add(key[2])
                one = len(dropped) == 1
                log(f"More Topic Prefixes in the plugin's Configure window holds "
                    f"{len(dropped)} {'entry' if one else 'entries'} the plugin "
                    f"cannot use, so {'it is' if one else 'they are'} left out: "
                    f"{', '.join(repr(d) for d in dropped)}. Open Configure and "
                    f"save it to see what is wrong.", level="WARNING")
        return shown

    def _bridge_prefixes(self):
        """Every configured topic prefix, in order."""
        return [prefix for prefix, _name in self._bridge_list()]

    def _bridge_label(self, prefix):
        """What to call a network in a menu or a log line: its name, or its
        topic prefix when it has none or is not one of the configured ones."""
        for known, name in self._bridge_list():
            if known == prefix:
                return name
        return prefix
