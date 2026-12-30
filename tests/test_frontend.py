"""Panel mixins fed with the firmware's exact serial output, run in V8.

The firmware lines below are copied from emon32-fw (src/configuration.c,
src/calibration.c) and avrdb_firmware. Each scenario is an async function run in
one eval: `await settle()` lets the command queue send what it has queued. Its
results R are read back in the next eval.
"""
import json
from pathlib import Path

import pytest

py_mini_racer = pytest.importorskip("py_mini_racer")

ROOT = Path(__file__).resolve().parent.parent
MIXINS = ROOT / "custom_components" / "emontx_config" / "frontend" / "mixins"
HARNESS = Path(__file__).resolve().parent / "frontend_harness.js"


# One V8 context for the module, created at import: V8 runs a background thread,
# and the Home Assistant test plugin fails any test that leaves a thread it
# started still running. Each test gets fresh results and timers, and builds
# its own fake Vue instance with makeVm().
_CTX = py_mini_racer.MiniRacer()
for _name in ("data-parser.js", "config-commands.js", "yaml-generator.js", "firmware-update.js"):
    _CTX.eval((MIXINS / _name).read_text(encoding="utf-8"))
_CTX.eval(HARNESS.read_text(encoding="utf-8"))
_CTX.eval("Promise.resolve().then(function () {}); 0")  # start any lazy V8 thread now
_CTX.eval("0")


@pytest.fixture
def js():
    """Run a scenario in the shared V8 context and return its results R."""
    _CTX.eval("R = {}; timers = [];")

    def run(scenario: str):
        # Wrapped in an async function: `var`s stay local, `await settle()` works
        _CTX.eval(
            "(async function () {\n" + scenario + "\n})()"
            ".catch(function (e) { R.__error = String(e && e.stack || e); }); 0"
        )
        result = json.loads(_CTX.eval("JSON.stringify(R)"))
        assert "__error" not in result, result["__error"]
        return result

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
        await settle();
        vm.writeToStream('l');  // e.g. typed in the terminal while saving
        await settle();
        R.before = vm.sent.slice();
        feed(vm, ['> Saving configuration to NVM... Done!']);
        await settle();
        R.vm = vm;
    """)
    assert r["before"] == ["s"]
    assert r["vm"]["sent"] == ["s", "l", "ol"]


async def test_save_error_stops(js):
    r = js("""
        var vm = makeVm();
        vm.hasUnsavedChanges = true;
        vm.saveConfig();
        await settle();
        feed(vm, ['> Error: Unexpected arguments.']);
        await settle();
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


# --- Old emonTx firmware (avrdb_firmware: emon_DB_6CT, emon_DB_12CT, emon_CM_6CT_temperature)

AVRDB_DUMP = [
    "firmware = emon_DB_6CT",
    "version = 2.2.0",
    "hardware = emonTx4",
    "vCal = 100.00",
    "iCal1 = 20.00, iLead1 = 3.20",
    "pulse = 6, pulsePeriod = 100ms",
    "RF = on, rfBand = 433, rfGroup = 210, rfNode = 17",
    "datalog = 9.80",
    "json = off",
]


async def test_avrdb_dump_parsed(js):
    r = js(f"""
        var vm = makeVm();
        vm.device.hardware = '';
        feed(vm, {json.dumps(AVRDB_DUMP)});
        R.d = vm.device;
    """)
    d = r["d"]
    assert d["hardware"] == "emonTx4"
    assert d["vcal"] == 100
    assert d["pulse"] is True and d["pulsePeriod"] == 100
    assert d["ichannels"][0]["ical"] == 20


async def test_avrdb_save_answer(js):
    """The old firmware answers "Saving..." then "Done. New config saved to EEPROM"."""
    r = js("""
        var vm = makeVm();
        vm.device.hardware = 'emonTx4';
        vm.saveConfig();
        await settle();
        feed(vm, ['Saving...', 'Done. New config saved to EEPROM']);
        await settle();
        R.sent = vm.sent; R.unsaved = vm.hasUnsavedChanges;
    """)
    assert r["sent"] == ["s"]  # no 1-Wire lists on the old firmware
    assert r["unsaved"] is False


