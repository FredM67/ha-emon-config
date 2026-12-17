// Test harness for the panel's mixins, run in V8 by test_frontend.py.
// Builds a fake Vue instance from the real mixins, with the real command queue;
// only the transmission (transmit) is stubbed. Timers never fire (a timeout that
// would fire in the browser shows up as a promise that never settles), except the
// queue's gap between commands, which runs at once.
var timers = [];
function setTimeout(fn, ms) {
    if (ms === COMMAND_GAP_MS) { Promise.resolve().then(fn); return 0; }
    timers.push(fn); return timers.length;
}
function clearTimeout(id) { if (id) timers[id - 1] = null; }
// Let queued commands and promise chains run (they need several microtask turns)
async function settle() { for (var i = 0; i < 50; i++) { await Promise.resolve(); } }
var console = { log: function () {}, error: function () {}, warn: function () {} };

function makeVm() {
    var vm = {
        selectedDevice: 'emonwifi', deviceName: 'emonwifi', sent: [], logs: [],
        pendingResponse: null, pendingListEnd: null, pendingCalibration: null,
        upgradeRequired: false, configReceived: false, hasUnsavedChanges: false,
        deviceLocked: null, liveData: {},
        t: { liveData: { groups: { V: 'Voltage', T: 'Temp' } }, config: {} },
        channelNames: { ct: {}, voltage: {}, opa: {}, temp: {} },
        device: {
            hardware: 'emonPi3',
            vchannels: [{ active: true, vcal: 100, vphase: 0 }],
            ichannels: [{ active: true, ical: 20, ilead: 0, vchan1: 1, vchan2: 1 }],
            opa: [{ func: 'p', period: 100 }],
            tempSensors: [], savedTempSensors: [],
            rfNode: 17, rfGroup: 210, rfPower: 20, datalog: 10,
            vcal: '', pulse: false, pulsePeriod: ''
        },
        $set: function (o, k, v) { o[k] = v; },
        log: function (m) { this.logs.push(m); },
        transmit: function (c) { this.sent.push(c); },
        canTransmit: function () { return true; },
        failedCtIndices: [], failedCtFields: [], failedCtMessages: {}, failedVcalIndices: [],
        failedVcalMessages: {}, failedOpaIndices: [], failedOpaMessages: {}, originalDevice: null,
        populateChannels: function () {},
        checkFirmwareUpdate: function () {},
        syncOriginalTempSensors: function () {}
    };
    [DataParserMixin, ConfigCommandsMixin, YamlGeneratorMixin].forEach(function (mx) {
        Object.keys(mx.methods).forEach(function (k) {
            if (!(k in vm)) vm[k] = mx.methods[k].bind(vm);
        });
    });
    return vm;
}

function feed(vm, lines) {
    lines.forEach(function (l) { vm.handleEmontxData({ device_id: 'emonwifi', line: l }); });
}

// Scenario results, read back by Python after the microtasks have run
var R = {};
