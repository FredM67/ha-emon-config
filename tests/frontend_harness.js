// Test harness for the panel's mixins, run in V8 by test_frontend.py.
// Builds a fake Vue instance from the real mixins, with the real command queue;
// only the transmission (transmit) is stubbed. Timers never fire (a timeout that
// would fire in the browser shows up as a promise that never settles), except the
// queue's gap between commands, which runs at once.
var timers = [];
var delays = [];  // the ms of each timer, by the same index
function setTimeout(fn, ms) {
    if (ms === COMMAND_GAP_MS) { Promise.resolve().then(fn); return 0; }
    delays.push(ms); timers.push(fn); return timers.length;
}
function clearTimeout(id) { if (id) timers[id - 1] = null; }
// The ms of the timers still waiting
function pending() { return delays.filter(function (ms, i) { return timers[i]; }); }
// Let the waiting timer of that many ms run out
function fire(ms) {
    var i = delays.findIndex(function (d, n) { return d === ms && timers[n]; });
    if (i < 0) throw new Error('no timer of ' + ms + ' ms is waiting');
    var fn = timers[i];
    timers[i] = null;
    fn();
}
// Let queued commands and promise chains run (they need several microtask turns)
async function settle() { for (var i = 0; i < 50; i++) { await Promise.resolve(); } }
// The iframe's localStorage; each makeVm starts with an empty one
var stored = {};
var localStorage = {
    getItem: function (k) { return k in stored ? stored[k] : null; },
    setItem: function (k, v) { stored[k] = String(v); }
};
var console = { log: function () {}, error: function () {}, warn: function () {} };

function makeVm() {
    stored = {};
    var vm = {
        selectedDevice: 'emonwifi', deviceName: 'emonwifi', sent: [], logs: [], logTypes: [],
        emontxConnected: false, emontxStatus: 'Unknown', wsMessageId: 1,
        pendingResponse: null, pendingListEnd: null, pendingCalibration: null,
        devices: [], devicesLoaded: false, activeTab: 'config',
        flashingFirmware: false, flashStatus: null, flashMessage: '', flashProgress: 0,
        latestFirmwareBinUrl: 'https://example.org/emon32.bin', firmwareReleases: [],
        selectedFirmwareVersion: null, advancedFirmwareMode: false, firmwareDirectUrl: '',
        firmwareUpdateAvailable: true, firmwareLastCheck: 1,
        updateChannelNamesForDevice: function () {},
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
        log: function (m, type) { this.logs.push(m); this.logTypes.push(type || ''); },
        transmit: function (c) { this.sent.push(c); },
        canTransmit: function () { return true; },
        failedCtIndices: [], failedCtFields: [], failedCtMessages: {}, failedVcalIndices: [],
        failedVcalMessages: {}, failedOpaIndices: [], failedOpaMessages: {}, originalDevice: null,
        populateChannels: function () {},
        checkFirmwareUpdate: function () {},
        syncOriginalTempSensors: function () {}
    };
    [ConnectionMixin, DataParserMixin, ConfigCommandsMixin, YamlGeneratorMixin, DevicesMixin, FirmwareUpdateMixin].forEach(function (mx) {
        Object.keys(mx.methods).forEach(function (k) {
            if (!(k in vm)) vm[k] = mx.methods[k].bind(vm);
        });
    });
    [DevicesMixin, FirmwareUpdateMixin].forEach(function (mx) {
        Object.keys(mx.computed || {}).forEach(function (k) {
            Object.defineProperty(vm, k, { get: mx.computed[k].bind(vm) });
        });
    });
    return vm;
}

function feed(vm, lines) {
    lines.forEach(function (l) { vm.handleEmontxData({ line: l }); });
}

// Home Assistant's hass object, as far as the transport uses it. The test decides
// when and how a subscription is answered.
function makeHass() {
    // devices: what list_devices answers
    var hass = {
        subscriptions: [], calls: [], callError: null, listeners: {}, devices: [],
        services_called: []
    };
    hass.callService = function (domain, service, data) {
        hass.services_called.push([domain, service, data]);
        return hass.callError ? Promise.reject(hass.callError) : Promise.resolve();
    };
    hass.connection = {
        addEventListener: function (type, fn) {
            (hass.listeners[type] = hass.listeners[type] || []).push(fn);
        },
        removeEventListener: function (type, fn) {
            hass.listeners[type] = (hass.listeners[type] || []).filter(function (f) { return f !== fn; });
        },
        // 'disconnected' and 'ready' (reconnected), as home-assistant-js-websocket fires them
        fire: function (type) {
            (hass.listeners[type] || []).forEach(function (fn) { fn(hass.connection); });
        },
        subscribeMessage: function (callback, message, options) {
            var sub = { callback: callback, message: message, options: options, unsubscribed: false };
            var promise = new Promise(function (resolve, reject) {
                sub.accept = function () {
                    resolve(function () { sub.unsubscribed = true; return Promise.resolve(); });
                };
                sub.refuse = reject;
            });
            hass.subscriptions.push(sub);
            return promise;
        }
    };
    hass.callWS = function (message) {
        hass.calls.push(message);
        if (hass.callError) return Promise.reject(hass.callError);
        return Promise.resolve(message.type === 'emontx_config/list_devices'
            ? { devices: hass.devices } : null);
    };
    return hass;
}

// The raw WebSocket of the fallback path: records what is sent
function makeWs() {
    var ws = { sent: [] };
    ws.send = function (text) { ws.sent.push(JSON.parse(text)); };
    return ws;
}

// Scenario results, read back by Python after the microtasks have run
var R = {};
