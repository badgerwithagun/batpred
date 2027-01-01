# -----------------------------------------------------------------------------
# Predbat Home Battery System
# Copyright Trefor Southwell 2026 - All Rights Reserved
# This application maybe used for personal use only and not for commercial use
# -----------------------------------------------------------------------------
# fmt: off
# pylint: disable=consider-using-f-string
# pylint: disable=line-too-long
# pylint: disable=attribute-defined-outside-init

"""Tests for the reasons plugins give for the plan: registration, checks, the plan rows and the status notification."""

from datetime import timedelta

from plugin_system import PluginSystem
from tests.test_plan_why_reason import _codes, _get_row, _render, _setup_baseline

CODE = "car_planner_top_up"
TEMPLATE = "Car planner: topping the car up to {target_percent}% for tomorrow."


def _test_registration(my_predbat):
    """register_reason() refuses Predbat's own codes and empty values, and set_plan_reasons() checks each reason."""
    failed = False
    plugin_system = PluginSystem(my_predbat)
    for code, template in (("charge_low_rate", "Mine"), ("", "Text"), ("code", ""), (None, "Text")):
        try:
            plugin_system.register_reason(code, template)
            print("ERROR: register_reason({}, {}) should have been refused".format(code, template))
            failed = True
        except ValueError:
            pass
    plugin_system.register_reason(CODE, TEMPLATE)

    start = my_predbat.midnight_utc + timedelta(hours=17)
    end = start + timedelta(hours=1)
    plugin_system.set_plan_reasons("car", [{"start": start, "end": end, "code": CODE, "params": {"target_percent": 60}}])
    bad_lists = [
        [{"start": start.replace(tzinfo=None), "end": end.replace(tzinfo=None), "code": CODE}],
        [{"start": end, "end": start, "code": CODE}],
        [{"start": start, "end": end, "code": "unregistered"}],
        [{"start": start, "end": end, "code": CODE, "params": ["not", "a", "dict"]}],
        ["not a dict"],
        [{"start": start, "end": end, "code": CODE}, {"start": start, "end": end, "code": "unregistered"}],
    ]
    for reasons in bad_lists:
        try:
            plugin_system.set_plan_reasons("car", reasons)
            print("ERROR: set_plan_reasons({}) should have been refused".format(reasons))
            failed = True
        except ValueError:
            pass
    # A refused list leaves the last good one in place
    kept = plugin_system.plan_reasons(17 * 60, 17 * 60 + 30)
    if kept != [{"code": CODE, "params": {"target_percent": 60}}]:
        print("ERROR: a refused list should keep the last reasons, got {}".format(kept))
        failed = True
    plugin_system.set_plan_reasons("car", [])
    if plugin_system.plan_reasons(17 * 60, 17 * 60 + 30) or "car" in plugin_system.plan_reasons_by_source:
        print("ERROR: an empty list should clear the source's reasons")
        failed = True
    return failed


def _test_lookup_and_render(my_predbat):
    """plan_reasons() finds overlapping reasons without repeats, and render_reasons() fills in the templates."""
    failed = False
    plugin_system = PluginSystem(my_predbat)
    plugin_system.register_reason(CODE, TEMPLATE)
    plugin_system.register_reason("sessions_plugin_session", "A {provider} session from {start_time}.")
    midnight = my_predbat.midnight_utc
    plugin_system.set_plan_reasons("car", [
        {"start": midnight + timedelta(hours=17), "end": midnight + timedelta(hours=18), "code": CODE, "params": {"target_percent": 60}},
        {"start": midnight + timedelta(hours=17, minutes=30), "end": midnight + timedelta(hours=19), "code": CODE, "params": {"target_percent": 60}},
    ])
    plugin_system.set_plan_reasons("sessions", [{"start": midnight + timedelta(hours=17, minutes=30), "end": midnight + timedelta(hours=18), "code": "sessions_plugin_session", "params": {"provider": "Octopus"}}])

    checks = [
        ((16 * 60 + 30, 17 * 60), []),
        ((17 * 60, 17 * 60 + 30), [{"code": CODE, "params": {"target_percent": 60}}]),
        ((17 * 60 + 30, 18 * 60), [{"code": CODE, "params": {"target_percent": 60}}, {"code": "sessions_plugin_session", "params": {"provider": "Octopus"}}]),
        ((18 * 60 + 30, 19 * 60), [{"code": CODE, "params": {"target_percent": 60}}]),
        ((19 * 60, 19 * 60 + 30), []),
    ]
    for (minute_start, minute_end), expected in checks:
        found = plugin_system.plan_reasons(minute_start, minute_end)
        if found != expected:
            print("ERROR: plan_reasons({}, {}) should be {}, got {}".format(minute_start, minute_end, expected, found))
            failed = True

    sentences = plugin_system.render_reasons(plugin_system.plan_reasons(17 * 60 + 30, 18 * 60))
    expected_sentences = ["Car planner: topping the car up to 60% for tomorrow.", "A Octopus session from {start_time}."]
    if sentences != expected_sentences:
        print("ERROR: render_reasons should give {}, got {}".format(expected_sentences, sentences))
        failed = True
    return failed


