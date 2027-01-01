# -----------------------------------------------------------------------------
# Predbat Home Battery System
# Copyright Trefor Southwell 2026 - All Rights Reserved
# This application maybe used for personal use only and not for commercial use
# -----------------------------------------------------------------------------
# fmt: off
# pylint: disable=consider-using-f-string
# pylint: disable=line-too-long
# pylint: disable=attribute-defined-outside-init

"""Tests for plugin charge rate periods: the minute rule, the checks, the plan page's charge rate and the prediction."""

from datetime import timedelta

from plugin_system import PluginSystem
from prediction import Prediction
from tests.test_plan_why_reason import _flat_soc, _setup_baseline
from utils import charge_low_power_at


def _test_minute_rule(my_predbat):
    """charge_low_power_at(): the setting outside periods, full rate winning over low power inside them."""
    failed = False
    periods = ((60, 120, "full"), (90, 180, "low_power"), (300, 330, "low_power"))
    checks = [
        ((30, True), True),
        ((30, False), False),
        ((60, True), False),
        ((100, True), False),
        ((119, False), False),
        ((120, False), True),
        ((179, False), True),
        ((180, False), False),
        ((300, False), True),
        ((330, True), True),
    ]
    for (minute, default), expected in checks:
        got = charge_low_power_at(minute, default, periods)
        if got != expected:
            print("ERROR: charge_low_power_at({}, {}) should be {}, got {}".format(minute, default, expected, got))
            failed = True
    if charge_low_power_at(100, True, ()) is not True:
        print("ERROR: with no periods the setting should apply")
        failed = True
    return failed


def _test_checks(my_predbat):
    """set_charge_rate() refuses a malformed list whole, keeps the last good one, and lists periods in minutes."""
    failed = False
    plugin_system = PluginSystem(my_predbat)
    start = my_predbat.midnight_utc + timedelta(hours=12)
    end = start + timedelta(minutes=90)
    plugin_system.set_charge_rate("slot", [{"start": start, "end": end, "rate": "full"}])
    bad_lists = [
        [{"start": start, "end": end, "rate": 2.5}],
        [{"start": start, "end": end, "rate": "fast"}],
        [{"start": start, "end": end}],
        [{"start": start.replace(tzinfo=None), "end": end.replace(tzinfo=None), "rate": "full"}],
        [{"start": end, "end": start, "rate": "full"}],
        ["not a dict"],
        [{"start": start, "end": end, "rate": "low_power"}, {"start": start, "end": end, "rate": 3000}],
    ]
    for periods in bad_lists:
        try:
            plugin_system.set_charge_rate("slot", periods)
            print("ERROR: set_charge_rate({}) should have been refused".format(periods))
            failed = True
        except ValueError:
            pass
    plugin_system.set_charge_rate("overnight", [{"start": start + timedelta(hours=11), "end": start + timedelta(hours=17), "rate": "low_power"}])
    expected = ((720.0, 810.0, "full"), (1380.0, 1740.0, "low_power"))
    if plugin_system.charge_rate_periods() != expected:
        print("ERROR: charge_rate_periods() should be {}, got {}".format(expected, plugin_system.charge_rate_periods()))
        failed = True
    plugin_system.set_charge_rate("slot", [])
    plugin_system.set_charge_rate("overnight", None)
    if plugin_system.charge_rate_periods() != ():
        print("ERROR: empty lists should clear the periods, got {}".format(plugin_system.charge_rate_periods()))
        failed = True
    return failed


def _low_power_fixture(my_predbat):
    """A one hour charge window from now for a small top-up, which low power charging throttles well below the maximum."""
    pv_step, load_step = _setup_baseline(my_predbat)
    minutes_now = my_predbat.minutes_now
    window = [{"start": minutes_now, "end": minutes_now + 60, "average": 10.0}]
    my_predbat.charge_window_best = window
    my_predbat.charge_limit_best = [8.0]
    my_predbat.export_window_best = []
    my_predbat.export_limits_best = []
    my_predbat.predict_soc_best = _flat_soc(my_predbat, 7.9)
    my_predbat.charge_low_power_margin = 10
    return pv_step, load_step, window