@pytest.mark.parametrize(
    ("setup", "change", "command", "ack"),
    [
        ("vm.device.vcal = 101.5;", "vcal", "k0 101.50", "vCal = 101.50"),
        ("vm.device.pulse = false; vm.device.pulsePeriod = 100;", "pulse", "m0 100", "pulse = off"),
        ("vm.device.pulse = true; vm.device.pulsePeriod = 120;", "pulse", "m1 120", "pulse = 6, pulsePeriod = 120ms"),
        ("vm.device.ichannels[0].ical = 50; vm.device.ichannels[0].ilead = 3.2;", "ichannel", "k1 50.00 3.20", "iCal1 = 50.00, iLead1 = 3.20"),
    ],
)
async def test_avrdb_commands_and_acks(js, setup, change, command, ack):
    r = js(f"""
        var vm = makeVm();
        vm.device.hardware = 'emonTx4';
        {setup}
        var c = {{ type: {json.dumps(change)}, index: 0 }};
        R.valid = vm.changeValuesValid(c);
        vm.applyChange(c, {{ expect: vm.getAckPattern(c) }}).then(function () {{ R.acked = true; }});
        await settle();
        feed(vm, [{json.dumps(ack)}]);
        await settle();
        R.sent = vm.sent;
    """)
    assert r["valid"] is True
    assert r["sent"] == [command]
    assert r.get("acked") is True


# --- Command queue: one command in flight at a time (#27 class of bugs)

async def test_queue_waits_for_answer_and_survives_errors(js):
    r = js("""
        var vm = makeVm();
        var first = vm.writeToStream('n5', { expect: 'rfNode =' }).catch(function (e) { R.err = e.message; });
        vm.writeToStream('g210', { expect: 'rfGroup =' }).then(function () { R.second = true; });
        await settle();
        R.step1 = vm.sent.slice();          // only the first command is out
        feed(vm, ['> Error: Locked (unlock with: emonunlock).']);
        await settle();
        R.step2 = vm.sent.slice();          // the error does not stop the queue
        feed(vm, ['rfGroup = 210']);
        await settle();
    """)
    assert r["step1"] == ["n5"]
    assert "Locked" in r["err"]
    assert r["step2"] == ["n5", "g210"]
    assert r["second"] is True


@pytest.mark.parametrize(
    ("hardware", "dump", "expected"),
    [
        # emon32: dump ends with the lock footer, then the 1-Wire lists
        ("", ["hardware = emonPi3", "json = on", "iCal1 = 20.0", "All settings saved.", "Unlocked."],
         ["l", "ol"]),
        # avrdb: dump ends with "json = ...", no 1-Wire lists
        ("", ["firmware = emon_DB_6CT", "hardware = emonTx4", "vCal = 100.00", "json = off"], ["l"]),
    ],
)
async def test_load_config_sequence(js, hardware, dump, expected):
    r = js(f"""
        var vm = makeVm();
        vm.device.hardware = {json.dumps(hardware)};
        vm.loadConfig();
        await settle();
        R.afterL = vm.sent.slice();
        feed(vm, {json.dumps(dump)});
        await settle();
        R.sent = vm.sent.slice();
    """)
    assert r["afterL"] == ["l"]
    assert r["sent"] == expected


async def test_zero_all_emon32_confirms(js):
    r = js("""
        var vm = makeVm();
        vm.confirmZero();
        await settle();
        R.s1 = vm.sent.slice();
        feed(vm, ["> Zero accumulators. This can not be undone. 'y' to proceed."]);
        await settle();
        R.s2 = vm.sent.slice();
        feed(vm, ['    - Clearing accumulators...']);
        await settle();
        R.s3 = vm.sent.slice();
    """)
    assert r["s1"] == ["z"]
    assert r["s2"] == ["z", "y"]
    assert r["s3"] == ["z", "y", "lh"]


async def test_zero_all_avrdb_no_confirmation(js):
    r = js("""
        var vm = makeVm();
        vm.device.hardware = 'emonTx4';
        vm.confirmZero();
        await settle();
        feed(vm, ['Energy values set to zero']);
        await settle();
        R.sent = vm.sent.slice();
    """)
    assert r["sent"] == ["z"]


