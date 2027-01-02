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
for _name in ("connection.js", "data-parser.js", "config-commands.js", "yaml-generator.js", "firmware-update.js", "devices.js"):
    _CTX.eval((MIXINS / _name).read_text(encoding="utf-8"))
_CTX.eval(HARNESS.read_text(encoding="utf-8"))
_CTX.eval("Promise.resolve().then(function () {}); 0")  # start any lazy V8 thread now
_CTX.eval("0")


@pytest.fixture
def js():
    """Run a scenario in the shared V8 context and return its results R."""
    _CTX.eval("R = {}; timers = []; delays = [];")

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


# The firmware flash: the action of the ESPHome package, the update entity relayed by
# the backend and the result line on the port

DONE = "ESPHome: firmware update done"
FAILED = "ESPHome: firmware update failed: "
BIN = "https://example.org/emon32.bin"

FLASH_SETUP = """
    var vm = makeVm();
    var hass = makeHass();
    vm.hass = hass;
    R.reloads = 0;
    vm.loadConfig = function () { R.reloads++; };
    var update = function (inProgress, percentage) {
        vm.handlePortMessage({ type: 'update', in_progress: inProgress,
                               percentage: percentage, installed_version: 'v1.2.1' });
    };
    var line = function (text) { vm.handlePortMessage({ type: 'line', line: text }); };
    var state = function () {
        return [vm.flashingFirmware, vm.flashStatus, vm.flashProgress, vm.flashMessage];
    };
"""


def flash(js, scenario: str) -> dict:
    return js(FLASH_SETUP + scenario)


async def test_flash_calls_the_package_action(js):
    r = flash(js, """
        vm.flashFirmware();
        R.calls = hass.services_called;
        R.state = state();
        R.pending = pending();
    """)
    assert r["calls"] == [
        ["esphome", "emonwifi_flash_emontx", {"url": BIN, "firmware_sha256": ""}]
    ]
    assert r["state"] == [True, "started", 0, ""]
    assert r["pending"] == [30000]


