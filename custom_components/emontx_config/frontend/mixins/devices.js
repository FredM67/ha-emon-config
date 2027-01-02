/**
 * Devices Mixin
 * The device list (emontx_config/list_devices), the selected device and what is
 * shown instead of the tabs while it cannot be used
 */

const SELECTED_DEVICE_KEY = 'emontx_selected_device';

// Wait before asking again while the selected device is not ready
const DEVICE_POLL_MS = 5000;

const DevicesMixin = {
    computed: {
        // null = the tabs are shown, also while the list is not known yet
        deviceNotice() {
            if (!this.devicesLoaded) return null;
            const device = this.devices.find(d => d.name === this.selectedDevice);
            if (!device) return 'none';
            return device.state === 'ready' ? null : device.state;
        },

        // Every device of the list, and the selected one if it is not in it
        deviceOptions() {
            const options = this.devices.map(d => ({
                name: d.name,
                label: d.state === 'ready' ? d.name : `${d.name} (${this.t.deviceNotice.states[d.state]})`
            }));
            const selected = this.selectedDevice;
            if (selected && !options.some(o => o.name === selected)) {
                options.unshift({ name: selected, label: selected });
            }
            return options;
        }
    },

    methods: {
        async discoverDevices() {
            this.stopPolling();
            if (!this.hass && !this.wsConnected) {
                // Not connected yet. On the WebSocket path auth_ok starts the discovery
                if (!this.ws) this._pollTimer = setTimeout(() => this.discoverDevices(), 500);
                return;
            }

            // Only the answer to the latest request counts
            const request = this._listRequest;
            let devices;
            try {
                ({ devices } = await this.callBackend({ type: 'emontx_config/list_devices' }));
            } catch (e) {
                console.error('Error discovering devices:', e);
                if (request === this._listRequest && !this._portSubscription) {
                    this.pollLater(() => this.discoverDevices());
                }
                return;
            }
            if (request !== this._listRequest) return;
            // A device that has just appeared may have added actions (flash)
            this.refreshHass();

            const hadNotice = this.deviceNotice !== null;
            this.devices = devices;
            this.devicesLoaded = true;
            const changed = this.selectDefaultDevice();

            if (this.deviceNotice) {
                this.closeModals();
                this.unsubscribePort();
                this.emontxConnected = false;
                this.emontxStatus = 'Disconnected';
                this.pollLater(() => this.discoverDevices());
            } else if (!this._portSubscription) {
                if (changed || hadNotice) {
                    this.subscribePort();
                } else {
                    // Listed as ready, yet the subscription was refused
                    this.pollLater(() => {
                        // A reconnect may have subscribed meanwhile
                        if (!this._portSubscription) this.subscribePort();
                    });
                }
            }
        },

        // A dialog opened while the device could be used must not send to it now.
        // The two with a running operation stay open in the background (panel.html
        // hides them under a notice)
        closeModals() {
            this.cancelLock();
            this.cancelReboot();
            this.cancelZero();
            this.cancelRfPower();
            this.cancelIndividualZero();
            this.cancelSetAccumulator();
            this.closeBulkModal();
            this.closeAutoCalibration();
        },

        // With no device stored in the browser: the first ready one, which is then
        // stored. Without a ready one the first is only shown, so that its notice
        // says what to do. A stored device is never replaced.
        selectDefaultDevice() {
            if (localStorage.getItem(SELECTED_DEVICE_KEY)) return false;
            const ready = this.devices.find(d => d.state === 'ready');
            const device = ready || this.devices[0];
            const name = device ? device.name : '';
            if (ready) localStorage.setItem(SELECTED_DEVICE_KEY, name);
            if (name === this.selectedDevice) return false;
            this.selectedDevice = name;
            this.showSelectedDevice();
            return true;
        },

        // The user chose a device in the dropdown
        switchDevice() {
            localStorage.setItem(SELECTED_DEVICE_KEY, this.selectedDevice);
            this.stopPolling();
            this.showSelectedDevice();
            this.subscribePort();
            if (this.deviceNotice) this.discoverDevices();
        },

        // Drop what is known about the previous device
        showSelectedDevice() {
            this.deviceName = this.selectedDevice;
            this.configReceived = false;
            this.upgradeRequired = false;
            this.noResponse = false;
            this.originalDevice = null;
            this.emontxConnected = false;
            this.liveData = {};
            this.hasUnsavedChanges = false;
            this.deviceLocked = null;
            // A flash, running or ended, belongs to the previous device
            this.resetFlash();
            this.updateChannelNamesForDevice();
            if (this.selectedDevice) this.log(`Switched to device: ${this.selectedDevice}`, 'info');
        },

        pollLater(fn) {
            clearTimeout(this._pollTimer);
            this._pollTimer = setTimeout(fn, DEVICE_POLL_MS);
        },

        // Also forgets a list that is still on its way
        stopPolling() {
            clearTimeout(this._pollTimer);
            this._listRequest = (this._listRequest || 0) + 1;
        }
    }
};
