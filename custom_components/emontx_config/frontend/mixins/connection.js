/**
 * Connection Mixin
 * Handles the Home Assistant connection and the subscription to the serial port
 * of the selected device (emontx_config/subscribe_port)
 */

// Wait before subscribing again to a port the integration has closed (reload)
const RESUBSCRIBE_DELAY_MS = 5000;

const ConnectionMixin = {
    methods: {
        // Home Assistant connection
        initHassConnection() {
            this.log('Connecting to Home Assistant...', 'info');

            try {
                if (window.parent && window.parent.document) {
                    const hassObj = window.parent.document.querySelector('home-assistant');
                    if (hassObj && hassObj.hass && hassObj.hass.connection) {
                        // markRaw: Vue 3 must not wrap HA's own object (and its connection) in a proxy
                        this.hass = Vue.markRaw(hassObj.hass);
                        this.log('Connected via parent hass object', 'info');
                        this.wsConnected = true;
                        this.watchHassConnection();
                        this.subscribePort();
                        this.loadChannelNames();
                        return;
                    }
                }
            } catch (e) {
                console.log('Could not get hass from parent:', e);
            }

            this.log('Falling back to WebSocket connection...', 'info');
            this.connectWebSocket();
        },

        connectWebSocket() {
            const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const wsUrl = `${wsProtocol}//${window.location.host}/api/websocket`;
            this.ws = new WebSocket(wsUrl);

            this.ws.onopen = () => {
                this.log('WebSocket connected', 'info');
            };

            this.ws.onmessage = (event) => {
                const msg = JSON.parse(event.data);
                this.handleWsMessage(msg);
            };

            this.ws.onerror = (error) => {
                this.log('WebSocket error', 'error');
                this.wsConnected = false;
            };

            this.ws.onclose = () => {
                this.log('WebSocket closed, reconnecting...', 'error');
                this.wsConnected = false;
                // The subscription ended with the socket; auth_ok makes a new one
                this.unsubscribePort();
                this.emontxConnected = false;
                this.rejectPendingRequests();
                setTimeout(() => this.connectWebSocket(), 5000);
            };
        },

        handleWsMessage(msg) {
            switch (msg.type) {
                case 'auth_required':
                    this.authenticateWebSocket();
                    break;
                case 'auth_ok':
                    this.log('Authenticated with Home Assistant', 'info');
                    this.wsConnected = true;
                    this.subscribePort();
                    this.discoverDevices();
                    break;
                case 'auth_invalid':
                    this.log('Authentication failed', 'error');
                    this.wsConnected = false;
                    break;
                case 'result':
                    this.handleWsResult(msg);
                    break;
                case 'event':
                    if (this._portSubscription && msg.id === this._portSubscription.id) {
                        this.handlePortMessage(msg.event);
                    }
                    break;
            }
        },

        // A request with an answer, over whichever connection there is
        callBackend(message) {
            if (this.hass) return this.hass.callWS(message);
            const id = this.wsMessageId++;
            return new Promise((resolve, reject) => {
                if (!this._requests) this._requests = new Map();
                this._requests.set(id, { resolve, reject });
                this.ws.send(JSON.stringify({ id, ...message }));
            });
        },

        // The socket closed: no answer will come
        rejectPendingRequests() {
            if (!this._requests) return;
            this._requests.forEach(request => request.reject({ message: 'Connection lost' }));
            this._requests.clear();
        },

        handleWsResult(msg) {
            const request = this._requests && this._requests.get(msg.id);
            if (request) {
                this._requests.delete(msg.id);
                if (msg.success) request.resolve(msg.result);
                else request.reject(msg.error);
                return;
            }
            const isCommand = !!this._commandIds && this._commandIds.delete(msg.id);
            if (msg.success) return;
            if (isCommand) {
                this.logSendError(msg.error);
            } else if (this._portSubscription && msg.id === this._portSubscription.id) {
                this.portSubscriptionFailed(msg.error);
            }
        },

        authenticateWebSocket() {
            let token = null;
            try {
                if (window.parent && window.parent.document) {
                    const hassObj = window.parent.document.querySelector('home-assistant');
                    if (hassObj && hassObj.hass && hassObj.hass.auth && hassObj.hass.auth.data) {
                        token = hassObj.hass.auth.data.access_token;
                    }
                }
            } catch (e) {}

            if (token) {
                this.ws.send(JSON.stringify({ type: 'auth', access_token: token }));
            } else {
                this.log('No authentication token available', 'error');
            }
        },

        // hass is a snapshot: its actions and states are those of when it was taken.
        // Take a new one, so that what Vue computes from it follows Home Assistant.
        refreshHass() {
            if (!this.hass) return;
            try {
                const hass = window.parent.document.querySelector('home-assistant').hass;
                if (hass && hass.connection) this.hass = Vue.markRaw(hass);
            } catch (e) {
                console.log('Could not get hass from parent:', e);
            }
        },

        // The library's own resubscribing is off (see subscribePort): a refusal
        // after a reconnect would not reach us. So subscribe again here.
        watchHassConnection() {
            const connection = this.hass.connection;
            const disconnected = () => {
                this.unsubscribePort();
                this.emontxConnected = false;
                this.emontxStatus = 'Disconnected';
            };
            const ready = () => this.subscribePort();
            connection.addEventListener('disconnected', disconnected);
            connection.addEventListener('ready', ready);
            this._unwatchHass = () => {
                connection.removeEventListener('disconnected', disconnected);
                connection.removeEventListener('ready', ready);
            };
        },

        // The page is closing: leave everything held on Home Assistant's connection
        leavePage() {
            if (this._unwatchHass) this._unwatchHass();
            this.stopPolling();
            this.clearFlashTimers();
            clearTimeout(this._reloadTimer);
            this.unsubscribePort();
        },

        // Subscribe to the port of the selected device, leaving the previous one
        subscribePort() {
            this.unsubscribePort();
            const device = this.selectedDevice;
            this.deviceName = device;
            // No device yet, or one that cannot be used: discoverDevices subscribes later
            if (!device || this.deviceNotice) return;
            const message = { type: 'emontx_config/subscribe_port', device: device };
            const subscription = { device: device };

            if (this.hass && this.hass.connection) {
                this._portSubscription = subscription;
                const subscribed = this.hass.connection.subscribeMessage((msg) => {
                    // A message may still arrive after leaving the subscription
                    if (this._portSubscription === subscription) this.handlePortMessage(msg);
                }, message, { resubscribe: false });
                let unsubscribe = null;
                let left = false;
                subscribed.then((unsub) => {
                    unsubscribe = unsub;
                    if (left) subscription.stop();
                }).catch((err) => {
                    if (this._portSubscription === subscription) this.portSubscriptionFailed(err);
                });
                // Calls unsubscribe at once when it can: a closing page runs nothing later
                subscription.stop = () => {
                    left = true;
                    if (unsubscribe) Promise.resolve(unsubscribe()).catch(() => {});
                };
            } else if (this.ws && this.wsConnected) {
                // Not authenticated yet: auth_ok subscribes
                const ws = this.ws;
                subscription.id = this.wsMessageId++;
                subscription.stop = () => {
                    if (!this.wsConnected) return;
                    ws.send(JSON.stringify({
                        id: this.wsMessageId++,
                        type: 'unsubscribe_events',
                        subscription: subscription.id
                    }));
                };
                this._portSubscription = subscription;
                ws.send(JSON.stringify({ id: subscription.id, ...message }));
            }
        },

        unsubscribePort() {
            clearTimeout(this._resubscribeTimer);
            clearTimeout(this._loadTimer);
            const subscription = this._portSubscription;
            this._portSubscription = null;
            if (subscription) subscription.stop();
        },

        portSubscriptionFailed(err) {
            const device = this._portSubscription.device;
            this._portSubscription = null;
            this.emontxConnected = false;
            this.emontxStatus = 'Disconnected';
            this.log((err && err.message) || `No serial port for ${device}`, 'error');
            // Find out why: the notice and its polling take over
            this.discoverDevices();
        },

        // A message of the port subscription
        handlePortMessage(msg) {
            if (msg.type === 'line') {
                this.handleEmontxData({ line: msg.line });
            } else if (msg.type === 'status') {
                this.handlePortStatus(msg);
            } else if (msg.type === 'update') {
                this.handleUpdateState(msg);
            }
        },

        handlePortStatus(msg) {
            const wasConnected = this.emontxConnected;
            this.emontxConnected = !!msg.connected;
            this.emontxStatus = msg.connected ? 'Connected' : 'Disconnected';

            if (msg.reason === 'closed') {
                // The integration is being reloaded: this subscription gets nothing more
                this.unsubscribePort();
                this._resubscribeTimer = setTimeout(() => this.subscribePort(), RESUBSCRIBE_DELAY_MS);
            } else if (!msg.connected) {
                clearTimeout(this._loadTimer);
                // The ESP may be gone: the notice and its polling take over. The
                // backend keeps trying to open the port meanwhile
                if (msg.reason === 'lost' || msg.reason === 'unavailable') this.discoverDevices();
            } else if (!wasConnected) {
                // A restarted ESP may offer other actions
                this.refreshHass();
                this.log(`Connected to ${this.deviceName}`, 'info');
                this._loadTimer = setTimeout(() => this.loadConfig(), 1000);
            }
        }
    }
};