async def test_flash_calls_the_action_over_the_websocket(js):
    r = flash(js, """
        vm.hass = null;
        vm.ws = makeWs();
        vm.flashFirmware();
        vm.handleWsMessage({ id: 1, type: 'result', success: false,
                             error: { code: 'not_found', message: 'Service not found' } });
        await settle();
        R.sent = vm.ws.sent; R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert r["sent"] == [
        {
            "id": 1,
            "type": "call_service",
            "domain": "esphome",
            "service": "emonwifi_flash_emontx",
            "service_data": {"url": BIN, "firmware_sha256": ""},
        }
    ]
    assert logged(r, "Could not start the flash: Service not found") == ["error"]


async def test_bootloader_switch_calls_the_action_over_the_websocket(js):
    # Not gated on the hass object, unlike the Flash button
    r = flash(js, """
        vm.hass = null;
        vm.ws = makeWs();
        vm.switchToUsbBootloader();
        R.sent = vm.ws.sent;
    """)
    [message] = r["sent"]
    assert message["type"] == "call_service"
    assert (message["domain"], message["service"]) == ("esphome", "emonwifi_flash_emontx")
    assert message["service_data"]["url"].endswith("/change-bootloader-usb.bin")


async def test_flash_progress_from_update_state(js):
    r = flash(js, """
        vm.flashFirmware();
        update(true, null);
        R.begun = state();
        R.pending = pending();
        update(true, 40);
        R.state = state();
    """)
    assert r["begun"] == [True, "flashing", 0, ""]
    assert r["pending"] == []
    assert r["state"] == [True, "flashing", 40, ""]


async def test_flash_started_elsewhere_is_shown(js):
    # From the update card of Home Assistant, or from another panel
    r = flash(js, """
        update(false, null);
        R.idle = [state(), pending()];
        update(true, 10);
        R.state = state();
        line('ESPHome: firmware update done');
        fire(5000);
    """)
    assert r["idle"] == [[False, None, 0, ""], []]
    assert r["state"] == [True, "flashing", 10, ""]
    assert r["reloads"] == 1


async def test_completed_flash_names_the_version_the_device_reports(js):
    r = flash(js, f"""
        vm.flashFirmware();
        update(true, 100);
        update(false, null);
        line('{DONE}');
        R.before = [vm.flashStatus, vm.flashMessage];
        line('version = v1.2.1');
        R.after = [vm.flashStatus, vm.flashMessage];
    """)
    assert r["before"] == ["complete", ""]
    assert r["after"] == ["complete", "v1.2.1"]


async def test_version_line_leaves_a_failed_flash_alone(js):
    r = flash(js, """
        vm.flashFirmware();
        update(true, 50);
        line('ESPHome: firmware update failed: the download failed');
        line('version = v1.2.0');
        R.after = [vm.flashStatus, vm.flashMessage];
    """)
    assert r["after"] == ["failed", "the download failed"]


async def test_flash_done_line(js):
    r = flash(js, f"""
        vm.flashFirmware();
        update(true, 100);
        update(false, null);
        line('{DONE}');
        R.state = state();
        R.badge = vm.firmwareUpdateAvailable;
        R.saved = hass.calls.map(function (c) {{ return c.type; }});
        R.pending = pending();
        fire(5000);
        R.lastCheck = vm.firmwareLastCheck;
        R.logs = vm.logs;
    """)
    assert r["state"][:2] == [False, "complete"]
    assert r["badge"] is False
    assert r["saved"] == ["emontx_config/save_firmware_settings"]
    assert r["pending"] == [5000]
    assert r["reloads"] == 1
    assert r["lastCheck"] == 0
    # Still shown in the terminal, as any line
    assert "RX: " + DONE in r["logs"]


async def test_flash_failed_line(js):
    r = flash(js, f"""
        vm.flashFirmware();
        update(true, 30);
        line('{FAILED}Firmware download failed');
        update(false, null);
        R.state = state();
        R.pending = pending();
        R.logs = vm.logs;
    """)
    assert r["state"][:2] == [False, "failed"]
    assert r["state"][3] == "Firmware download failed"
    assert r["pending"] == []
    assert r["reloads"] == 0
    assert "RX: " + FAILED + "Firmware download failed" in r["logs"]


async def test_refused_before_start(js):
    r = flash(js, f"""
        vm.flashFirmware();
        line('{FAILED}the emonTx has no UART bootloader');
        R.state = state();
        R.pending = pending();
    """)
    assert r["state"] == [False, "failed", 0, "the emonTx has no UART bootloader"]
    assert r["pending"] == []


async def test_no_result_line_gives_no_verdict(js):
    r = flash(js, """
        vm.flashFirmware();
        update(true, 90);
        update(false, null);
        R.waiting = [state(), pending()];
        update(false, null);  // a new version: the wait goes on, once
        R.still = pending();
        fire(15000);
        R.state = state();
        R.badge = vm.firmwareUpdateAvailable;
        fire(5000);
        R.lastCheck = vm.firmwareLastCheck;
    """)
    assert r["waiting"][0][:2] == [True, "flashing"]
    assert r["waiting"][1] == [15000]
    assert r["still"] == [15000]
    assert r["state"][:2] == [False, "unknown"]
    assert r["badge"] is True
    assert r["reloads"] == 1
    assert r["lastCheck"] == 0


async def test_flash_seen_again_cancels_the_wait(js):
    # The API connection to the ESP dropped for a moment during the flash
    r = flash(js, """
        vm.flashFirmware();
        update(true, 20);
        update(false, null);
        update(true, 60);
        R.state = state();
        R.pending = pending();
    """)
    assert r["state"][:3] == [True, "flashing", 60]
    assert r["pending"] == []


async def test_flash_never_starts(js):
    r = flash(js, """
        vm.flashFirmware();
        update(false, null);
        R.waiting = pending();
        fire(30000);
        R.state = state();
        fire(5000);
    """)
    assert r["waiting"] == [30000]
    assert r["state"][:2] == [False, "unknown"]
    assert r["reloads"] == 1


@pytest.mark.parametrize("outcome", ["line", "silence"])
async def test_no_reload_after_bootloader_switch(js, outcome):
    r = flash(js, f"""
        vm.switchToUsbBootloader();
        R.calls = hass.services_called;
        update(true, 50);
        update(false, null);
        if ('{outcome}' === 'line') line('{DONE}'); else fire(15000);
        R.state = state();
        R.pending = pending();
        // The next flash is an ordinary one again
        vm.flashFirmware();
        line('{DONE}');
        R.next = pending();
    """)
    assert r["calls"][0][1] == "emonwifi_flash_emontx"
    assert r["calls"][0][2]["url"].endswith("/change-bootloader-usb.bin")
    assert r["calls"][0][2]["firmware_sha256"] == ""
    assert r["state"][:2] == [False, "complete" if outcome == "line" else "unknown"]
    assert r["pending"] == []
    assert r["next"] == [5000]


@pytest.mark.parametrize("again", ["vm.flashFirmware();", "update(true, 10);"])
async def test_new_flash_cancels_the_pending_reload(js, again):
    r = flash(js, f"""
        vm.flashFirmware();
        line('{DONE}');
        {again}
        R.pending = pending().indexOf(5000);
    """)
    assert r["pending"] == -1


@pytest.mark.parametrize(
    "result, status, reason, waiting",
    [
        (DONE, "complete", "", [5000]),
        (FAILED + "Firmware download failed", "failed", "Firmware download failed", []),
    ],
)
async def test_late_progress_keeps_the_result(js, result, status, reason, waiting):
    r = flash(js, f"""
        vm.flashFirmware();
        update(true, 90);
        line('{result}');
        update(true, 100);
        update(false, null);
        R.state = state();
        R.pending = pending();
        // The next flash is followed again
        vm.flashFirmware();
        update(true, 10);
        R.next = state();
    """)
    assert r["state"] == [False, status, 90, reason]
    assert r["pending"] == waiting
    assert r["next"] == [True, "flashing", 10, ""]


async def test_late_end_of_the_previous_flash_is_ignored(js):
    r = flash(js, f"""
        vm.flashFirmware();
        update(true, 90);
        line('{FAILED}Firmware download failed');
        vm.flashFirmware();
        update(false, null);
        R.state = state();
        R.pending = pending();
        update(true, 5);
        R.next = state();
    """)
    assert r["state"][:2] == [True, "started"]
    assert r["pending"] == [30000]
    assert r["next"] == [True, "flashing", 5, ""]


@pytest.mark.parametrize("path", ["hass", "websocket"])
@pytest.mark.parametrize(
    "error",
    [
        {"code": "not_found", "message": "Service not found"},
        # The library rejects with the whole result message on a lost connection
        {"error": {"code": 3, "message": "Service not found"}},
    ],
)
async def test_rejected_action_call_is_a_failure(js, path, error):
    r = flash(js, f"""
        var error = {json.dumps(error)};
        if ('{path}' === 'hass') {{
            hass.callError = error;
            vm.flashFirmware();
        }} else {{
            vm.hass = null;
            vm.ws = makeWs();
            vm.flashFirmware();
            vm.handleWsMessage({{ id: 1, type: 'result', success: false,
                                 error: error.error || error }});
        }}
        await settle();
        R.state = state();
        R.pending = pending();
        R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert r["state"] == [False, "failed", 0, "Service not found"]
    assert r["pending"] == []
    assert logged(r, "Could not start the flash: Service not found") == ["error"]


@pytest.mark.parametrize(
    "then, status",
    [
        ("update(true, 10);", "flashing"),
        (f"line('{DONE}');", "complete"),
        ("vm.hass.callError = null; vm.flashFirmware();", "started"),
        ("vm.resetFlash();", None),
    ],
)
async def test_late_rejection_changes_nothing(js, then, status):
    # The connection was lost after the call had reached Home Assistant
    r = flash(js, f"""
        hass.callError = {{ code: 3, message: 'Connection lost' }};
        vm.flashFirmware();
        {then}
        await settle();
        R.status = vm.flashStatus;
    """)
    assert r["status"] == status


@pytest.mark.parametrize("outcome", ["line", "silence"])
async def test_flash_elsewhere_after_bootloader_switch_reloads(js, outcome):
    r = flash(js, f"""
        vm.switchToUsbBootloader();
        update(true, 50);
        line('{DONE}');
        update(false, null);
        update(true, 10);  // from the update card of Home Assistant
        update(false, null);
        if ('{outcome}' === 'line') line('{DONE}'); else fire(15000);
        fire(5000);
    """)
    assert r["reloads"] == 1


async def test_switching_device_forgets_the_flash(js):
    r = flash(js, """
        vm.flashFirmware();
        update(true, 40);
        update(false, null);
        vm.selectedDevice = 'emontx4';
        vm.switchDevice();
        R.state = state();
        R.flashTimers = pending().filter(function (ms) { return ms === 15000 || ms === 30000; });
        update(false, null);  // the other device is idle
        R.after = pending().indexOf(15000);

        vm.flashFirmware();
        vm.selectedDevice = 'emonwifi';
        vm.switchDevice();
        R.started = pending().indexOf(30000);
    """)
    assert r["state"] == [False, None, 0, ""]
    assert r["flashTimers"] == []
    assert r["after"] == -1
    assert r["started"] == -1


async def test_leaving_the_page_stops_the_flash_timers(js):
    r = flash(js, """
        vm.flashFirmware();
        vm.leavePage();
        R.started = pending();
        vm.flashFirmware();
        update(true, 40);
        update(false, null);
        vm.leavePage();
        R.ended = pending();
        vm.flashFirmware();
        line('ESPHome: firmware update done');
        vm.leavePage();
        R.reload = pending();
    """)
    assert r["started"] == []
    assert r["ended"] == []
    assert r["reload"] == []


@pytest.mark.parametrize(
    "update_entity_id, hardware, shown",
    [
        ("update.emonwifi_emontx_firmware", "emonPi3", True),
        ("update.emonwifi_emontx_firmware", "emonTx4", False),
        ("update.emonwifi_emontx_firmware", "", False),
        (None, "emonPi3", False),
    ],
)
async def test_firmware_tab_needs_the_update_entity(
    js, update_entity_id, hardware, shown
):
    r = js(f"""
        var vm = makeVm();
        vm.devices = [{{ name: 'emonwifi', state: 'ready',
                        update_entity_id: {json.dumps(update_entity_id)} }}];
        vm.device.hardware = '{hardware}';
        vm.activeTab = 'firmware';
        R.shown = [vm.showFirmwareTab, vm.visibleTab];
        vm.activeTab = 'terminal';
        R.other = vm.visibleTab;
    """)
    assert r["shown"] == [shown, "firmware" if shown else "config"]
    assert r["other"] == "terminal"


# The transport: the port subscription and the commands of websocket.py

EN = json.loads((MIXINS.parent / "i18n" / "en.json").read_text(encoding="utf-8"))
PORT_TEXTS = json.dumps(EN.get("port"))
PAUSED = "ESPHome: the port is paused, commands are dropped"


def logged(result: dict, message: str) -> list[str]:
    """Return the types under which a message is in the log."""
    return [
        kind for text, kind in zip(result["logs"], result["types"]) if text == message
    ]


async def test_port_status_drives_connection(js):
    r = js("""
        var vm = makeVm();
        vm.handlePortMessage({ type: 'status', connected: false, reason: null });
        R.before = [vm.emontxConnected, timers.length];
        vm.handlePortMessage({ type: 'status', connected: true, reason: null });
        vm.handlePortMessage({ type: 'status', connected: true, reason: null });
        R.up = vm.emontxConnected;
        R.delays = delays.slice();
        timers[0]();
        await settle();
        R.sent = vm.sent.slice();
        vm.handlePortMessage({ type: 'status', connected: false, reason: 'lost' });
        R.down = vm.emontxConnected;
    """)
    assert r["before"] == [False, 0]
    assert r["up"] is True
    assert r["delays"] == [1000]
    assert r["sent"] == ["l"]
    assert r["down"] is False


async def test_lost_port_cancels_the_pending_load(js):
    r = js("""
        var vm = makeVm();
        vm.handlePortMessage({ type: 'status', connected: true, reason: null });
        vm.handlePortMessage({ type: 'status', connected: false, reason: 'lost' });
        R.pending = pending();
    """)
    assert 1000 not in r["pending"]  # the delay before the load


async def test_port_line_reaches_the_parser(js):
    r = js("""
        var vm = makeVm();
        vm.handlePortMessage({ type: 'line', line: 'version = 1.2.1' });
        R.version = vm.device.firmware_version;
    """)
    assert r["version"] == "1.2.1"


@pytest.mark.parametrize(
    "line",
    [
        PAUSED,
        "ESPHome: firmware update done",
        "ESPHome: firmware update failed: Locked (unlock with unsaved changes)",
    ],
)
async def test_esphome_notice_is_not_device_output(js, line):
    r = js(f"""
        var vm = makeVm();
        vm.t.port = {PORT_TEXTS};
        var state = function () {{
            return JSON.stringify([vm.device, vm.liveData, vm.hasUnsavedChanges, vm.deviceLocked]);
        }};
        var before = state();
        vm.waitForResponse('ESPHome').then(function () {{ R.answered = true; }});
        vm.handlePortMessage({{ type: 'line', line: {json.dumps(line)} }});
        await settle();
        R.same = before === state();
        R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert r["same"] is True
    assert "answered" not in r
    assert "RX: " + line in r["logs"]
    warnings = [t for t, kind in zip(r["logs"], r["types"]) if kind == "warning"]
    assert warnings == ([EN["port"]["paused"]] if line == PAUSED else [])


@pytest.mark.parametrize(
    "code", ["not_open", "invalid_command", "confirmation_refused"]
)
async def test_transmit_error_is_logged(js, code):
    r = js(f"""
        var vm = makeVm();
        vm.t.port = {PORT_TEXTS};
        vm.hass = makeHass();
        vm.hass.callError = {{ code: {json.dumps(code)}, message: 'from the backend' }};
        vm.transmit = ConfigCommandsMixin.methods.transmit.bind(vm);
        vm.transmit('y');
        await settle();
        R.calls = vm.hass.calls; R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert r["calls"] == [
        {"type": "emontx_config/send_command", "device": "emonwifi", "command": "y"}
    ]
    assert logged(r, EN["port"]["errors"][code]) == ["error"]


async def test_transmit_error_is_logged_on_websocket(js):
    r = js(f"""
        var vm = makeVm();
        vm.t.port = {PORT_TEXTS};
        vm.ws = makeWs();
        vm.transmit = ConfigCommandsMixin.methods.transmit.bind(vm);
        vm.transmit('l');
        vm.transmit('v');
        vm.handleWsMessage({{ id: 1, type: 'result', success: true, result: null }});
        vm.handleWsMessage({{ id: 2, type: 'result', success: false,
                              error: {{ code: 'not_open', message: 'no' }} }});
        R.sent = vm.ws.sent; R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert r["sent"][0] == {
        "id": 1,
        "type": "emontx_config/send_command",
        "device": "emonwifi",
        "command": "l",
    }
    assert logged(r, EN["port"]["errors"]["not_open"]) == ["error"]


async def test_switching_device_moves_the_subscription(js):
    r = js("""
        var vm = makeVm();
        vm.hass = makeHass();
        vm.deviceName = '';
        vm.subscribePort();
        var first = vm.hass.subscriptions[0];
        R.message = first.message;
        R.deviceName = vm.deviceName;
        first.accept();
        await settle();
        first.callback({ type: 'line', line: 'version = 1.2.1' });
        R.version = vm.device.firmware_version;

        vm.selectedDevice = 'emontx4';
        vm.subscribePort();
        R.oldGone = first.unsubscribed;  // at once: the page may be closing
        first.callback({ type: 'line', line: 'version = 9.9.9' });
        R.versionAfter = vm.device.firmware_version;
        R.second = vm.hass.subscriptions[1].message.device;

        // Left before Home Assistant answered: unsubscribed when it does
        var second = vm.hass.subscriptions[1];
        vm.unsubscribePort();
        second.accept();
        await settle();
        R.lateGone = second.unsubscribed;
    """)
    assert r["message"] == {"type": "emontx_config/subscribe_port", "device": "emonwifi"}
    assert r["deviceName"] == "emonwifi"
    assert r["version"] == "1.2.1"
    assert r["oldGone"] is True
    assert r["versionAfter"] == "1.2.1"
    assert r["second"] == "emontx4"
    assert r["lateGone"] is True


async def test_device_that_is_not_ready(js):
    r = js("""
        var vm = makeVm();
        vm.hass = makeHass();
        vm.emontxConnected = true;
        vm.subscribePort();
        vm.hass.subscriptions[0].refuse({ code: 'not_found', message: 'not ready' });
        await settle();
        R.connected = vm.emontxConnected; R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert r["connected"] is False
    assert logged(r, "not ready") == ["error"]


async def test_websocket_subscription_is_matched_by_id(js):
    r = js("""
        var vm = makeVm();
        vm.ws = makeWs();
        vm.handleWsMessage({ type: 'auth_ok' });
        var line = function (id, version) {
            vm.handleWsMessage({ id: id, type: 'event',
                                 event: { type: 'line', line: 'version = ' + version } });
        };
        line(1, '1.2.1');
        line(7, '7.7.7');
        R.version = vm.device.firmware_version;
        vm.selectedDevice = 'emontx4';
        vm.subscribePort();
        line(1, '9.9.9');
        R.versionAfter = vm.device.firmware_version;
        vm.handleWsMessage({ id: 4, type: 'result', success: false,
                             error: { code: 'not_found', message: 'not ready' } });
        R.sent = vm.ws.sent; R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert r["version"] == "1.2.1"
    assert r["versionAfter"] == "1.2.1"
    assert r["sent"] == [
        {"id": 1, "type": "emontx_config/subscribe_port", "device": "emonwifi"},
        {"id": 2, "type": "emontx_config/list_devices"},
        {"id": 3, "type": "unsubscribe_events", "subscription": 1},
        {"id": 4, "type": "emontx_config/subscribe_port", "device": "emontx4"},
        {"id": 5, "type": "emontx_config/list_devices"},
    ]
    assert logged(r, "not ready") == ["error"]


async def test_closed_session_is_subscribed_again(js):
    r = js("""
        var vm = makeVm();
        vm.hass = makeHass();
        vm.subscribePort();
        var first = vm.hass.subscriptions[0];
        first.accept();
        await settle();
        first.callback({ type: 'status', connected: true, reason: null });
        first.callback({ type: 'status', connected: false, reason: 'closed' });
        R.connected = vm.emontxConnected;
        R.gone = first.unsubscribed;
        R.pending = delays.filter(function (ms, i) { return timers[i]; });
        timers[timers.length - 1]();
        R.count = vm.hass.subscriptions.length;

        // Leaving during the wait cancels it
        vm.hass.subscriptions[1].callback({ type: 'status', connected: false, reason: 'closed' });
        vm.unsubscribePort();
        R.left = timers.filter(Boolean).length;
    """)
    assert r["connected"] is False
    assert r["gone"] is True
    assert r["pending"] == [5000]
    assert r["count"] == 2
    assert r["left"] == 0


async def test_refused_resubscription_after_a_reconnect(js):
    """The browser reconnects before the ESP is back."""
    r = js("""
        var vm = makeVm();
        var hass = makeHass();
        vm.loadChannelNames = function () {};
        globalThis.Vue = { markRaw: function (o) { return o; } };
        globalThis.window = { parent: { document: {
            querySelector: function () { return { hass: hass }; } } } };
        vm.initHassConnection();
        delete globalThis.Vue;
        delete globalThis.window;

        var first = hass.subscriptions[0];
        R.options = first.options;
        first.accept();
        await settle();
        first.callback({ type: 'status', connected: true, reason: null });

        hass.connection.fire('disconnected');
        R.afterDrop = [vm.emontxConnected, vm.emontxStatus, first.unsubscribed,
                       timers.filter(Boolean).length];

        hass.connection.fire('ready');
        R.count = hass.subscriptions.length;
        vm.emontxConnected = true;  // whatever was left over
        vm.emontxStatus = 'Connected';
        hass.subscriptions[1].refuse({ code: 'not_found', message: 'not ready' });
        await settle();
        R.refused = [vm.emontxConnected, vm.emontxStatus];
        R.logs = vm.logs; R.types = vm.logTypes;

        vm.leavePage();
        R.listeners = (hass.listeners.ready || []).length + (hass.listeners.disconnected || []).length;
        hass.connection.fire('ready');
        R.countAfterLeaving = hass.subscriptions.length;
    """)
    assert r["options"] == {"resubscribe": False}
    assert r["afterDrop"] == [False, "Disconnected", True, 0]
    assert r["count"] == 2
    assert r["refused"] == [False, "Disconnected"]
    assert logged(r, "not ready") == ["error"]
    assert r["listeners"] == 0
    assert r["countAfterLeaving"] == 2


async def test_command_sent_while_the_connection_is_lost(js):
    """The library then rejects with the whole result message."""
    r = js(f"""
        var vm = makeVm();
        vm.t.port = {PORT_TEXTS};
        vm.hass = makeHass();
        vm.hass.callError = {{ type: 'result', success: false,
                               error: {{ code: 3, message: 'Connection lost' }} }};
        vm.transmit = ConfigCommandsMixin.methods.transmit.bind(vm);
        vm.transmit('l');
        await settle();
        R.logs = vm.logs; R.types = vm.logTypes;
    """)
    assert logged(r, "Connection lost") == ["error"]


# A panel with a hass whose list_devices answers what the scenario sets
DEVICES_SETUP = """
    var vm = makeVm();
    var hass = makeHass();
    vm.hass = hass;
    var dev = function (name, state) { return { name: name, state: state }; };
    var lists = function () {
        return hass.calls.filter(function (c) { return c.type === 'emontx_config/list_devices'; }).length;
    };
    var polls = function () { return delays.filter(function (ms, i) { return timers[i]; }); };
    var fire = async function () {
        var i = timers.length - 1;
        while (i >= 0 && !timers[i]) i--;
        var fn = timers[i]; timers[i] = null; fn();
        await settle();
    };
"""

KEY = "emontx_selected_device"


async def test_stored_device_stays_selected_when_offline(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        hass.devices = [dev('emontx4', 'ready'), dev('emonwifi', 'offline')];
        await vm.discoverDevices();
        R.selected = vm.selectedDevice; R.stored = localStorage.getItem('{KEY}');
        R.notice = vm.deviceNotice; R.subs = hass.subscriptions.length;

        // Not even in the list: still selected
        hass.devices = [dev('emontx4', 'ready')];
        await vm.discoverDevices();
        R.absent = [vm.selectedDevice, vm.deviceNotice, hass.subscriptions.length];
    """)
    assert r["selected"] == "emonwifi"
    assert r["stored"] == "emonwifi"
    assert r["notice"] == "offline"
    assert r["subs"] == 0
    assert r["absent"] == ["emonwifi", "none", 0]


async def test_first_ready_device_is_selected_without_stored_one(js):
    r = js(DEVICES_SETUP + f"""
        vm.selectedDevice = '';
        vm.subscribePort();  // as on connecting, before the list is known
        R.before = [hass.subscriptions.length, vm.deviceNotice];
        hass.devices = [dev('a_old', 'old_config'), dev('emontx4', 'ready'), dev('emonwifi', 'ready')];
        await vm.discoverDevices();
        R.selected = vm.selectedDevice; R.stored = localStorage.getItem('{KEY}');
        R.notice = vm.deviceNotice;
        R.subs = hass.subscriptions.map(function (s) {{ return s.message.device; }});
        R.polls = polls();
    """)
    assert r["before"] == [0, None]
    assert r["selected"] == "emontx4"
    assert r["stored"] == "emontx4"
    assert r["notice"] is None
    assert r["subs"] == ["emontx4"]
    assert r["polls"] == []


async def test_without_stored_or_ready_device_the_first_one_is_explained(js):
    """A 1.x user opening 2.0: the old configuration must be named."""
    r = js(DEVICES_SETUP + f"""
        vm.selectedDevice = '';
        hass.devices = [dev('emonwifi', 'old_config')];
        await vm.discoverDevices();
        R.first = [vm.selectedDevice, vm.deviceNotice, localStorage.getItem('{KEY}'),
                   hass.subscriptions.length];
        hass.devices = [dev('emonwifi', 'ready')];
        await fire();
        R.then = [vm.selectedDevice, vm.deviceNotice, localStorage.getItem('{KEY}'),
                  hass.subscriptions.length];
    """)
    assert r["first"] == ["emonwifi", "old_config", None, 0]
    assert r["then"] == ["emonwifi", None, "emonwifi", 1]


async def test_notice_kinds(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        R.unknown = vm.deviceNotice;
        var kind = async function (list) {{
            hass.devices = list;
            await vm.discoverDevices();
            return vm.deviceNotice;
        }};
        R.ready = await kind([dev('emonwifi', 'ready')]);
        R.old = await kind([dev('emonwifi', 'old_config')]);
        R.offline = await kind([dev('emonwifi', 'offline')]);
        R.empty = await kind([]);
        R.absent = await kind([dev('emontx4', 'ready')]);
    """)
    assert r == {
        "unknown": None,
        "ready": None,
        "old": "old_config",
        "offline": "offline",
        "empty": "none",
        "absent": "none",
    }


async def test_polling_until_the_device_is_ready(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        vm.subscribePort();
        var first = hass.subscriptions[0];
        first.accept();
        vm.emontxConnected = true;
        hass.devices = [dev('emonwifi', 'offline')];
        await vm.discoverDevices();
        await settle();
        R.left = [first.unsubscribed, vm.emontxConnected];
        R.polls = polls();
        await fire();
        R.still = [lists(), polls()];
        hass.devices = [dev('emonwifi', 'ready')];
        await fire();
        R.ready = [vm.deviceNotice, hass.subscriptions.length, polls()];
        await vm.discoverDevices();
        R.again = hass.subscriptions.length;
    """)
    assert r["left"] == [True, False]
    assert r["polls"] == [5000]
    assert r["still"] == [2, [5000]]
    assert r["ready"] == [None, 2, []]
    assert r["again"] == 2


@pytest.mark.parametrize("reason", ["lost", "unavailable"])
async def test_lost_port_hands_over_to_the_notice_and_back(js, reason):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        vm.subscribePort();
        var first = hass.subscriptions[0];
        first.accept();
        await settle();
        hass.devices = [dev('emonwifi', 'offline')];
        first.callback({{ type: 'status', connected: false, reason: '{reason}' }});
        await settle();
        R.lost = [vm.deviceNotice, first.unsubscribed, polls()];
        hass.devices = [dev('emonwifi', 'ready')];
        await fire();
        R.back = [vm.deviceNotice, hass.subscriptions.length, polls()];
        var second = hass.subscriptions[1];
        second.accept();
        second.callback({{ type: 'status', connected: true, reason: null }});
        R.connected = vm.emontxConnected;
    """)
    assert r["lost"] == ["offline", True, [5000]]
    assert r["back"] == [None, 2, []]
    assert r["connected"] is True


async def test_lost_port_of_a_device_still_ready_keeps_the_subscription(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        vm.subscribePort();
        var first = hass.subscriptions[0];
        first.accept();
        await settle();
        hass.devices = [dev('emonwifi', 'ready')];
        first.callback({{ type: 'status', connected: false, reason: 'lost' }});
        await settle();
        R.result = [lists(), hass.subscriptions.length, first.unsubscribed, polls()];
    """)
    assert r["result"] == [1, 1, False, []]


@pytest.mark.parametrize(
    "trigger",
    [
        "await vm.discoverDevices();",
        "vm.handlePortMessage({ type: 'status', connected: true, reason: null });",
    ],
)
async def test_hass_snapshot_is_refreshed(js, trigger):
    # The flash action of a device reflashed with the panel open is only in the new one
    r = js(DEVICES_SETUP + f"""
        var fresh = makeHass();
        fresh.devices = [dev('emonwifi', 'ready')];
        hass.devices = fresh.devices;
        globalThis.Vue = {{ markRaw: function (o) {{ o.raw = true; return o; }} }};
        globalThis.window = {{ parent: {{ document: {{
            querySelector: function () {{ return {{ hass: fresh }}; }} }} }} }};
        {trigger}
        await settle();
        delete globalThis.Vue;
        delete globalThis.window;
        R.fresh = [vm.hass === fresh, !!vm.hass.raw];
    """)
    assert r["fresh"] == [True, True]


async def test_refused_subscription_hands_over_to_the_notice(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        hass.devices = [dev('emonwifi', 'offline')];
        vm.subscribePort();
        hass.subscriptions[0].refuse({{ code: 'not_found', message: 'not ready' }});
        await settle();
        R.result = [lists(), vm.deviceNotice, polls()];
    """)
    assert r["result"] == [1, "offline", [5000]]


async def test_refused_subscription_of_a_ready_device_is_retried_later(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        hass.devices = [dev('emonwifi', 'ready')];
        vm.subscribePort();
        hass.subscriptions[0].refuse({{ code: 'not_found', message: 'not ready' }});
        await settle();
        R.atOnce = [hass.subscriptions.length, polls()];
        await fire();
        R.later = [hass.subscriptions.length, polls()];
    """)
    assert r["atOnce"] == [1, [5000]]
    assert r["later"] == [2, []]


async def test_failed_device_list_is_asked_again(js):
    r = js(DEVICES_SETUP + """
        vm.selectedDevice = '';
        hass.callError = { code: 'not_found', message: 'No config entry found' };
        await vm.discoverDevices();
        R.failed = [vm.deviceNotice, polls()];
        hass.callError = null;
        hass.devices = [dev('emonwifi', 'ready')];
        await fire();
        R.then = [vm.selectedDevice, hass.subscriptions.length, polls()];
    """)
    assert r["failed"] == [None, [5000]]
    assert r["then"] == ["emonwifi", 1, []]


async def test_choosing_a_device_in_the_dropdown(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        hass.devices = [dev('emontx4', 'offline'), dev('emonwifi', 'ready')];
        await vm.discoverDevices();
        vm.subscribePort();
        var first = hass.subscriptions[0];
        first.accept();
        await settle();

        vm.selectedDevice = 'emontx4';
        vm.switchDevice();
        await settle();
        R.offline = [localStorage.getItem('{KEY}'), vm.deviceNotice, first.unsubscribed,
                     hass.subscriptions.length, polls()];

        vm.selectedDevice = 'emonwifi';
        vm.switchDevice();
        await settle();
        R.back = [vm.deviceNotice, hass.subscriptions.length, polls()];
    """)
    assert r["offline"] == ["emontx4", "offline", True, 1, [5000]]
    assert r["back"] == [None, 2, []]


async def test_leaving_the_page_stops_polling(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        hass.devices = [dev('emonwifi', 'offline')];
        await vm.discoverDevices();
        vm.leavePage();
        R.polls = polls();

        // An answer still on its way changes nothing any more
        hass.devices = [dev('emonwifi', 'ready')];
        var pending = vm.discoverDevices();
        vm.leavePage();
        await pending;
        R.after = [hass.subscriptions.length, polls()];
    """)
    assert r["polls"] == []
    assert r["after"] == [0, []]


async def test_dropdown_names_the_state(js):
    r = js(DEVICES_SETUP + f"""
        vm.t.deviceNotice = {{ states: {{ offline: 'off-line', old_config: 'old one' }} }};
        localStorage.setItem('{KEY}', 'emonwifi');
        vm.selectedDevice = 'emonwifi';
        R.before = vm.deviceOptions;
        hass.devices = [dev('a', 'old_config'), dev('b', 'offline'), dev('c', 'ready')];
        await vm.discoverDevices();
        R.options = vm.deviceOptions;
    """)
    assert r["before"] == [{"name": "emonwifi", "label": "emonwifi"}]
    assert r["options"] == [
        {"name": "emonwifi", "label": "emonwifi"},
        {"name": "a", "label": "a (old one)"},
        {"name": "b", "label": "b (off-line)"},
        {"name": "c", "label": "c"},
    ]


# The raw WebSocket fallback: no hass object, results matched by message id
WS_SETUP = DEVICES_SETUP + """
    vm.hass = null;
    var ws = makeWs();
    var answer = async function (id, list) {
        vm.handleWsMessage({ id: id, type: 'result', success: true, result: { devices: list } });
        await settle();
    };
    var sent = function () {
        return ws.sent.map(function (m) { return [m.id, m.type.replace('emontx_config/', '')]; });
    };
"""


async def test_websocket_path_finds_a_device_without_stored_one(js):
    r = js(WS_SETUP + f"""
        vm.selectedDevice = '';
        vm.ws = ws;
        await vm.discoverDevices();  // not authenticated yet: auth_ok starts it
        R.before = [sent(), polls()];
        vm.handleWsMessage({{ type: 'auth_ok' }});
        await answer(1, [dev('emonwifi', 'old_config')]);
        R.old = [vm.selectedDevice, vm.deviceNotice, polls()];
        await fire();
        await answer(2, [dev('emonwifi', 'ready')]);
        R.sent = sent(); R.ready = [vm.deviceNotice, localStorage.getItem('{KEY}'), polls()];
    """)
    assert r["before"] == [[], []]
    assert r["old"] == ["emonwifi", "old_config", [5000]]
    assert r["sent"] == [[1, "list_devices"], [2, "list_devices"], [3, "subscribe_port"]]
    assert r["ready"] == [None, "emonwifi", []]


async def test_websocket_path_recovers_from_a_refused_subscription(js):
    r = js(WS_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        vm.ws = ws;
        vm.handleWsMessage({{ type: 'auth_ok' }});
        vm.handleWsMessage({{ id: 1, type: 'result', success: false,
                              error: {{ code: 'not_found', message: 'not ready' }} }});
        await settle();
        await answer(3, [dev('emonwifi', 'offline')]);
        R.offline = [vm.deviceNotice, polls()];
        await answer(2, [dev('emonwifi', 'ready')]);  // overtaken by request 3
        R.stale = vm.deviceNotice;
        await fire();
        await answer(4, [dev('emonwifi', 'ready')]);
        R.sent = sent(); R.ready = [vm.deviceNotice, polls()];
    """)
    assert r["offline"] == ["offline", [5000]]
    assert r["stale"] == "offline"
    assert r["sent"] == [
        [1, "subscribe_port"],
        [2, "list_devices"],
        [3, "list_devices"],
        [4, "list_devices"],
        [5, "subscribe_port"],
    ]
    assert r["ready"] == [None, []]


async def test_closed_websocket_rejects_the_pending_device_list(js):
    r = js(WS_SETUP + """
        vm.selectedDevice = '';
        globalThis.WebSocket = function () { return ws; };
        globalThis.window = { location: { protocol: 'http:', host: 'ha' } };
        vm.connectWebSocket();
        delete globalThis.WebSocket;
        delete globalThis.window;
        vm.handleWsMessage({ type: 'auth_ok' });
        var rejected = false;
        vm.callBackend({ type: 'emontx_config/list_devices' })
            .catch(function () { rejected = true; });
        ws.onclose();
        await settle();
        R.rejected = rejected;
        R.pending = vm._requests.size;
        // The retry finds no connection and leaves it to auth_ok
        var count = ws.sent.length;
        await vm.discoverDevices();
        R.quiet = [ws.sent.length === count, vm.deviceNotice];
    """)
    assert r["rejected"] is True
    assert r["pending"] == 0
    assert r["quiet"] == [True, None]


async def test_notice_closes_the_dialogs_that_send_commands(js):
    r = js(DEVICES_SETUP + f"""
        localStorage.setItem('{KEY}', 'emonwifi');
        var flags = ['showLockConfirm', 'showRebootConfirm', 'showZeroConfirm',
                     'showRfPowerWarning', 'showIndividualZeroModal', 'showSetAccumulatorModal',
                     'showBulkCtModal', 'showAutoCalibration'];
        var open = function () {{ flags.forEach(function (f) {{ vm[f] = true; }}); }};
        var still = function () {{ return flags.filter(function (f) {{ return vm[f]; }}); }};
        open();
        hass.devices = [dev('emonwifi', 'ready')];
        await vm.discoverDevices();
        R.ready = still().length;
        hass.devices = [dev('emonwifi', 'offline')];
        await vm.discoverDevices();
        R.offline = still();
        R.sent = vm.sent;
    """)
    assert r["ready"] == 8
    assert r["offline"] == []
    assert r["sent"] == []


async def test_no_switch_to_no_device_is_logged(js):
    r = js(DEVICES_SETUP + """
        vm.selectedDevice = '';
        hass.devices = [dev('emonwifi', 'offline')];
        await vm.discoverDevices();
        hass.devices = [];
        await vm.discoverDevices();
        R.state = [vm.selectedDevice, vm.deviceNotice];
        R.logs = vm.logs.filter(function (l) { return l.indexOf('Switched') === 0; });
    """)
    assert r["state"] == ["", "none"]
    assert r["logs"] == ["Switched to device: emonwifi"]