def _test_plan_charge_rate(my_predbat):
    """The plan page's charge rate follows the periods: full in a full period, throttled in a low power one."""
    failed = False
    pv_step, _, window = _low_power_fixture(my_predbat)
    minutes_now = my_predbat.minutes_now
    max_rate_kw = my_predbat.battery_rate_max_charge * 60
    window_start = my_predbat.midnight_utc + timedelta(minutes=window[0]["start"])
    saved = (my_predbat.set_charge_low_power, my_predbat.plugin_system)
    try:
        for low_power_setting, rate, expect_full in ((True, None, False), (True, "full", True), (False, None, True), (False, "low_power", False)):
            my_predbat.set_charge_low_power = low_power_setting
            my_predbat.plugin_system = PluginSystem(my_predbat)
            if rate:
                my_predbat.plugin_system.set_charge_rate("test", [{"start": window_start, "end": window_start + timedelta(minutes=60), "rate": rate}])
            rate_kw = my_predbat.get_charge_rate_kw(0, minutes_now, 0, pv_step)
            if expect_full and rate_kw < max_rate_kw - 0.01:
                print("ERROR: setting {} with a {} period should plan the full {}kW, got {}kW".format(low_power_setting, rate, max_rate_kw, rate_kw))
                failed = True
            if not expect_full and rate_kw >= max_rate_kw - 0.01:
                print("ERROR: setting {} with a {} period should plan a throttled rate below {}kW, got {}kW".format(low_power_setting, rate, max_rate_kw, rate_kw))
                failed = True
    finally:
        my_predbat.set_charge_low_power, my_predbat.plugin_system = saved
    return failed


def _test_prediction(my_predbat):
    """The best plan's prediction charges faster in a full period, and only the live plan's Prediction gets the periods."""
    failed = False
    pv_step, load_step, window = _low_power_fixture(my_predbat)
    minutes_now = my_predbat.minutes_now
    window_start = my_predbat.midnight_utc + timedelta(minutes=minutes_now)
    plugin_system = PluginSystem(my_predbat)
    plugin_system.set_charge_rate("slot", [{"start": window_start, "end": window_start + timedelta(minutes=60), "rate": "full"}])
    saved = my_predbat.set_charge_low_power
    my_predbat.set_charge_low_power = True
    soc_after_10 = {}
    try:
        for name, periods in (("setting", ()), ("full period", plugin_system.charge_rate_periods())):
            my_predbat.prediction = Prediction(my_predbat, pv_step, pv_step, load_step, load_step, soc_kw=7.9, charge_rate_periods=periods)
            my_predbat.run_prediction([8.0], window, [], [], False, end_record=my_predbat.end_record, save="best")
            soc_after_10[name] = my_predbat.predict_soc_best.get(10, 0)
    finally:
        my_predbat.set_charge_low_power = saved
    if not soc_after_10["full period"] > soc_after_10["setting"]:
        print("ERROR: a full period should charge faster than low power in the first 10 minutes, got {}".format(soc_after_10))
        failed = True
    if Prediction(my_predbat, pv_step, pv_step, load_step, load_step).charge_rate_periods != ():
        print("ERROR: a Prediction built without periods should have none")
        failed = True
    return failed


_SUBTESTS = [
    ("minute_rule", _test_minute_rule),
    ("checks", _test_checks),
    ("plan_charge_rate", _test_plan_charge_rate),
    ("prediction", _test_prediction),
]


def run_test_plugin_charge_rate(my_predbat):
    """Run the plugin charge rate tests."""
    print("**** Running plugin charge rate tests ****")
    failed = False
    for name, test in _SUBTESTS:
        if test(my_predbat):
            print("  FAIL: {}".format(name))
            failed = True
        else:
            print("  PASS: {}".format(name))
    return failed
