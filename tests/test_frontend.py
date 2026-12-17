"""Panel mixins fed with the emon32 firmware's exact serial output, run in V8.

The firmware lines below are copied from emon32-fw (src/configuration.c,
src/calibration.c). Each scenario runs in one eval; its promises settle before
the next eval, where the results are read back.
"""
import json
from pathlib import Path

import pytest

py_mini_racer = pytest.importorskip("py_mini_racer")

ROOT = Path(__file__).resolve().parent.parent
MIXINS = ROOT / "custom_components" / "emontx_config" / "frontend" / "mixins"
HARNESS = Path(__file__).resolve().parent / "frontend_harness.js"


@pytest.fixture
def js():
    """A V8 context with the real mixins and the harness loaded."""
    ctx = py_mini_racer.MiniRacer()
    for name in ("data-parser.js", "config-commands.js", "yaml-generator.js"):
        ctx.eval((MIXINS / name).read_text(encoding="utf-8"))
    ctx.eval(HARNESS.read_text(encoding="utf-8"))

    def run(scenario: str):
        ctx.eval(scenario + "\n;0")
        return json.loads(ctx.eval("JSON.stringify(R)"))

    return run


async def test_sensor_list_end_marker(js):
    r = js("""
        var vm = makeVm();
        vm.waitForListEnd().then(function () { R.done = true; });
        feed(vm, ['1 [->1] 28 aa bb cc dd ee ff 01', '[end]']);
        R.sensors = vm.device.tempSensors;
    """)
    assert r["done"] is True
    assert r["sensors"][0]["slot"] == 1


@pytest.mark.parametrize(
    ("pattern", "line"),
    [
        ("Cleared saved 1-Wire address for channel 3", "> Cleared saved 1-Wire address for channel 3"),
        ("Cleared all saved 1-Wire addresses", "> Cleared all saved 1-Wire addresses."),
        ("1W_addr2 =", "> 1W_addr2 = 28 aa bb cc dd ee ff 01"),
    ],
)
async def test_command_acks(js, pattern, line):
    r = js(f"""
        var vm = makeVm();
        vm.waitForResponse({json.dumps(pattern)}).then(function () {{ R.done = true; }});
        feed(vm, [{json.dumps(line)}]);
    """)
    assert r.get("done") is True


async def test_old_firmware_settings_header(js):
    r = js("var vm = makeVm(); feed(vm, ['Settings:']); R.upgrade = vm.upgradeRequired;")
    assert r["upgrade"] is True


@pytest.mark.parametrize(
    ("index", "lines", "expected"),
    [
        (4, ["> Finished calibration for CT1.", "  - Measured IRMS  : 4.98 A.",
             "  - Actual IRMS  : 5.00 A.", "  - New calibration: 100.40."],
         {"measured": 4.98, "actual": 5, "newCalibration": "100.40"}),
        (2, ["> Finished calibration for V2.", "  - Measured VRMS  : 229.10 V.",
             "  - Actual VRMS  : 230.00 V.", "  - New calibration: 100.39."],
         {"measured": 229.1, "actual": 230, "newCalibration": "100.39"}),
    ],
)
async def test_auto_calibration_result(js, index, lines, expected):
    r = js(f"""
        var vm = makeVm();
        vm.waitForCalibration({index}, 'x').then(function (res) {{ R.result = res; }});
        feed(vm, {json.dumps(lines)});
    """)
    assert r["result"] == expected


async def test_auto_calibration_other_channel_ignored(js):
    """A CT1 result must not complete a wait for V1."""
    r = js("""
        var vm = makeVm();
        vm.waitForCalibration(1, 'V1').then(function () { R.done = true; }, function () {});
        feed(vm, ['> Finished calibration for CT1.', '  - Measured IRMS  : 4.98 A.',
                  '  - Actual IRMS  : 5.00 A.', '  - New calibration: 100.40.']);
    """)
    assert "done" not in r


async def test_auto_calibration_failure(js):
    r = js("""
        var vm = makeVm();
        vm.waitForCalibration(4, 'CT 1').then(function () {}, function (e) { R.error = e.message; });
        feed(vm, ['> Measured input too low, calibration failed.']);
    """)
    assert r["error"] == "Measured input too low, calibration failed."


async def test_save_waits_for_device(js):
    """#27: nothing else is sent until the device has finished saving."""
    r = js("""
        var vm = makeVm();
        vm.saveConfig();
        R.before = vm.sent.slice();
        feed(vm, ['> Saving configuration to NVM... Done!']);
        R.vm = vm;
    """)
    assert r["before"] == ["s"]
    assert r["vm"]["sent"] == ["s", "ol"]


async def test_save_error_stops(js):
    r = js("""
        var vm = makeVm();
        vm.hasUnsavedChanges = true;
        vm.saveConfig();
        feed(vm, ['> Error: Unexpected arguments.']);
        R.vm = vm;
    """)
    assert r["vm"]["sent"] == ["s"]
    assert r["vm"]["hasUnsavedChanges"] is True
    assert r["vm"]["logs"][-1] == "Configuration not saved: Unexpected arguments."


async def test_blank_or_invalid_values_refused(js):
    r = js("""
        var vm = makeVm();
        R.ok = vm.changeValuesValid({ type: 'rfNode' });
        vm.device.rfNode = '';
        R.blank = vm.changeValuesValid({ type: 'rfNode' });
        vm.device.vchannels[0].vcal = 'abc';
        R.nan = vm.changeValuesValid({ type: 'vchannel', index: 0 });
        vm.device.ichannels[0].ical = 0;
        R.zero = vm.changeValuesValid({ type: 'ichannel', index: 0 });
        vm.device.opa[0] = { func: 'o', period: '' };
        R.onewire = vm.changeValuesValid({ type: 'opa', index: 0 });
    """)
    assert r == {"ok": True, "blank": False, "nan": False, "zero": False, "onewire": True}


async def test_yaml_quotes_names_and_skips_unassigned(js):
    r = js("""
        var vm = makeVm();
        vm.channelNames.ct['1'] = 'Heat pump "outdoor" \\\\ x';
        vm.device.tempSensors = [{ addr: '28 aa', slot: 0 }, { addr: '28 bb', slot: 1 }];
        vm.generateYaml();
        R.yaml = vm.generatedYaml;
    """)
    yaml = r["yaml"]
    assert 'name: "Heat pump \\"outdoor\\" \\\\ x' in yaml
    assert yaml.count('tag_name: "T1"') == 1
