# Plugins

Plugins let you add your own code to Predbat - for example to collect custom metrics, add extra web pages or connect another service - without changing Predbat itself.
Predbat ships no plugins of its own. A plugin that fails to load is logged and skipped; a hook that raises an error is logged and called again next time.
Hooks run on Predbat's own update thread (or, for `on_web_start`, while the web server starts), so keep them quick: a slow hook delays Predbat.

## Writing a plugin

A plugin is a Python file whose name ends in `_plugin.py`. Predbat loads them in file name order within each place, so a prefix such as `10_` sets the order their hooks run in. At start-up Predbat looks for these files in three places:

- the directory that holds Predbat's own `.py` files
- a `plugins` directory inside it
- a `plugins` directory next to it (`../plugins`)

You can add more directories with `plugin_dirs` in `apps.yaml`, a path or a list of paths, or the `PREDBAT_PLUGIN_DIRS` environment variable (paths separated by `:`). They are searched after the three above. For example, to keep your plugins with your Home Assistant configuration, which the Predbat app can read at `/homeassistant`:

```yaml
  plugin_dirs:
    - /homeassistant/predbat/plugins
```

Plugins are only loaded when Predbat starts, so restart Predbat after adding or changing one.

In each file Predbat uses the first of these that it finds, checking classes in alphabetical order of name, including classes the file imports:

1. a class whose name ends in `Plugin`
2. a class with the attribute `PREDBAT_PLUGIN = True`
3. a function `initialize_plugin(base)` that returns the plugin object

A class is created with Predbat's main object as its only argument (`base` below).
You can subclass the optional `PredBatPlugin` base class in `plugin_system.py`. If you do, import the module (`import plugin_system`, then `class ExamplePlugin(plugin_system.PredBatPlugin)`) rather than the class itself: an imported `PredBatPlugin` also ends in `Plugin` and can be picked instead of your own class.

## Lifecycle hooks

Predbat only calls a plugin through the hooks it registers. Give the plugin a `register_hooks(plugin_system)` method, which Predbat calls straight after loading it, and register a callback for each hook you want with `plugin_system.register_hook()` (`base.register_hook()` does the same):

```python
class ExamplePlugin:
    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        plugin_system.register_hook("on_web_start", self.on_web_start)
        plugin_system.register_hook("on_init", self.on_init)
        plugin_system.register_hook("on_update", self.on_update)

    def on_web_start(self):
        self.base.log("Example plugin: web server starting")

    def on_init(self):
        self.base.log("Example plugin: Predbat started")

    def on_update(self):
        self.base.log("Example plugin: update cycle finished")
```

A method with a hook's name that is not registered this way is never called. The hooks are called in this order, though not every hook runs every time:

- `on_web_start` - while the web server is starting, before it accepts requests. Register web pages and endpoints here. It is not called when the web interface is turned off (`web_enable: false`).
- `on_init` - once, early in start-up: after the core components (storage, Home Assistant, history and the web server) have started, but before Predbat reads its configuration and before the inverter, cloud and solar components start.
- `adjust_io_slots` - each update cycle, for each Octopus Intelligent car (and each car with no dispatch sensor), once Octopus's dispatches are in and before they become the car's charging slots and cheap rates. See [Adjusting Intelligent dispatches](#adjusting-intelligent-dispatches).
- `adjust_session_rates` - each update cycle, for the import rates and then the export rates, once Predbat's own saving, free and Axle sessions are in and before the rate overrides. See [Adding sessions to the rates](#adding-sessions-to-the-rates).
- `on_plan_executed` - at the end of each successful update cycle (normally every 5 minutes), whether or not the plan changed, with keyword arguments describing the plan (`charge_windows`, `charge_limits`, `export_windows`, `export_limits`, `charge_rate_w`, `discharge_rate_w`, `soc_max`, `reserve`, `best_soc_min`, `timezone`).
- `on_update` - at the end of each update cycle. Like `on_plan_executed`, it is skipped on a cycle that stops early.

To react to Home Assistant within seconds, between update cycles, see [Reacting to state changes](#reacting-to-state-changes).

`on_shutdown` and a plugin's `shutdown()` method exist in the plugin system, but Predbat does not currently call them when it stops.

## Adjusting Intelligent dispatches

A plugin can add, remove or change an Octopus Intelligent car's dispatches before Predbat uses them. Register a callback for `adjust_io_slots`. It is called with the car's dispatches, a list in the Octopus format (`start`, `end`, `charge_in_kwh`, `source`, `location`, times as `%Y-%m-%dT%H:%M:%S%z`), and `car_n`, the car's number. It returns the list to use, or `None` to leave the dispatches as they are.

```python
class ExpectedDispatchPlugin:
    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        plugin_system.register_hook("adjust_io_slots", self.adjust_io_slots)

    def adjust_io_slots(self, slots, car_n):
        # A dispatch we know is coming: 17:00 to 18:00 today
        start = self.base.midnight_utc.replace(hour=17)
        end = self.base.midnight_utc.replace(hour=18)
        return slots + [{"start": start.isoformat(), "end": end.isoformat(), "charge_in_kwh": 4.0, "source": "smart-charge", "location": "AT_HOME"}]
```

The list a callback returns goes on everywhere Octopus's own dispatches go: the car's charging slots, the cheap import rate in those half hours (with the daily cap), and the check that replans when the dispatches change. Callbacks run in the order they were registered, each given the last one's result. Plugins load in file name order, so a plugin that reads what another adds can be named to sort after it (for example `10_car_plugin.py` and `20_rates_plugin.py`). A callback that raises is logged and skipped, and a result Predbat can't read as dispatches is logged and ignored, so the car keeps the dispatches it had. The callbacks run every cycle, so keep them quick.

The callbacks are also called for a car with no dispatch sensor, with an empty list. Octopus Direct wires no sensor for a device Octopus reports as suspended (Smart Control off), so a plugin that plans the car's next charge can add it before turning Smart Control on. The dispatches it returns become the car's charging slots and cheap rates in the same way, and the car isn't planned by Predbat's own car planner, even with `car_charging_plan_enable` off. With `octopus_intelligent_charging` off they aren't called for such a car.

A dispatch a callback adds can carry `"trusted": True`. With `octopus_intelligent_trust_slots` off, Predbat doesn't believe a car's dispatches, or give them the cheap rate, until the car is seen charging in one. A trusted dispatch still to end makes the car trusted from the start, as the switch being on would, because the plugin starts that charge itself. The check is per car, so the car's other dispatches are trusted with it. A car that stays idle in a dispatch past the grace time is still cancelled.

## Adding sessions to the rates

A plugin can change the import or export rates where a session Predbat doesn't know of applies, for example free or paid electricity from another provider. Register a callback for `adjust_session_rates`. It is called with a copy of the rates, a dict from minute (counted from midnight UTC today) to rate in p/kWh, and the keyword arguments `export` (False for import, True for export) and `save` (False when the fetch is only for a test, so stay quiet). It returns the rates to use, or `None` to leave them as they are.

```python
class FreeHourPlugin:
    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        plugin_system.register_hook("adjust_session_rates", self.adjust_session_rates)

    def adjust_session_rates(self, rates, export, save):
        if export:
            return None
        # Paid 30p for each kWh imported from 13:00 to 14:00 today
        for minute in range(13 * 60, 14 * 60):
            if minute in rates:
                rates[minute] -= 30
        return rates
```

It runs after Predbat's own sessions, so a plugin sees and can change their rates, and before `rates_import_override` and `rates_export_override`, so those still have the last word. Minutes whose rate a plugin changed count as session minutes, as Predbat's own do, so the automatic rate thresholds leave them out. The result must have the same minutes as the rates given, each with a number: anything else is logged and ignored, keeping the rates as they were. Callbacks run in the order they were registered, each given the last one's result. Tariff comparisons don't run it.

## Reacting to state changes

A plugin can have a function called whenever the state of a Home Assistant entity changes, without waiting for the next update cycle. Call `plugin_system.watch_state(entity_ids, callback)` with an entity ID or a list of them, usually from `register_hooks`. The callback is called as `callback(entity_id, old_state, new_state)` with Home Assistant's state objects (`old_state` can be `None`).

```python
class CarHoldPlugin:
    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        plugin_system.watch_state("binary_sensor.car_charging", self.car_changed)

    def car_changed(self, entity_id, old_state, new_state):
        if new_state and new_state.get("state") == "on":
            self.base.call_service_wrapper("select/select_option", entity_id="select.battery_mode", option="Standby")
```

Only changes of the state itself are passed. An attribute that changes on its own, with the same state, is not. Predbat's own copy of the entity is updated before the callback is queued, so `self.base.get_state_wrapper()` gives the new state or a later one. Callbacks run one at a time, in the order the changes arrived, on a thread of their own, so they can call services without holding up Predbat's connection to Home Assistant. They can run while an update cycle is running. A callback that raises is logged, and the next change still reaches it. If callbacks fall more than 1000 changes behind, new changes are logged and dropped.

## Setting the charge rate

A plugin can set how fast the battery charges in a charge window, for stretches of time, without changing the `set_charge_low_power` setting for the rest of the plan. Call `plugin_system.set_charge_rate(source, periods)`. Each period has `start` and `end` (timezone-aware datetimes) and `rate`:

- `"full"` charges at the full rate, even with low power charging on.
- `"low_power"` charges at the lowest rate that still reaches the target by the end of the window, even with low power charging off.

Outside the periods, the setting applies. Where periods from different sources overlap, `"full"` wins, since it can only help reach the target. Each call replaces everything that source set before, and an empty list clears it. A list with a malformed period raises `ValueError` and leaves the last list in place. A rate in kW isn't supported and raises `ValueError`: Predbat picks its plan assuming the full rate, so a lower fixed rate could miss the target.

```python
class SlotChargePlugin:
    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        self.plugin_system = plugin_system
        plugin_system.register_hook("adjust_io_slots", self.adjust_io_slots)

    def adjust_io_slots(self, slots, car_n):
        # Charge at the full rate through each daytime dispatch, even with low power charging on
        periods = [{"start": str2time(slot["start"]), "end": str2time(slot["end"]), "rate": "full"} for slot in slots]
        self.plugin_system.set_charge_rate("slot_charge", periods)
        return None
```

The plan, the charge rate shown on the plan page and the rate sent to the inverter all follow the periods. The rate only changes how fast a charge window charges: it doesn't make Predbat charge. Set the periods in a hook that runs before the plan is calculated, such as `adjust_io_slots`, so the plan uses them in the same cycle. Give a reason for them too (see below), so the plan page says why.

## Explaining changes to the plan

A plugin that changes what Predbat plans around, such as the dispatches, the rates or the battery mode, should say why, so the plan and the notifications don't leave people guessing. Register each reason once with `plugin_system.register_reason(code, template)`. The template is a plain-text sentence with `{placeholder}` names. Then, whenever the plugin changes something, give the stretches of the plan it affects with `plugin_system.set_plan_reasons(source, reasons)`:

```python
class CarPlannerPlugin:
    def __init__(self, base):
        self.base = base

    def register_hooks(self, plugin_system):
        self.plugin_system = plugin_system
        plugin_system.register_reason("car_planner_top_up", "Car planner: charging the car to {target_percent}% to refill the house battery.")
        plugin_system.register_hook("adjust_io_slots", self.adjust_io_slots)

    def adjust_io_slots(self, slots, car_n):
        start = self.base.midnight_utc.replace(hour=17)
        end = self.base.midnight_utc.replace(hour=18)
        self.plugin_system.set_plan_reasons("car_planner", [{"start": start, "end": end, "code": "car_planner_top_up", "params": {"target_percent": 60}}])
        return slots + [{"start": start.isoformat(), "end": end.isoformat(), "charge_in_kwh": 4.0, "source": "smart-charge", "location": "AT_HOME"}]
```

Each reason has `start` and `end` (timezone-aware datetimes), a registered `code` and optional `params` for the template. Each call replaces everything that source gave before, and an empty list clears it. A list with a malformed reason raises `ValueError` and leaves the last list in place.

- The plan page adds the reason to every slot it overlaps, after Predbat's own reasons, in the text shown when you hover over the state. The state cell gets a &#129513; mark, in the web plan and the Home Assistant plan card. In the plan table the slot gets a puzzle piece icon whose title is the reason, and the reason follows Predbat's in the action tooltip, the timeline explanation and the summary for now. In the plan data (`raw` of `predbat.plan_html`) a plugin's reasons come last in each row's `reasons`, marked `"plugin": true`.
- When Predbat's status changes and status notifications are on, the notification adds the reasons that cover that moment, for example `Predbat status change to: Charging (Car planner: charging the car to 60% to refill the house battery.)`.
- For a notification of its own, a plugin can call `self.base.call_notify(message)`.

Predbat's own reason codes can't be replaced. Set the reasons in the same hook that makes the change, so they match the plan the cycle publishes.

## Plugin pages and navigation

Plugins can add one or more pages to the **Plugins** dropdown in Predbat's web navigation.
A registered page is served by Predbat's normal page renderer: Predbat owns the document,
header, navigation and shared assets, while the plugin handler returns only an HTML fragment.

```python
def on_web_start(self):
    web = self.base.components.get_component("web")
    if not web:
        return

    web.register_page(
        page_id="example_page",
        title="Example Plugin Page",
        path="/example_page",  # Served at /plugin/example_page
        handler=self.web_page,
        icon="view-dashboard",  # Optional Material Design Icons name
    )

    # API endpoints remain separate from the page registration.
    web.register_endpoint("/api/example_page", self.web_api, "GET")


async def web_page(self, request):
    return "<section><h1>Example Plugin Page</h1><p>Plugin content</p></section>"
```

The handler must be an asynchronous function and must return an HTML
string, or an `aiohttp.web.Response` with `content_type="text/html"`.
Synchronous handlers are not supported because they would block Predbat's web
event loop. Return the content inside the page only: do not include
`<!doctype>`, `<html>`, `<head>` or `<body>` elements. Page-specific styles
and scripts may be included in the fragment; CSS should be scoped to the
plugin's own container to avoid affecting Predbat or other plugin pages.

Predbat automatically prefixes every plugin page path with `/plugin/`. For
example, `path="/example_page"` is served at `/plugin/example_page`; plugins
should provide only the path within that namespace. Paths may be supplied with
or without a leading slash. They must be safe local paths without query strings,
fragments, empty segments, or `.`/`..` segments. This reserved namespace
prevents collisions with Predbat's built-in routes.

The `page_id` must be unique across loaded plugins and contain only letters,
numbers, underscores or hyphens. The optional `icon` is a Material Design
Icons name without the `mdi-` prefix. Omit it for a text-only menu entry.

A plugin may call `register_page()` more than once to add multiple screens.

### Plugin pages in the modern web interface

Registered pages also appear under **Plugins** in the modern web interface
(`/ui/`), with no extra code in the plugin. There, a page is shown at
`/ui/plugin?id=<page_id>` inside the modern interface's own navigation, and
its fragment is fetched from `/api/plugin_page?id=<page_id>`. The same handler
serves both interfaces and the same fragment rules apply.

- **Query parameters** are passed through to the handler, so
  `request.query` works the same way in both interfaces, including a `page`
  parameter of the plugin's own. The modern interface uses `id` to choose the
  plugin page, so do not use `id` for anything else.
- **Scripts** in the fragment are run in document order, as on the classic page.
- **Relative URLs:** `/plugin/<path>` with a single-segment path and
  `/ui/plugin` both sit one level below Predbat's root, so a link such as
  `../api/example_page` reaches the same endpoint from either page. Avoid
  multi-segment page paths if the fragment uses relative links.
- **Styling:** the modern interface does not load the classic stylesheet or the
  Material Design Icons font. The menu shows a generic plugin icon, and a
  fragment that relies on classic CSS classes or `mdi` icons should bring its
  own styles. For dark mode the classic page sets `body.dark-mode`, while the
  modern interface sets `data-theme="dark"` on `<html>` and provides theme
  variables such as `--color-text`, `--color-surface` and `--color-border`.
