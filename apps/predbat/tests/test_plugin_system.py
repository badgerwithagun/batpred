# -----------------------------------------------------------------------------
# Predbat Home Battery System
# Copyright Trefor Southwell 2026 - All Rights Reserved
# This application maybe used for personal use only and not for commercial use
# -----------------------------------------------------------------------------
# fmt: off
# pylint: disable=consider-using-f-string
# pylint: disable=line-too-long
# pylint: disable=attribute-defined-outside-init

"""Tests for the plugin system: discovery, loading strategies, and the hook bus.

Plugin files are written to a temporary directory and loaded by the real discovery
machinery, so these tests exercise importlib loading, all three discovery strategies
(class name ending in Plugin, the PREDBAT_PLUGIN marker attribute, and the
initialise_plugin function fallback), the failure containment at each stage, and
hook dispatch including shutdown.
"""

import contextlib
import os
import shutil
import tempfile

from datetime import timedelta

from const import TIME_FORMAT
from plugin_system import PluginSystem, PredBatPlugin


class _FakeBase:
    """Minimal stand-in for the PredBat instance plugins are given: records log messages."""

    def __init__(self):
        """Initialise with an empty log."""
        self.log_messages = []

    def log(self, message):
        """Record a log message."""
        self.log_messages.append(str(message))


def _write(directory, filename, source):
    """Write a plugin source file into the discovery directory."""
    with open(os.path.join(directory, filename), "w") as handle:
        handle.write(source)


@contextlib.contextmanager
def _persistent_plugin_dir(name):
    """Yield a discovery directory that survives the run, one fixed path per name.

    The generated plugin files are real modules that coverage.py measures, and the
    coverage report needs their source to still exist when it reads the data file -
    a TemporaryDirectory would delete them and break `coverage json` for the whole
    run. The directory name is fixed, so repeated runs overwrite the same paths
    instead of accumulating; it is cleared on entry so a changed test version never
    leaves a stale plugin file behind for discovery to pick up.
    """
    directory = os.path.join(tempfile.gettempdir(), "predbat_plugin_system_fixtures", name)
    if os.path.isdir(directory):
        shutil.rmtree(directory)
    os.makedirs(directory)
    yield directory


# The plugin files below are deliberately self-contained: no imports of the predbat
# package, so each one is just its own module namespace for the discovery strategies.

NAMEBASED_PLUGIN = '''"""Test plugin: discovered by its class name ending in Plugin."""


class NameBasedPlugin:
    """Plugin found by the name-based strategy."""

    def __init__(self, base):
        self.base = base
        base.log("NameBasedPlugin initialised")

    def register_hooks(self, plugin_system):
        plugin_system.register_hook("on_update", self.on_update)

    def on_update(self):
        self.base.log("NameBasedPlugin on_update")

    def shutdown(self):
        self.base.log("NameBasedPlugin shutdown")
'''

ATTRIBUTE_PLUGIN = '''"""Test plugin: discovered by the PREDBAT_PLUGIN marker attribute."""


class Widget:
    """Plugin found by the attribute-based strategy; its name says nothing."""

    PREDBAT_PLUGIN = True

    def __init__(self, base):
        self.base = base
        base.log("Widget initialised")
'''

FUNCTION_PLUGIN = '''"""Test plugin: discovered by the initialise_plugin function fallback."""


class FunctionProvided:
    """Returned by initialise_plugin(); not discoverable by name or marker."""

    def __init__(self, base):
        self.base = base
        base.log("FunctionProvided initialised")


def initialize_plugin(base):
    """The final fallback strategy: a module-level factory function."""
    base.log("initialize_plugin called")
    return FunctionProvided(base)
'''

BROKEN_PLUGIN = '''"""Test plugin: the module itself raises on import."""
raise RuntimeError("plugin import exploded")
'''

INITFAIL_PLUGIN = '''"""Test plugin: the class name matches but initialisation raises."""


class InitFailPlugin:
    """Its __init__ raises, so discovery logs the failure and loads nothing."""

    def __init__(self, base):
        raise RuntimeError("init exploded")
'''

HOOKFAIL_PLUGIN = '''"""Test plugin: loads fine but its register_hooks raises."""


class HookFailPlugin:
    """The plugin is still loaded when hook registration fails."""

    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        raise RuntimeError("hook registration exploded")
'''

GOODBYE_PLUGIN = '''"""Test plugin: shuts down cleanly and hooks on_shutdown."""


class GoodbyePlugin:
    """Plugin with a shutdown method and an on_shutdown hook."""

    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        plugin_system.register_hook("on_shutdown", self.on_shutdown)

    def on_shutdown(self):
        self.base.log("GoodbyePlugin on_shutdown hook")

    def shutdown(self):
        self.base.log("GoodbyePlugin shutdown")
'''

QUIET_PLUGIN = '''"""Test plugin: has no shutdown method at all."""


class QuietPlugin:
    """shutdown_plugins skips a plugin without a shutdown method."""

    def __init__(self, base):
        self.base = base
'''

ANGRY_PLUGIN = '''"""Test plugin: its shutdown raises, which must be contained."""


class AngryPlugin:
    """Plugin whose shutdown method fails."""

    def __init__(self, base):
        self.base = base

    def shutdown(self):
        raise RuntimeError("shutdown exploded")
'''