async def test_reboot_waits_for_prompt(js):
    r = js("""
        var vm = makeVm();
        vm.confirmReboot();
        await settle();
        R.s1 = vm.sent.slice();
        feed(vm, ["> Reset system? All unsaved changes will be lost. 'y' to proceed."]);
        await settle();
        R.s2 = vm.sent.slice();
    """)
    assert r["s1"] == ["q"]
    assert r["s2"] == ["q", "y"]


async def test_scan_lists_after_search(js):
    r = js("""
        var vm = makeVm();
        vm.scanTempSensors();
        await settle();
        R.s1 = vm.sent.slice();
        feed(vm, ['> Searching for 1-Wire devices...']);
        await settle();
        R.s2 = vm.sent.slice();
        feed(vm, ['1 [->1] 28 aa bb cc dd ee ff 01', '[end]']);
        await settle();
        R.loading = vm.tempScanLoading;
    """)
    assert r["s1"] == ["of"]
    assert r["s2"] == ["of", "ol"]
    assert r["loading"] is False


async def test_auto_calibration_through_queue(js):
    r = js("""
        var vm = makeVm();
        vm.loadConfig = function () { vm.reloaded = true; };
        vm.startAutoCalibration({ mode: 'current', channels: [0, 1], reference: 5 });
        await settle();
        R.s1 = vm.sent.slice();
        feed(vm, ['> Finished calibration for CT1.', '  - Measured IRMS  : 4.98 A.',
                  '  - Actual IRMS  : 5.00 A.', '  - New calibration: 100.40.']);
        await settle();
        R.s2 = vm.sent.slice();
        feed(vm, ['> Finished calibration for CT2.', '  - Measured IRMS  : 5.02 A.',
                  '  - Actual IRMS  : 5.00 A.', '  - New calibration: 99.60.']);
        await settle();
        R.results = vm.autoCalibrationProgress.results.map(function (x) { return x.success; });
        R.reloaded = !!vm.reloaded;
    """)
    assert r["s1"] == ["i4 a 5.00"]
    assert r["s2"] == ["i4 a 5.00", "i5 a 5.00"]
    assert r["results"] == [True, True]
    assert r["reloaded"] is True


async def test_queued_commands_dropped_on_device_switch(js):
    r = js("""
        var vm = makeVm();
        vm.writeToStream('s', { expect: /Done|No changes/ }).catch(function () {});
        vm.writeToStream('ol', { expect: 'list-end' }).catch(function (e) { R.err = e.message; });
        await settle();
        vm.deviceName = 'other';
        feed(vm, ['> No changes to save.']);
        await settle();
        R.sent = vm.sent.slice();
    """)
    assert r["sent"] == ["s"]
    assert r["err"] == "Device changed"


async def test_flash_failure_keeps_status_and_message(js):
    # emontx_updater sends "failed" with its reason when the download fails; the
    # firmware tab shows both once the flash has ended
    r = js("""
        var vm = makeVm();
        vm.handleFlashStatus = FirmwareUpdateMixin.methods.handleFlashStatus.bind(vm);
        vm.flashingFirmware = true; vm.flashStatus = 'started'; vm.flashMessage = '';
        vm.handleFlashStatus({ device_id: 'emonwifi', status: 'started', progress: '0', message: 'Downloading firmware' });
        R.during = [vm.flashingFirmware, vm.flashMessage];
        vm.handleFlashStatus({ device_id: 'emonwifi', status: 'failed', progress: '0', message: 'Firmware download failed' });
        R.after = [vm.flashingFirmware, vm.flashStatus, vm.flashMessage];
        vm.handleFlashStatus({ device_id: 'other-device', status: 'complete', progress: '100', message: '' });
        R.other = [vm.flashStatus, vm.flashMessage];
    """)
    assert r["during"] == [True, "Downloading firmware"]
    assert r["after"] == [False, "failed", "Firmware download failed"]
    assert r["other"] == ["failed", "Firmware download failed"]