def _test_plan_rows(my_predbat):
    """A plugin's reason is published with the templates, added to the rows it overlaps and flagged in their state cell."""
    failed = False
    pv_step, load_step = _setup_baseline(my_predbat)
    my_predbat.charge_window_best = []
    my_predbat.charge_limit_best = []
    my_predbat.export_window_best = []
    my_predbat.export_limits_best = []
    interval = my_predbat.plan_interval_minutes
    slot = int(my_predbat.minutes_now / interval) * interval + 2 * interval

    plugin_system = PluginSystem(my_predbat)
    plugin_system.register_reason(CODE, TEMPLATE)
    start = my_predbat.midnight_utc + timedelta(minutes=slot)
    plugin_system.set_plan_reasons("car", [{"start": start, "end": start + timedelta(minutes=interval), "code": CODE, "params": {"target_percent": 60}}])
    my_predbat.plugin_system = plugin_system
    try:
        html, raw_plan = my_predbat.publish_html_plan(pv_step, pv_step, load_step, load_step, my_predbat.end_record, publish=False)
    finally:
        my_predbat.plugin_system = None

    templates = raw_plan["reason_templates"]
    if templates.get(CODE) != TEMPLATE or "charge_low_rate" not in templates:
        print("ERROR: the plan should publish Predbat's templates and the plugin's, got {}".format(sorted(templates)))
        failed = True
    row = _get_row(raw_plan, slot)
    if row is None or _codes(row)[-1:] != [CODE]:
        print("ERROR: the plugin's reason should follow Predbat's own in its slot, got {}".format(row and _codes(row)))
        failed = True
    elif not row["reasons"][-1].get("plugin") or any(reason.get("plugin") for reason in row["reasons"][:-1]):
        print("ERROR: only the plugin's reason should be marked plugin, got {}".format(row["reasons"]))
        failed = True
    elif "&#129513;" not in row["state_html"] or "topping the car up to 60%" not in _render(row, templates):
        print("ERROR: the slot should be flagged and explained, got {} / {}".format(row["state_html"], _render(row, templates)))
        failed = True
    for other in (slot - interval, slot + interval):
        row = _get_row(raw_plan, other)
        if row is not None and (CODE in _codes(row) or "&#129513;" in row["state_html"]):
            print("ERROR: slot {} should have no plugin reason, got {}".format(other, _codes(row)))
            failed = True
    if "&#129513;" not in html:
        print("ERROR: the HTML plan should flag the slot too")
        failed = True
    return failed


def _test_status_notification(my_predbat):
    """A status change notification says why, when a plugin has given a reason for now."""
    failed = False
    sent = []
    plugin_system = PluginSystem(my_predbat)
    plugin_system.register_reason(CODE, TEMPLATE)
    now = my_predbat.midnight_utc + timedelta(minutes=my_predbat.minutes_now)
    plugin_system.set_plan_reasons("car", [{"start": now - timedelta(minutes=5), "end": now + timedelta(minutes=30), "code": CODE, "params": {"target_percent": 60}}])

    saved = (my_predbat.set_status_notify, my_predbat.previous_status, my_predbat.had_errors, my_predbat.call_notify)
    my_predbat.set_status_notify = True
    my_predbat.had_errors = False
    my_predbat.call_notify = sent.append
    try:
        my_predbat.plugin_system = plugin_system
        my_predbat.previous_status = None
        my_predbat.record_status("Charging", notify=True)
        my_predbat.plugin_system = None
        my_predbat.previous_status = None
        my_predbat.record_status("Demand", notify=True)
    finally:
        my_predbat.plugin_system = None
        my_predbat.set_status_notify, my_predbat.previous_status, my_predbat.had_errors, my_predbat.call_notify = saved

    expected = ["Predbat status change to: Charging (Car planner: topping the car up to 60% for tomorrow.)", "Predbat status change to: Demand"]
    if sent != expected:
        print("ERROR: notifications should be {}, got {}".format(expected, sent))
        failed = True
    return failed


_SUBTESTS = [
    ("registration", _test_registration),
    ("lookup_and_render", _test_lookup_and_render),
    ("plan_rows", _test_plan_rows),
    ("status_notification", _test_status_notification),
]


def run_test_plugin_plan_reasons(my_predbat):
    """Run the plugin plan reason tests."""
    print("**** Running plugin plan reason tests ****")
    failed = False
    for name, test in _SUBTESTS:
        if test(my_predbat):
            print("  FAIL: {}".format(name))
            failed = True
        else:
            print("  PASS: {}".format(name))
    return failed