NOT_A_PLUGIN = '''"""Not a plugin: the filename does not end in _plugin.py, so discovery ignores it."""

VALUE = 1
'''

MARKERFAIL_PLUGIN = '''"""Test plugin: the marker-marked class fails to initialise."""


class Marker:
    """PREDBAT_PLUGIN is true but its __init__ raises, so discovery contains the failure."""

    PREDBAT_PLUGIN = True

    def __init__(self, base):
        raise RuntimeError("marker init exploded")
'''

FUNCFAIL_PLUGIN = '''"""Test plugin: the initialise_plugin function raises."""


def initialize_plugin(base):
    """The factory raises, which discovery must contain."""
    raise RuntimeError("factory exploded")
'''


def _test_init_state(my_predbat):
    """PluginSystem starts with no plugins and the four lifecycle hook lists."""
    base = _FakeBase()
    ps = PluginSystem(base)
    if ps.plugins != {}:
        print("ERROR: plugins should start empty, got {}".format(ps.plugins))
        return True
    if set(ps.hooks) != {"on_init", "on_update", "on_shutdown", "on_web_start", "adjust_io_slots", "adjust_session_rates"}:
        print("ERROR: unexpected default hooks {}".format(ps.hooks))
        return True
    if any(ps.hooks[name] for name in ps.hooks):
        print("ERROR: default hooks should hold no callbacks")
        return True
    if ps.log is not base.log and ps.log != base.log:
        print("ERROR: the plugin system should log through the base")
        return True
    return False


def _test_register_hook(my_predbat):
    """register_hook appends to a known hook and creates an unknown one, logging each."""
    base = _FakeBase()
    ps = PluginSystem(base)

    def named_callback():
        """A named callback, so the registration log can name it."""

    ps.register_hook("on_update", named_callback)
    ps.register_hook("on_custom", named_callback)
    if ps.hooks["on_update"] != [named_callback]:
        print("ERROR: the callback was not registered on the known hook, got {}".format(ps.hooks["on_update"]))
        return True
    if ps.hooks.get("on_custom") != [named_callback]:
        print("ERROR: an unknown hook should get its own list, got {}".format(ps.hooks.get("on_custom")))
        return True
    if not any("Registered hook: on_update -> named_callback" in message for message in base.log_messages):
        print("ERROR: expected a registration log line, got {}".format(base.log_messages))
        return True
    return False


def _test_call_hooks(my_predbat):
    """call_hooks dispatches args/kwargs to every callback, contains a raising one, and ignores unknown hooks."""
    base = _FakeBase()
    ps = PluginSystem(base)
    received = []

    def good(first, second=None):
        """Records what it was called with."""
        received.append((first, second))

    def bad(first, second=None):
        """Always raises, to exercise the containment."""
        raise RuntimeError("hook exploded")

    ps.register_hook("on_update", good)
    ps.register_hook("on_update", bad)
    ps.call_hooks("on_update", 1, second=2)
    if received != [(1, 2)]:
        print("ERROR: the good callback should have received (1, 2), got {}".format(received))
        return True
    errors = [message for message in base.log_messages if "Error calling hook on_update callback bad" in message]
    if len(errors) != 1:
        print("ERROR: the raising callback should be contained and logged once, got {}".format(base.log_messages))
        return True
    ps.call_hooks("on_never_registered")
    if received != [(1, 2)]:
        print("ERROR: an unknown hook should call nothing, got {}".format(received))
        return True
    return False


def _test_discover_strategies(my_predbat):
    """discover_plugins loads every _plugin.py file by its preferred strategy and ignores other files."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("discover_strategies") as plugin_dir:
        _write(plugin_dir, "namebased_plugin.py", NAMEBASED_PLUGIN)
        _write(plugin_dir, "attribute_plugin.py", ATTRIBUTE_PLUGIN)
        _write(plugin_dir, "function_plugin.py", FUNCTION_PLUGIN)
        _write(plugin_dir, "notes.py", NOT_A_PLUGIN)
        ps.discover_plugins([plugin_dir])
    errors = []
    if set(ps.plugins) != {"namebased_plugin", "attribute_plugin", "function_plugin"}:
        errors.append("expected the three plugins to load, got {}".format(sorted(ps.plugins)))
    if set(ps.list_plugins()) != {"namebased_plugin", "attribute_plugin", "function_plugin"}:
        errors.append("list_plugins() should name the loaded plugins, got {}".format(ps.list_plugins()))
    if ps.get_plugin("namebased_plugin") is None or type(ps.get_plugin("namebased_plugin")).__name__ != "NameBasedPlugin":
        errors.append("get_plugin() should return the name-based plugin")
    if ps.get_plugin("attribute_plugin") is None or type(ps.get_plugin("attribute_plugin")).__name__ != "Widget":
        errors.append("get_plugin() should return the attribute-marked plugin")
    if ps.get_plugin("function_plugin") is None or type(ps.get_plugin("function_plugin")).__name__ != "FunctionProvided":
        errors.append("get_plugin() should return the function-provided plugin")
    if ps.get_plugin("notes") is not None:
        errors.append("a file that is not a *_plugin.py must not load")
    # The name-based plugin's register_hooks ran during discovery, so its hook fires
    ps.call_hooks("on_update")
    if not any("NameBasedPlugin on_update" in message for message in base.log_messages):
        errors.append("the plugin's registered hook should fire, got {}".format(base.log_messages))
    # Each strategy logged its own discovery line
    for expected in [
        "Initialising plugin class (name-based): NameBasedPlugin",
        "Initialising plugin class (attribute-based): Widget",
        "Calling initialise_plugin function in function_plugin",
        "Successfully loaded plugin: namebased_plugin",
        "Successfully loaded plugin: attribute_plugin",
        "Successfully loaded plugin: function_plugin",
        "Plugin discovery complete. Loaded 3 plugins.",
    ]:
        if not any(expected in message for message in base.log_messages):
            errors.append("expected {!r} in the log, got {}".format(expected, base.log_messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


ORDER_PLUGIN = """
class OrderPlugin:
    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        plugin_system.register_hook("adjust_io_slots", lambda slots, car_n=None: slots + [__name__])
"""


def _test_discover_order(my_predbat):
    """discover_plugins loads plugins by file name, whatever order the directory lists them in, so chained hooks run in that order."""
    from unittest import mock

    import plugin_system as plugin_system_module

    base = _FakeBase()
    ps = PluginSystem(base)
    names = ["20_reads_plugin.py", "notes.py", "10_adds_plugin.py", "15_middle_plugin.py"]
    with _persistent_plugin_dir("discover_order") as plugin_dir:
        for name in names:
            _write(plugin_dir, name, ORDER_PLUGIN)
        with mock.patch.object(plugin_system_module.os, "listdir", return_value=list(names)):
            ps.discover_plugins([plugin_dir])
    errors = []
    if list(ps.plugins) != ["10_adds_plugin", "15_middle_plugin", "20_reads_plugin"]:
        errors.append("plugins should load in file name order, got {}".format(list(ps.plugins)))
    result = ps.chain_hooks("adjust_io_slots", [], car_n=0)
    if result != ["10_adds_plugin", "15_middle_plugin", "20_reads_plugin"]:
        errors.append("chained hooks should run in file name order, got {}".format(result))
    for error in errors:
        print("ERROR: {}".format(error))
    return bool(errors)


def _test_discover_log_lines(my_predbat):
    """The discovery scan logs each directory it scans and the plugins it loaded."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("discover_log_lines") as plugin_dir:
        _write(plugin_dir, "namebased_plugin.py", NAMEBASED_PLUGIN)
        ps.discover_plugins([plugin_dir])
    errors = []
    for expected in ["Scanning for plugins in:", "Successfully loaded plugin: namebased_plugin", "Plugin discovery complete. Loaded 1 plugins."]:
        if not any(expected in message for message in base.log_messages):
            errors.append("expected {!r} in the log, got {}".format(expected, base.log_messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_discover_broken_plugin(my_predbat):
    """A plugin whose module raises on import is contained by discovery."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("discover_broken_plugin") as plugin_dir:
        _write(plugin_dir, "broken_plugin.py", BROKEN_PLUGIN)
        ps.discover_plugins([plugin_dir])
    errors = []
    if ps.plugins != {}:
        errors.append("a broken plugin must not load, got {}".format(ps.plugins))
    if not any("Failed to load plugin broken_plugin: plugin import exploded" in message for message in base.log_messages):
        errors.append("expected a load-failure log, got {}".format(base.log_messages))
    if not any("Plugin discovery complete. Loaded 0 plugins." in message for message in base.log_messages):
        errors.append("expected the discovery summary, got {}".format(base.log_messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_discover_init_failure(my_predbat):
    """A plugin class that raises in __init__ is logged and skipped; nothing is loaded."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("discover_init_failure") as plugin_dir:
        _write(plugin_dir, "initfail_plugin.py", INITFAIL_PLUGIN)
        ps.discover_plugins([plugin_dir])
    errors = []
    if ps.plugins != {}:
        errors.append("a plugin that fails to initialise must not load, got {}".format(ps.plugins))
    if not any("Failed to initialise plugin class InitFailPlugin: init exploded" in message for message in base.log_messages):
        errors.append("expected an init-failure log, got {}".format(base.log_messages))
    if not any("No plugin class or initialisation function found in initfail_plugin" in message for message in base.log_messages):
        errors.append("expected the not-found log, got {}".format(base.log_messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_discover_second_stage_failures(my_predbat):
    """Failures in the later discovery strategies are contained the same way: a marker-marked class
    that raises in __init__, and an initialise_plugin function that raises."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("discover_second_stage_failures") as plugin_dir:
        _write(plugin_dir, "markerfail_plugin.py", MARKERFAIL_PLUGIN)
        _write(plugin_dir, "funcfail_plugin.py", FUNCFAIL_PLUGIN)
        ps.discover_plugins([plugin_dir])
    errors = []
    if ps.plugins != {}:
        errors.append("neither failing plugin should load, got {}".format(ps.plugins))
    if not any("Failed to initialise plugin class Marker: marker init exploded" in message for message in base.log_messages):
        errors.append("expected an attribute-strategy failure log, got {}".format(base.log_messages))
    if not any("Failed to call initialise_plugin in funcfail_plugin: factory exploded" in message for message in base.log_messages):
        errors.append("expected a factory failure log, got {}".format(base.log_messages))
    if sum(1 for message in base.log_messages if "No plugin class or initialisation function found" in message) != 2:
        errors.append("both plugins should log the not-found line, got {}".format(base.log_messages))
    # The discovery count tallies files whose module imported without raising, not instances loaded:
    # both failures are contained inside load_plugin(), so the summary counts two processed files
    if not any("Plugin discovery complete. Loaded 2 plugins." in message for message in base.log_messages):
        errors.append("expected the discovery summary, got {}".format(base.log_messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_discover_missing_dir(my_predbat):
    """A plugin directory that doesn't exist is skipped without error."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("discover_missing_dir") as temp_dir:
        ps.discover_plugins([os.path.join(temp_dir, "no_such_dir")])
    errors = []
    if ps.plugins != {}:
        errors.append("nothing should load from a missing directory, got {}".format(ps.plugins))
    if any("Scanning for plugins in:" in message for message in base.log_messages):
        errors.append("a missing directory should not be scanned, got {}".format(base.log_messages))
    if not any("Plugin discovery complete. Loaded 0 plugins." in message for message in base.log_messages):
        errors.append("expected the discovery summary, got {}".format(base.log_messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_discover_default_dirs(my_predbat):
    """discover_plugins() with no arguments scans the default locations without error."""
    base = _FakeBase()
    ps = PluginSystem(base)
    ps.discover_plugins()
    if not any("Plugin discovery complete" in message for message in base.log_messages):
        print("ERROR: expected a discovery summary, got {}".format(base.log_messages))
        return True
    return False


def _test_load_plugin_missing_file(my_predbat):
    """load_plugin for a file that doesn't exist returns without loading anything."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("load_plugin_missing_file") as plugin_dir:
        result = ps.load_plugin(plugin_dir, "no_such_plugin")
    errors = []
    if result is not None:
        errors.append("load_plugin() should return nothing for a missing file, got {}".format(result))
    if ps.plugins != {}:
        errors.append("nothing should load, got {}".format(ps.plugins))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_load_plugin_hook_failure(my_predbat):
    """A plugin whose register_hooks raises is still loaded; the failure is contained."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("load_plugin_hook_failure") as plugin_dir:
        _write(plugin_dir, "hookfail_plugin.py", HOOKFAIL_PLUGIN)
        ps.load_plugin(plugin_dir, "hookfail_plugin")
    errors = []
    if set(ps.plugins) != {"hookfail_plugin"}:
        errors.append("the plugin should still be loaded, got {}".format(ps.plugins))
    if not any("Failed to register hooks for plugin hookfail_plugin: hook registration exploded" in message for message in base.log_messages):
        errors.append("expected a hook-registration failure log, got {}".format(base.log_messages))
    if not any("Successfully loaded plugin: hookfail_plugin" in message for message in base.log_messages):
        errors.append("expected the success log, got {}".format(base.log_messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_shutdown_plugins(my_predbat):
    """shutdown_plugins fires the on_shutdown hooks first, then each plugin's shutdown, containing failures."""
    base = _FakeBase()
    ps = PluginSystem(base)
    with _persistent_plugin_dir("shutdown_plugins") as plugin_dir:
        _write(plugin_dir, "goodbye_plugin.py", GOODBYE_PLUGIN)
        _write(plugin_dir, "quiet_plugin.py", QUIET_PLUGIN)
        _write(plugin_dir, "angry_plugin.py", ANGRY_PLUGIN)
        ps.discover_plugins([plugin_dir])
        if set(ps.plugins) != {"goodbye_plugin", "quiet_plugin", "angry_plugin"}:
            print("ERROR: expected three plugins loaded, got {}".format(sorted(ps.plugins)))
            return True
        ps.shutdown_plugins()
    messages = base.log_messages
    errors = []
    if not any("GoodbyePlugin on_shutdown hook" in message for message in messages):
        errors.append("the on_shutdown hook should fire, got {}".format(messages))
    if not any("GoodbyePlugin shutdown" in message for message in messages):
        errors.append("the plugin's shutdown should run, got {}".format(messages))
    hook_order = [index for index, message in enumerate(messages) if "GoodbyePlugin on_shutdown hook" in message]
    shutdown_order = [index for index, message in enumerate(messages) if "GoodbyePlugin shutdown" in message]
    if hook_order and shutdown_order and hook_order[0] > shutdown_order[0]:
        errors.append("the on_shutdown hook should fire before the plugin shutdown, got {}".format(messages))
    if not any("Shutdown plugin: goodbye_plugin" in message for message in messages):
        errors.append("expected a shutdown log for goodbye_plugin, got {}".format(messages))
    if not any("Error shutting down plugin angry_plugin: shutdown exploded" in message for message in messages):
        errors.append("expected a contained shutdown error, got {}".format(messages))
    if any("Shutdown plugin: quiet_plugin" in message or "Error shutting down plugin quiet_plugin" in message for message in messages):
        errors.append("a plugin without a shutdown method should be skipped silently, got {}".format(messages))
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_predbat_plugin_base(my_predbat):
    """The optional base class initialises, and its no-op hooks don't raise."""
    base = _FakeBase()
    plugin = PredBatPlugin(base)
    errors = []
    if plugin.base is not base:
        errors.append("the base should be kept")
    if plugin.log != base.log:
        errors.append("the logger should be the base's")
    if not PredBatPlugin.PREDBAT_PLUGIN:
        errors.append("the marker attribute should be true")
    ps = PluginSystem(base)
    plugin.register_hooks(ps)
    if any(ps.hooks[name] for name in ps.hooks):
        errors.append("the base class registers no hooks, got {}".format(ps.hooks))
    if plugin.shutdown() is not None:
        errors.append("the base class shutdown should do nothing")
    if errors:
        for error in errors:
            print("ERROR: {}".format(error))
        return True
    return False


def _test_chain_hooks(my_predbat):
    """chain_hooks passes the value through each callback in order, keeps it on None or a raise, and returns it for an unknown hook."""
    base = _FakeBase()
    ps = PluginSystem(base)
    seen = []

    def add_one(value, step=None):
        """Appends one item and records the context."""
        seen.append(step)
        return value + [1]

    def keep(value, step=None):
        """Leaves the value as it is."""
        return None

    def bad(value, step=None):
        """Always raises, to exercise the containment."""
        raise RuntimeError("hook exploded")

    def add_two(value, step=None):
        """Appends a second item, after the first callback's."""
        return value + [2]

    for callback in (add_one, keep, bad, add_two):
        ps.register_hook("adjust_io_slots", callback)
    result = ps.chain_hooks("adjust_io_slots", [0], step="x")
    if result != [0, 1, 2] or seen != ["x"]:
        print("ERROR: chain_hooks should give [0, 1, 2] with the context passed, got {} and {}".format(result, seen))
        return True
    errors = [message for message in base.log_messages if "Error calling hook adjust_io_slots callback bad" in message]
    if len(errors) != 1:
        print("ERROR: the raising callback should be contained and logged once, got {}".format(base.log_messages))
        return True
    if ps.chain_hooks("on_never_registered", "same") != "same":
        print("ERROR: an unknown hook should return the value given")
        return True
    return False


def _dispatch(my_predbat, start_minute, end_minute):
    """A raw Octopus dispatch covering start_minute to end_minute past midnight."""
    start = my_predbat.midnight_utc + timedelta(minutes=start_minute)
    end = my_predbat.midnight_utc + timedelta(minutes=end_minute)
    return {"start": start.strftime(TIME_FORMAT), "end": end.strftime(TIME_FORMAT), "charge_in_kwh": 2.0, "source": "smart-charge", "location": "AT_HOME"}


def _test_adjust_io_slots(my_predbat):
    """adjust_io_slots replaces a car's dispatches with the plugins' result, ignores an invalid one, and the added dispatch is priced as a slot."""
    if my_predbat is None:
        return False
    saved = {name: getattr(my_predbat, name, None) for name in ("plugin_system", "octopus_slots", "num_cars", "forecast_minutes", "rate_min_base", "rate_max_base", "dynamic_load_car_effective")}
    saved_args = {name: my_predbat.args.get(name, None) for name in ("octopus_slot_low_rate", "octopus_slot_max")}
    failed = False
    try:
        my_predbat.num_cars = 1
        official = _dispatch(my_predbat, 13 * 60, 14 * 60)
        added = _dispatch(my_predbat, 17 * 60, 18 * 60)

        my_predbat.plugin_system = None
        my_predbat.octopus_slots = [[dict(official)]]
        my_predbat.adjust_io_slots([0])
        if my_predbat.octopus_slots != [[official]]:
            print("ERROR: with no plugin system the dispatches should be unchanged, got {}".format(my_predbat.octopus_slots))
            failed = True

        plugin_system = PluginSystem(my_predbat)
        received = []

        def add_window(slots, car_n=None):
            """Records what it was given and adds a dispatch."""
            received.append((car_n, list(slots)))
            return slots + [dict(added)]

        plugin_system.register_hook("adjust_io_slots", add_window)
        my_predbat.plugin_system = plugin_system
        my_predbat.adjust_io_slots([0])
        if received != [(0, [official])]:
            print("ERROR: the plugin should be given car 0's dispatches, got {}".format(received))
            failed = True
        if my_predbat.octopus_slots != [[official, added]]:
            print("ERROR: the plugin's dispatch should follow Octopus's, got {}".format(my_predbat.octopus_slots))
            failed = True

        my_predbat.octopus_slots = [[dict(official)]]
        if my_predbat.adjust_io_slots([]) != [] or my_predbat.octopus_slots != [[official]]:
            print("ERROR: a car not asked for should be left alone, got {}".format(my_predbat.octopus_slots))
            failed = True

        plugin_system.hooks["adjust_io_slots"] = [lambda slots, car_n=None: [{"start": "not a time", "end": "later"}]]
        my_predbat.adjust_io_slots([0])
        if my_predbat.octopus_slots != [[official]]:
            print("ERROR: an undecodable result should be ignored, got {}".format(my_predbat.octopus_slots))
            failed = True

        plugin_system.hooks["adjust_io_slots"] = [add_window]
        my_predbat.adjust_io_slots([0])
        my_predbat.forecast_minutes = 2 * 24 * 60
        my_predbat.args["octopus_slot_low_rate"] = True
        my_predbat.args["octopus_slot_max"] = 48
        my_predbat.rate_min_base = 4.0
        my_predbat.rate_max_base = 30.0
        my_predbat.dynamic_load_car_effective = {}
        rates = my_predbat.rate_add_io_slots(0, {minute: 30.0 for minute in range(2 * 24 * 60)}, my_predbat.octopus_slots[0])
        if rates[17 * 60] != 4.0 or rates[17 * 60 + 59] != 4.0 or rates[18 * 60] != 30.0:
            print("ERROR: the added dispatch should be priced at the slot rate, got {} {} {}".format(rates[17 * 60], rates[17 * 60 + 59], rates[18 * 60]))
            failed = True
    finally:
        for name, value in saved.items():
            setattr(my_predbat, name, value)
        for name, value in saved_args.items():
            if value is None:
                my_predbat.args.pop(name, None)
            else:
                my_predbat.args[name] = value
    return failed


def _test_adjust_io_slots_unwired(my_predbat):
    """A car with no dispatch sensor gets a plugin's dispatches as its charging slots and cheap rate, unless off."""
    if my_predbat is None:
        return False
    import copy

    from tests.test_car_charging_now import STATE_FIELDS, _car

    fields = STATE_FIELDS + ("plugin_system", "car_plugin_slot_cars", "car_charging_plan_enable", "car_planned_by_predbat", "octopus_slots_trusted", "octopus_intelligent_trust_slots")
    saved = {name: copy.deepcopy(getattr(my_predbat, name, None)) for name in fields}
    saved_slot = my_predbat.args.pop("octopus_intelligent_slot", None)
    failed = False
    try:
        added = _dispatch(my_predbat, 17 * 60, 18 * 60)
        received = []

        def add_window(slots, car_n=None):
            """Records what it was given and adds a dispatch."""
            received.append((car_n, list(slots)))
            return slots + [dict(added)]

        def prepare(intelligent_charging):
            _car(my_predbat, False)
            my_predbat.minutes_now = 12 * 60
            my_predbat.octopus_intelligent_charging = intelligent_charging
            my_predbat.octopus_slots = [[]]
            my_predbat.car_charging_manual_soc = [False]
            my_predbat.car_charging_battery_size = [100.0]
            my_predbat.car_charging_plan_enable = [False]
            my_predbat.dispatch_timeline_pending = []
            plugin_system = PluginSystem(my_predbat)
            plugin_system.register_hook("adjust_io_slots", add_window)
            my_predbat.plugin_system = plugin_system

        prepare(True)
        my_predbat.fetch_sensor_data_cars(save=False)
        if received != [(0, [])]:
            print("ERROR: the plugin should be given the unwired car's empty dispatches, got {}".format(received))
            failed = True
        if my_predbat.octopus_slots != [[added]]:
            print("ERROR: the unwired car should keep the plugin's dispatch, got {}".format(my_predbat.octopus_slots))
            failed = True
        slots = my_predbat.car_charging_slots[0]
        if not slots or slots[0]["start"] != 17 * 60 or my_predbat.car_plugin_slot_cars != {0} or not my_predbat.car_charging_planned[0]:
            print("ERROR: the plugin's dispatch should be the car's charging slot, got {} {}".format(slots, my_predbat.car_plugin_slot_cars))
            failed = True
        my_predbat.fetch_sensor_data_car_planning()
        if my_predbat.car_charging_slots[0] != slots or 0 in my_predbat.car_planned_by_predbat:
            print("ERROR: car planning should keep the plugin's slot for a car with car_charging_plan_enable off, got {}".format(my_predbat.car_charging_slots[0]))
            failed = True

        # With octopus_intelligent_trust_slots off the dispatch isn't trusted before the car charges in it, unless marked
        my_predbat.octopus_intelligent_trust_slots = False
        my_predbat.octopus_slots_trusted = {}
        if my_predbat.dynamic_load_car_trusted_by_default(0):
            print("ERROR: an unmarked plugin dispatch shouldn't be trusted with octopus_intelligent_trust_slots off")
            failed = True
        added["trusted"] = True
        prepare(True)
        my_predbat.octopus_slots_trusted = {}
        my_predbat.fetch_sensor_data_cars(save=False)
        my_predbat.octopus_intelligent_trust_slots = False
        if my_predbat.octopus_slots_trusted.get(0) != [(17 * 60, 18 * 60)] or not my_predbat.dynamic_load_car_trusted_by_default(0):
            print("ERROR: a dispatch the plugin marked trusted should be trusted, got {}".format(my_predbat.octopus_slots_trusted))
            failed = True
        my_predbat.minutes_now = 18 * 60
        if my_predbat.dynamic_load_car_trusted_by_default(0):
            print("ERROR: a trusted dispatch that has ended shouldn't keep the car trusted")
            failed = True
        del added["trusted"]

        received.clear()
        prepare(False)
        my_predbat.fetch_sensor_data_cars(save=False)
        if received or my_predbat.octopus_slots != [[]] or my_predbat.car_charging_slots != [[]] or my_predbat.car_plugin_slot_cars:
            print("ERROR: with octopus_intelligent_charging off the plugin shouldn't be asked, got {} {}".format(received, my_predbat.octopus_slots))
            failed = True
    finally:
        for name, value in saved.items():
            setattr(my_predbat, name, value)
        if saved_slot is not None:
            my_predbat.args["octopus_intelligent_slot"] = saved_slot
    return failed


def _test_plugin_dirs_config(my_predbat):
    """default_plugin_dirs() adds plugin_dirs from apps.yaml and PREDBAT_PLUGIN_DIRS, and discovery loads a plugin from one."""
    failed = False
    saved_env = os.environ.pop("PREDBAT_PLUGIN_DIRS", None)
    try:
        base = _FakeBase()
        ps = PluginSystem(base)
        defaults = ps.default_plugin_dirs()
        if len(defaults) != 3:
            print("ERROR: with no plugin_dirs there should be the 3 built-in directories, got {}".format(defaults))
            failed = True

        base.args = {"plugin_dirs": "/one"}
        if ps.default_plugin_dirs() != defaults + ["/one"]:
            print("ERROR: a single plugin_dirs path should be added, got {}".format(ps.default_plugin_dirs()))
            failed = True

        base.args = {"plugin_dirs": ["/one", "", 7, "/two"]}
        os.environ["PREDBAT_PLUGIN_DIRS"] = os.pathsep.join(["/three", "", "/four"])
        if ps.default_plugin_dirs() != defaults + ["/one", "/two", "/three", "/four"]:
            print("ERROR: plugin_dirs entries then PREDBAT_PLUGIN_DIRS should be added, skipping empty and non-string ones, got {}".format(ps.default_plugin_dirs()))
            failed = True
        os.environ.pop("PREDBAT_PLUGIN_DIRS", None)

        base.args = {"plugin_dirs": {"not": "a path"}}
        if ps.default_plugin_dirs() != defaults or not any("plugin_dirs in apps.yaml must be a path" in message for message in base.log_messages):
            print("ERROR: an invalid plugin_dirs should be ignored with a warning, got {} and {}".format(ps.default_plugin_dirs(), base.log_messages))
            failed = True

        with _persistent_plugin_dir("configured_dir") as directory:
            _write(directory, "configured_dir_plugin.py", "class ConfiguredDirPlugin:\n    def __init__(self, base):\n        self.base = base\n")
            base = _FakeBase()
            base.args = {"plugin_dirs": [directory]}
            ps = PluginSystem(base)
            ps.discover_plugins()
            if "configured_dir_plugin" not in ps.plugins:
                print("ERROR: a plugin in a plugin_dirs directory should be loaded, got {}".format(list(ps.plugins)))
                failed = True
    finally:
        os.environ.pop("PREDBAT_PLUGIN_DIRS", None)
        if saved_env is not None:
            os.environ["PREDBAT_PLUGIN_DIRS"] = saved_env
    return failed


def _test_watch_state(my_predbat):
    """watch_state callbacks get changes of their entities on another thread, in order, survive an error, and stop at shutdown."""
    import threading

    import plugin_system as plugin_system_module

    failed = False
    base = _FakeBase()
    ps = PluginSystem(base)
    calls = []

    def car_changed(entity_id, old_state, new_state):
        """Record the change and the thread it ran on."""
        calls.append((entity_id, old_state, new_state, threading.current_thread().name))

    def broken(entity_id, old_state, new_state):
        """Always raise."""
        raise ValueError("broken watch")

    ps.notify_state_change("binary_sensor.car", None, {"state": "on"})
    if ps.state_thread is not None:
        print("ERROR: no thread should start before anything is watched")
        failed = True

    ps.watch_state("binary_sensor.Car", car_changed)
    ps.watch_state(["binary_sensor.car", "sensor.other"], broken)
    ps.notify_state_change("binary_sensor.car", {"state": "off"}, {"state": "on"})
    ps.notify_state_change("sensor.unwatched", None, {"state": "1"})
    ps.notify_state_change("binary_sensor.car", {"state": "on"}, {"state": "off"})
    ps.notify_state_change(None, None, None)
    ps.state_queue.join()
    expected = [("binary_sensor.car", {"state": "off"}, {"state": "on"}), ("binary_sensor.car", {"state": "on"}, {"state": "off"})]
    if [call[:3] for call in calls] != expected:
        print("ERROR: expected the two car changes in order, got {}".format(calls))
        failed = True
    if any(call[3] != "predbat-plugin-state" for call in calls):
        print("ERROR: callbacks should run on the predbat-plugin-state thread, got {}".format([call[3] for call in calls]))
        failed = True
    if sum("Error calling state watch broken for binary_sensor.car" in message for message in base.log_messages) != 2:
        print("ERROR: each failed call of the broken callback should be logged, got {}".format(base.log_messages))
        failed = True
    if not any("Watching state: binary_sensor.car, sensor.other -> broken" in message for message in base.log_messages):
        print("ERROR: watch_state should log what it watches, got {}".format(base.log_messages))
        failed = True

    thread = ps.state_thread
    ps.shutdown_plugins()
    thread.join(timeout=5)
    if thread.is_alive() or ps.state_thread is not None:
        print("ERROR: shutdown_plugins should stop the state thread")
        failed = True

    # A full queue drops the change with a warning instead of blocking Home Assistant's connection
    saved_size = plugin_system_module.STATE_QUEUE_SIZE
    release = threading.Event()
    try:
        plugin_system_module.STATE_QUEUE_SIZE = 1
        base = _FakeBase()
        ps = PluginSystem(base)

        def slow(entity_id, old_state, new_state):
            """Wait until released."""
            release.wait(5)

        ps.watch_state("sensor.busy", slow)
        ps.notify_state_change("sensor.busy", None, {"state": "1"})
        for _ in range(100):
            if ps.state_queue.unfinished_tasks == 1 and ps.state_queue.qsize() == 0:
                break
            threading.Event().wait(0.01)
        ps.notify_state_change("sensor.busy", None, {"state": "2"})
        ps.notify_state_change("sensor.busy", None, {"state": "3"})
        if not any("dropped sensor.busy for slow" in message for message in base.log_messages):
            print("ERROR: a change beyond the queue size should be dropped with a warning, got {}".format(base.log_messages))
            failed = True
    finally:
        plugin_system_module.STATE_QUEUE_SIZE = saved_size
        release.set()
        ps.shutdown_plugins()

    # Predbat passes every state change it hears about to the plugin system
    if my_predbat is not None:
        from tests.test_infra import run_async

        saved = getattr(my_predbat, "plugin_system", None)
        try:
            base = _FakeBase()
            my_predbat.plugin_system = PluginSystem(base)
            calls.clear()
            my_predbat.plugin_system.watch_state("binary_sensor.car", car_changed)
            run_async(my_predbat.trigger_watch_list("binary_sensor.car", None, {"state": "off"}, {"state": "on"}))
            my_predbat.plugin_system.state_queue.join()
            if [call[:3] for call in calls] != [("binary_sensor.car", {"state": "off"}, {"state": "on"})]:
                print("ERROR: trigger_watch_list should pass the change to watch_state callbacks, got {}".format(calls))
                failed = True
            my_predbat.plugin_system.shutdown_plugins()
        finally:
            my_predbat.plugin_system = saved
    return failed


def _test_adjust_session_rates(my_predbat):
    """adjust_session_rates passes the rates through the plugins, tags changed minutes as sessions, ignores an invalid result, and runs in fetch."""
    if my_predbat is None:
        return False
    saved_plugin_system = getattr(my_predbat, "plugin_system", None)
    failed = False
    try:
        rates = {minute: 20.0 for minute in range(0, 24 * 60)}
        replicate = {}

        my_predbat.plugin_system = None
        if my_predbat.adjust_session_rates(rates, False, replicate) is not rates:
            print("ERROR: without plugins the rates should come back as they are")
            failed = True

        calls = []

        def free_hour(rates, export, save):
            """Pay 30p/kWh for import from 13:00 to 14:00."""
            calls.append((export, save))
            if export:
                return None
            for minute in range(13 * 60, 14 * 60):
                rates[minute] -= 30
            return rates

        my_predbat.plugin_system = PluginSystem(my_predbat)
        my_predbat.plugin_system.register_hook("adjust_session_rates", free_hour)
        adjusted = my_predbat.adjust_session_rates(rates, False, replicate, save=False)
        if adjusted[13 * 60] != -10.0 or adjusted[12 * 60] != 20.0 or rates[13 * 60] != 20.0:
            print("ERROR: the hook should change 13:00 to 14:00 on a copy, got {} {} and original {}".format(adjusted[13 * 60], adjusted[12 * 60], rates[13 * 60]))
            failed = True
        if sorted(replicate) != list(range(13 * 60, 14 * 60)) or set(replicate.values()) != {"saving"}:
            print("ERROR: changed minutes should be tagged as session minutes, got {} minutes {}".format(len(replicate), set(replicate.values())))
            failed = True
        if calls != [(False, False)]:
            print("ERROR: the hook should get export and save, got {}".format(calls))
            failed = True
        export_rates = {minute: 15.0 for minute in range(0, 60)}
        if my_predbat.adjust_session_rates(export_rates, True, {}) != export_rates:
            print("ERROR: None from the hook should leave the export rates as they are")
            failed = True

        for bad, label in (([1, 2], "a list"), ({0: 1.0}, "missing minutes"), ({**rates, 0: "free"}, "a non-numeric rate")):
            my_predbat.plugin_system = PluginSystem(my_predbat)
            my_predbat.plugin_system.register_hook("adjust_session_rates", lambda rates, export, save, bad=bad: bad)
            if my_predbat.adjust_session_rates(rates, False, {}) is not rates:
                print("ERROR: {} should be ignored".format(label))
                failed = True
    finally:
        my_predbat.plugin_system = saved_plugin_system
    return failed


_SUBTESTS = [
    ("init_state", _test_init_state),
    ("register_hook", _test_register_hook),
    ("call_hooks", _test_call_hooks),
    ("chain_hooks", _test_chain_hooks),
    ("watch_state", _test_watch_state),
    ("discover_order", _test_discover_order),
    ("adjust_io_slots", _test_adjust_io_slots),
    ("adjust_session_rates", _test_adjust_session_rates),
    ("adjust_io_slots_unwired", _test_adjust_io_slots_unwired),
    ("discover_strategies", _test_discover_strategies),
    ("discover_log_lines", _test_discover_log_lines),
    ("discover_broken_plugin", _test_discover_broken_plugin),
    ("discover_init_failure", _test_discover_init_failure),
    ("discover_second_stage_failures", _test_discover_second_stage_failures),
    ("discover_missing_dir", _test_discover_missing_dir),
    ("discover_default_dirs", _test_discover_default_dirs),
    ("plugin_dirs_config", _test_plugin_dirs_config),
    ("load_plugin_missing_file", _test_load_plugin_missing_file),
    ("load_plugin_hook_failure", _test_load_plugin_hook_failure),
    ("shutdown_plugins", _test_shutdown_plugins),
    ("predbat_plugin_base", _test_predbat_plugin_base),
]


def test_plugin_system(my_predbat=None):
    """Run all plugin system tests."""
    print("**** Running plugin system tests ****")
    failed = False
    for name, fn in _SUBTESTS:
        result = fn(my_predbat)
        if result:
            print("  FAIL: {}".format(name))
            failed = True
        else:
            print("  PASS: {}".format(name))
    return failed
