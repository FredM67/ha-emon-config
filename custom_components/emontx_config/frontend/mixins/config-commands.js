/**
 * Config Commands Mixin
 * Handles device configuration commands and settings
 */

// Minimum time between a command that expects no answer and the next one
const COMMAND_GAP_MS = 300;

// End of the 'l' dump. emon32: "All settings saved." / "There are unsaved changes..."
// then "Locked." / "Unlocked."; old emonTx (avrdb): its last line is "json = on|off"
// (emon32 prints a json line too, but after "hardware = emonPi3").
function isConfigDumpEnd(line, hardware) {
    return /All settings saved\.|There are unsaved changes|^\s*(un)?locked\.\s*$/i.test(line) ||
        (hardware !== 'emonPi3' && /^json = (on|off)\s*$/.test(line));
}

const ConfigCommandsMixin = {
    methods: {
        // Every command goes through one queue. Both firmwares have a single command
        // buffer: a command arriving before the previous one has been handled is
        // merged into it ("s" + "ol" = "sol", #27). So a command is only sent once
        // the previous one has answered or, if it expects no answer, COMMAND_GAP_MS
        // after it was sent.
        //   expect:  text to find, RegExp, function(line) -> bool, or 'list-end'
        //            (the [end] marker of 'ol'/'on')
        //   wait:    function returning a promise, for a custom waiter (calibration)
        //   timeout: ms to wait for the answer
        // Resolves with the matching line (or the waiter's result, or null without
        // an expected answer); rejects on timeout or a "> Error:" line. A failed
        // command does not stop the queue.
        sendCommand(cmd, { expect = null, wait = null, timeout = 5000 } = {}) {
            const device = this.deviceName;
            const run = async () => {
                // Queued for a device the user has switched away from: drop it
                if (this.deviceName !== device) {
                    if (expect || wait) throw new Error('Device changed');
                    return null;
                }
                if (!this.canTransmit()) {
                    this.log('Not connected', 'error');
                    if (expect || wait) throw new Error('Not connected');
                    return null;
                }
                // Register the waiter before sending, so a fast answer is not missed
                let waiter = null;
                if (wait) waiter = wait();
                else if (expect === 'list-end') waiter = this.waitForListEnd(timeout);
                else if (expect) waiter = this.waitForResponse(expect, timeout);
                this.transmit(cmd);
                if (waiter) return await waiter;
                await new Promise(resolve => setTimeout(resolve, COMMAND_GAP_MS));
                return null;
            };
            const result = (this._commandQueue || Promise.resolve()).then(run, run);
            this._commandQueue = result.catch(() => {});
            return result;
        },

        // Kept as the name every caller uses; queued like any command
        writeToStream(cmd, options) {
            return this.sendCommand(cmd, options);
        },

        canTransmit() {
            return !!(this.deviceName && (this.hass || this.ws));
        },

        // Low level: sends at once, no queue. Use sendCommand/writeToStream instead.
        transmit(cmd) {
            this.log('TX: ' + cmd, 'sent');

            const message = { type: 'emontx_config/send_command', device: this.deviceName, command: cmd };
            if (this.hass && this.hass.callWS) {
                this.hass.callWS(message).catch((err) => this.logSendError(err));
            } else if (this.ws) {
                const id = this.wsMessageId++;
                // Remembered to tell its result apart in handleWsResult
                (this._commandIds || (this._commandIds = new Set())).add(id);
                this.ws.send(JSON.stringify({ id: id, ...message }));
            }
        },

        // A command was refused: err has a code and a message. On a lost connection
        // the library rejects with the whole result message, which holds them in error
        logSendError(err) {
            const e = err?.error || err;
            this.log(this.t.port?.errors?.[e.code] || e.message || String(e.code), 'error');
        },

        // Configuration methods
        async loadConfig() {
            // Clear error highlighting when reloading config
            this.failedCtIndices = [];
            this.failedCtFields = [];
            this.failedCtMessages = {};
            this.failedVcalIndices = [];
            this.failedVcalMessages = {};
            this.failedOpaIndices = [];
            this.failedOpaMessages = {};
            const dumpDone = this.writeToStream('l', {
                expect: line => isConfigDumpEnd(line, this.device.hardware)
            }).catch(() => null);  // no end marker (old firmware): carry on after the timeout

            // Start a no-response timeout
            this.noResponse = false;
            if (this._configTimeoutId) clearTimeout(this._configTimeoutId);
            this._configTimeoutId = setTimeout(() => {
                if (!this.configReceived) {
                    this.noResponse = true;
                    this.log(this.t.config?.noResponseWarning || 'No response from device. If using an emonTx4/5, the serial jumper must be removed for commands to work. See documentation for details.', 'warning');
                }
            }, 10000);

            // Then the found (ol) and saved (on) 1-Wire sensors: emon32 only, the old
            // emonTx firmware has no 'o' commands
            await dumpDone;
            if (this.device.hardware === 'emonPi3') {
                await this.listTempSensors();  // 'ol' - found sensors on bus
                await this.listSavedTempSensors(true);  // 'on' - saved sensors in NVM, then reconcile
            }

            // Update originalDevice once everything is received, to clear pending changes
            if (this.configReceived) {
                this.originalDevice = JSON.parse(JSON.stringify(this.device));
            }
        },

        async applyAllChanges() {
            const changes = this.pendingChangesList;
            if (changes.length === 0) return;

            // Check for high RF power setting (>= 25 = 7dBm+)
            const hasHighRfPower = changes.some(c => c.type === 'rfPower') && this.device.rfPower >= 25;
            if (hasHighRfPower && !this.rfPowerWarningConfirmed) {
                this.showRfPowerWarning = true;
                return;
            }

            // Clear the confirmation flag for next time
            this.rfPowerWarningConfirmed = false;

            // Clear previous error highlighting
            this.failedCtIndices = [];
            this.failedCtFields = [];
            this.failedCtMessages = {};
            this.failedVcalIndices = [];
            this.failedVcalMessages = {};
            this.failedOpaIndices = [];
            this.failedOpaMessages = {};

            this.applyProgress = { current: 0, total: changes.length, currentItem: '' };
            this.log(`Applying ${changes.length} configuration changes...`, 'info');

            const successfulChanges = [];
            const failedChanges = [];
            let abortedByLock = false;

            for (let i = 0; i < changes.length; i++) {
                const change = changes[i];
                this.applyProgress = { current: i, total: changes.length, currentItem: this.getChangeLabel(change) };

                // Never send a blank or non-numeric field (it would go out as NaN or 0)
                if (!this.changeValuesValid(change)) {
                    const errorMsg = this.t.config?.invalidValue || 'Invalid value - enter a number';
                    this.log(`Failed to apply: ${this.getChangeLabel(change)} — ${errorMsg}`, 'error');
                    failedChanges.push({ ...change, errorMessage: errorMsg });
                    continue;
                }

                try {
                    // Send the command and wait for its acknowledgment (if one is defined)
                    const ackPattern = this.getAckPattern(change);
                    await this.applyChange(change, ackPattern ? { expect: ackPattern } : undefined);

                    this.log(`Applied: ${this.getChangeLabel(change)}`, 'info');
                    successfulChanges.push(change);
                } catch (e) {
                    let errorMsg = e.message && e.message.includes('> Error:')
                        ? e.message.replace(/^.*>\s*Error:\s*/, '').trim()
                        : 'timeout or rejected';

                    // The device rejects every config command while locked - replace
                    // the raw firmware text and stop, instead of failing every change.
                    if (/^Locked\b/i.test(errorMsg)) {
                        this.deviceLocked = true;
                        abortedByLock = true;
                        errorMsg = this.t.lock?.applyRejected || 'Device is locked - unlock it to change settings.';
                    }

                    this.log(`Failed to apply: ${this.getChangeLabel(change)} — ${errorMsg}`, 'error');
                    failedChanges.push({ ...change, errorMessage: errorMsg });

                    if (abortedByLock) {
                        this.log(this.t.lock?.applyAborted || 'Device is locked - remaining changes were not sent.', 'warning');
                        break;
                    }
                }
            }

            // Update originalDevice only for successful changes
            if (successfulChanges.length > 0) {
                for (const change of successfulChanges) {
                    this.markChangeAsApplied(change);
                }
            }

            // Track failed changes for error highlighting
            for (const change of failedChanges) {
                if (change.type === 'vchannel') {
                    this.failedVcalIndices.push(change.index);
                    if (change.errorMessage) {
                        this.$set(this.failedVcalMessages, change.index, change.errorMessage);
                    }
                } else if (change.type === 'ichannel') {
                    this.failedCtIndices.push(change.index);
                    // Mark all ichannel fields as failed
                    this.failedCtFields = ['ical', 'ilead', 'vchan1', 'vchan2'];
                    if (change.errorMessage) {
                        this.$set(this.failedCtMessages, change.index, change.errorMessage);
                    }
                } else if (change.type === 'opa') {
                    this.failedOpaIndices.push(change.index);
                    if (change.errorMessage) {
                        this.$set(this.failedOpaMessages, change.index, change.errorMessage);
                    }
                }
            }

            // Show summary
            const statusItem = failedChanges.length > 0
                ? `${successfulChanges.length}/${changes.length} applied, ${failedChanges.length} failed`
                : 'Done';
            this.applyProgress = { current: changes.length, total: changes.length, currentItem: statusItem };

            if (failedChanges.length > 0) {
                this.log(`Applied ${successfulChanges.length}/${changes.length} changes, ${failedChanges.length} failed`, 'warning');
            } else {
                this.log(`Applied ${successfulChanges.length} changes`, 'info');
            }

            setTimeout(() => {
                this.applyProgress = null;

                // Check if YAML generation was requested before apply
                if (this.generateYamlAfterApply) {
                    this.generateYamlAfterApply = false;
                    if (failedChanges.length > 0) {
                        alert(this.t.yamlModal.fixErrorsFirst);
                    } else {
                        this.generateYaml();
                    }
                }

                // Check if temp mapping save was requested before apply
                if (this.saveTempMappingAfterApply) {
                    this.saveTempMappingAfterApply = false;
                    if (failedChanges.length === 0) {
                        this.doSaveTempMapping();
                    }
                }
            }, failedChanges.length > 0 ? 2000 : 500);
        },

        markChangeAsApplied(change) {
            // Update originalDevice for this specific change so it's no longer pending
            // Use $set for arrays to ensure Vue 2 reactivity
            if (!this.originalDevice) return;

            switch (change.type) {
                case 'vchannel':
                    if (this.originalDevice.vchannels && this.device.vchannels) {
                        this.$set(this.originalDevice.vchannels, change.index, JSON.parse(JSON.stringify(this.device.vchannels[change.index])));
                    }
                    break;
                case 'ichannel':
                    if (this.originalDevice.ichannels && this.device.ichannels) {
                        this.$set(this.originalDevice.ichannels, change.index, JSON.parse(JSON.stringify(this.device.ichannels[change.index])));
                    }
                    break;
                case 'opa':
                    if (this.originalDevice.opa && this.device.opa) {
                        this.$set(this.originalDevice.opa, change.index, JSON.parse(JSON.stringify(this.device.opa[change.index])));
                    }
                    break;
                case 'radio':
                    this.$set(this.originalDevice, 'RF', this.device.RF);
                    break;
                case 'rfNode':
                    this.$set(this.originalDevice, 'rfNode', this.device.rfNode);
                    break;
                case 'rfGroup':
                    this.$set(this.originalDevice, 'rfGroup', this.device.rfGroup);
                    break;
                case 'rf433Toggle':
                    this.$set(this.originalDevice, 'rf433High', this.device.rf433High);
                    break;
                case 'rfPower':
                    this.$set(this.originalDevice, 'rfPower', this.device.rfPower);
                    break;
                case 'datalog':
                    this.$set(this.originalDevice, 'datalog', this.device.datalog);
                    break;
                case 'json':
                    this.$set(this.originalDevice, 'json', this.device.json);
                    break;
                case 'vcal':
                    this.$set(this.originalDevice, 'vcal', this.device.vcal);
                    break;
                case 'pulse':
                    this.$set(this.originalDevice, 'pulse', this.device.pulse);
                    this.$set(this.originalDevice, 'pulsePeriod', this.device.pulsePeriod);
                    break;
                case 'serial':
                    this.$set(this.originalDevice, 'serial', this.device.serial);
                    break;
                case 'tempSlot':
                    // Update originalDevice.tempSensors with the new slot
                    if (this.originalDevice.tempSensors) {
                        // Mirror the firmware: the sensor previously saved in this slot loses it
                        for (const s of this.originalDevice.tempSensors) {
                            if (s.addr !== change.addr && s.slot === change.slot) {
                                s.slot = 0;
                            }
                        }
                        const origSensor = this.originalDevice.tempSensors.find(s => s.addr === change.addr);
                        if (origSensor) {
                            origSensor.slot = change.slot;
                        }
                    }
                    break;
            }
        },

        getAckPattern(change) {
            // Returns the acknowledgment pattern to wait for after sending a command
            // Based on firmware response format
            switch (change.type) {
                case 'vchannel':
                    return `vCal${change.index + 1} =`;
                case 'ichannel':
                    return `iCal${change.index + 1} =`;
                case 'opa':
                    return `opa${change.index + 1} active =`;
                case 'radio':
                    return 'RF =';
                case 'rfNode':
                    return 'rfNode =';
                case 'rfGroup':
                    return 'rfGroup =';
                case 'rf433Toggle':
                    return 'rfBand =';
                case 'rfPower':
                    return 'rfPower =';
                case 'datalog':
                    return 'datalog =';
                case 'json':
                    return 'json =';
                case 'vcal':
                    return 'vCal =';
                case 'pulse':
                    return 'pulse =';
                case 'tempSlot':
                    return `1W_addr${change.slot} =`;
                default:
                    return null;
            }
        },

        applyChange(change, options) {
            switch (change.type) {
                case 'vchannel':
                    return this.setVchannel(change.index, options);
                case 'ichannel':
                    return this.setIcal(change.index, options);
                case 'opa':
                    return this.setOpa(change.index, options);
                case 'radio':
                    return this.setRadio(options);
                case 'rfNode':
                    return this.setRfNode(options);
                case 'rfGroup':
                    return this.setRfGroup(options);
                case 'rf433Toggle':
                    return this.setRf433Toggle(options);
                case 'rfPower':
                    return this.setRfPower(options);
                case 'datalog':
                    return this.setDatalog(options);
                case 'json':
                    return this.setJson(options);
                case 'vcal':
                    return this.setVcal(options);
                case 'pulse':
                    return this.setPulse(options);
                case 'serial':
                    return this.setSerialMode(options);
                case 'tempSlot':
                    return this.applyTempSensorSlot(change.addr, change.slot, options);
            }
            return Promise.resolve(null);
        },

        changeValuesValid(change) {
            const isNum = v => v !== '' && v !== null && v !== undefined && Number.isFinite(Number(v));
            const optional = v => v === undefined || isNum(v);
            const d = this.device;
            switch (change.type) {
                case 'vchannel': {
                    const v = d.vchannels[change.index];
                    return isNum(v.vcal) && optional(v.vphase);
                }
                case 'ichannel': {
                    const c = d.ichannels[change.index];
                    return isNum(c.ical) && Number(c.ical) !== 0 && optional(c.ilead);
                }
                case 'opa': {
                    const o = d.opa[change.index];
                    return o.func === 'o' || isNum(o.period);
                }
                case 'rfNode': return isNum(d.rfNode);
                case 'rfGroup': return isNum(d.rfGroup);
                case 'rfPower': return isNum(d.rfPower);
                case 'datalog': return isNum(d.datalog);
                case 'vcal': return isNum(d.vcal) && Number(d.vcal) > 0;
                case 'pulse': return !d.pulse || isNum(d.pulsePeriod);
                default: return true;
            }
        },

        getChangeLabel(change) {
            switch (change.type) {
                case 'vchannel': return `V${change.index + 1}`;
                case 'ichannel': return `CT${change.index + 1}`;
                case 'opa': return `OPA${change.index + 1}`;
                case 'radio': return 'RF Enable';
                case 'rfNode': return 'RF Node';
                case 'rfGroup': return 'RF Group';
                case 'rf433Toggle': return 'RF 433 Variant';
                case 'rfPower': return 'RF Power';
                case 'datalog': return 'Datalog';
                case 'json': return 'JSON';
                case 'vcal': return 'vCal';
                case 'pulse': return 'Pulse';
                case 'serial': return 'Serial Output';
                case 'tempSlot': return `T${change.slot}`;
                default: return change.type;
            }
        },

        discardChanges() {
            if (this.originalDevice) {
                this.device = JSON.parse(JSON.stringify(this.originalDevice));
                // Clear error highlighting when discarding changes
                this.failedCtIndices = [];
                this.failedCtFields = [];
                this.failedCtMessages = {};
                this.failedVcalIndices = [];
                this.failedVcalMessages = {};
                this.failedOpaIndices = [];
                this.failedOpaMessages = {};
                this.log('Changes discarded', 'info');
            }
        },

        setVchannel(i, options) {
            let sent = Promise.resolve(null);
            const active = this.device.vchannels[i].active ? 1 : 0;
            const vcal = parseFloat(this.device.vchannels[i].vcal).toFixed(2);
            const vphase = parseFloat(this.device.vchannels[i].vphase || 0).toFixed(2);
            sent = this.writeToStream('k' + (i + 1) + ' ' + active + ' ' + vcal + ' ' + vphase, options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setIcal(i, options) {
            let sent = Promise.resolve(null);
            const ical = parseFloat(this.device.ichannels[i].ical).toFixed(2);
            const ilead = parseFloat(this.device.ichannels[i].ilead || 0).toFixed(2);
            if (this.device.hardware === 'emonPi3') {
                const active = this.device.ichannels[i].active ? 1 : 0;
                sent = this.writeToStream('k' + (i + 4) + ' ' + active + ' ' + ical + ' ' + ilead + ' ' + this.device.ichannels[i].vchan1 + ' ' + this.device.ichannels[i].vchan2, options);
            } else {
                sent = this.writeToStream('k' + (i + 1) + ' ' + ical + ' ' + ilead, options);
            }
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        waitForResponse(pattern, timeout = 5000) {
            return new Promise((resolve, reject) => {
                const timeoutId = setTimeout(() => {
                    this.pendingResponse = null;
                    reject(new Error('Response timeout'));
                }, timeout);

                this.pendingResponse = {
                    pattern: pattern,
                    resolve: (line) => {
                        clearTimeout(timeoutId);
                        resolve(line);
                    },
                    reject: (errorLine) => {
                        clearTimeout(timeoutId);
                        this.pendingResponse = null;
                        reject(new Error(errorLine || 'Command rejected'));
                    }
                };
            });
        },

        waitForListEnd(timeout = 5000) {
            // Wait for [end] marker from ol/on commands
            return new Promise((resolve, reject) => {
                const timeoutId = setTimeout(() => {
                    this.pendingListEnd = null;
                    reject(new Error('List end marker timeout'));
                }, timeout);

                this.pendingListEnd = {
                    resolve: () => {
                        clearTimeout(timeoutId);
                        this.pendingListEnd = null;
                        resolve();
                    }
                };
            });
        },

        async applyBulkCtSettings(changes) {
            // Apply values to selected channels one by one, waiting for acknowledgment
            const total = changes.channels.length;
            const failedChannels = [];
            const failedIndices = [];
            this.failedCtIndices = [];  // Clear previous failures
            this.failedCtFields = Object.keys(changes.values);  // Track which fields were being applied
            this.bulkProgress = { current: 0, total: total, currentCt: 0, error: false, failedChannels: [] };
            this.log(`Applying bulk settings to ${total} channels...`, 'info');

            for (let i = 0; i < changes.channels.length; i++) {
                const idx = changes.channels[i];
                const ctNum = idx + 1;
                this.bulkProgress = { current: i, total: total, currentCt: ctNum, error: false, failedChannels: failedChannels };

                if (idx < this.device.ichannels.length) {
                    if (changes.values.active !== undefined) {
                        this.$set(this.device.ichannels[idx], 'active', changes.values.active);
                    }

                    if (changes.values.ical !== undefined) {
                        this.$set(this.device.ichannels[idx], 'ical', changes.values.ical);
                    }
                    if (changes.values.ilead !== undefined) {
                        this.$set(this.device.ichannels[idx], 'ilead', changes.values.ilead);
                    }
                    if (changes.values.vchan1 !== undefined) {
                        this.$set(this.device.ichannels[idx], 'vchan1', changes.values.vchan1);
                    }
                    if (changes.values.vchan2 !== undefined) {
                        this.$set(this.device.ichannels[idx], 'vchan2', changes.values.vchan2);
                    }

                    // Send command and wait for iCal acknowledgment (only sent if config accepted)
                    try {
                        await this.setIcal(idx, { expect: `iCal${ctNum} =` });
                        this.log(`Configured CT ${ctNum} (${i + 1}/${total})`, 'info');
                        // Update originalDevice so this channel is no longer shown as pending
                        if (this.originalDevice && this.originalDevice.ichannels) {
                            this.$set(this.originalDevice.ichannels, idx, JSON.parse(JSON.stringify(this.device.ichannels[idx])));
                        }
                    } catch (e) {
                        failedChannels.push(ctNum);
                        failedIndices.push(idx);
                        this.bulkProgress = { ...this.bulkProgress, error: true, failedChannels: failedChannels };
                        this.log(`CT ${ctNum} config rejected (${i + 1}/${total})`, 'error');
                    }
                }
            }
            // Store failed indices for highlighting in UI
            this.failedCtIndices = failedIndices;
            // Show completion with error summary if any failed
            const hasErrors = failedChannels.length > 0;
            this.bulkProgress = { current: total, total: total, currentCt: 0, error: hasErrors, failedChannels: failedChannels };
            if (hasErrors) {
                this.log(`Bulk settings: ${total - failedChannels.length}/${total} applied, failed: CT ${failedChannels.join(', CT ')}`, 'warning');
            } else {
                this.log(`Bulk settings applied to ${total} channels`, 'info');
            }
            // Close modal after delay only if no errors
            // If errors, keep modal open so user can see which CTs failed
            if (!hasErrors) {
                setTimeout(() => {
                    this.showBulkCtModal = false;
                    this.bulkProgress = null;
                }, 500);
            }
        },

        startAutoCalibration: async function (calibration) {
            if (this.autoCalibrationProgress && this.autoCalibrationProgress.running) return;

            const channels = calibration.channels.map(index => {
                const isVoltage = calibration.mode === 'voltage';
                return {
                    index: index,
                    commandIndex: isVoltage ? index + 1 : index + 4,
                    label: isVoltage ? 'V' + (index + 1) : 'CT ' + (index + 1)
                };
            });
            const reference = parseFloat(calibration.reference);
            const results = [];
            this.autoCalibrationProgress = { running: true, current: 0, total: channels.length, currentLabel: '', results: results };
            this.log(`Starting ${calibration.mode} auto-calibration for ${channels.length} channel(s)`, 'info');

            for (let i = 0; i < channels.length; i++) {
                const channel = channels[i];
                this.autoCalibrationProgress = { ...this.autoCalibrationProgress, current: i, currentLabel: `${channel.label} (input ${channel.commandIndex})` };

                try {
                    const result = await this.writeToStream(`i${channel.commandIndex} a ${reference.toFixed(2)}`, {
                        wait: () => this.waitForCalibration(channel.commandIndex, channel.label)
                    });
                    results.push({ commandIndex: channel.commandIndex, label: channel.label, success: true, measured: result.measured, actual: result.actual, newCalibration: result.newCalibration, unit: calibration.mode === 'voltage' ? 'V' : 'A' });
                    this.log(`Calibration complete for ${channel.label}: ${result.newCalibration}`, 'info');
                } catch (e) {
                    const error = e.message || 'Calibration failed or timed out';
                    results.push({ commandIndex: channel.commandIndex, label: channel.label, success: false, error: error });
                    this.log(`Calibration failed for ${channel.label}: ${error}`, 'error');
                }
                this.autoCalibrationProgress = { ...this.autoCalibrationProgress, current: i + 1, results: results };
            }

            this.autoCalibrationProgress = { ...this.autoCalibrationProgress, running: false, current: channels.length, currentLabel: '', results: results };
            this.loadConfig();
        },

        closeAutoCalibration: function () {
            if (this.autoCalibrationProgress && this.autoCalibrationProgress.running) return;
            this.showAutoCalibration = false;
            this.autoCalibrationProgress = null;
        },

        waitForCalibration: function (commandIndex, label, timeout = 60000) {
            return new Promise((resolve, reject) => {
                const timeoutId = setTimeout(() => {
                    this.pendingCalibration = null;
                    reject(new Error('No completion response received'));
                }, timeout);
                this.pendingCalibration = {
                    commandIndex: commandIndex,
                    label: label,
                    resultStarted: false,
                    measured: null,
                    actual: null,
                    newCalibration: null,
                    resolve: (result) => {
                        clearTimeout(timeoutId);
                        this.pendingCalibration = null;
                        resolve(result);
                    },
                    reject: (error) => {
                        clearTimeout(timeoutId);
                        this.pendingCalibration = null;
                        reject(new Error(error || 'Calibration rejected'));
                    }
                };
            });
        },

        openBulkCtModal() {
            this.showBulkCtModal = true;
            this.bulkProgress = null;
            // Clear previous error highlighting when starting fresh
            this.failedCtIndices = [];
            this.failedCtFields = [];
        },

        closeBulkModal() {
            // Allow closing if not in progress, or if complete (with or without errors)
            if (!this.bulkProgress || (this.bulkProgress.current === this.bulkProgress.total)) {
                this.showBulkCtModal = false;
                this.bulkProgress = null;
                // Don't clear failedCtIndices/failedCtFields - keep showing errors on main page
            }
        },

        setRadio(options) {
            let sent = Promise.resolve(null);
            sent = this.writeToStream('w' + (this.device.RF ? 1 : 0), options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setRfNode(options) {
            let sent = Promise.resolve(null);
            sent = this.writeToStream('n' + Math.round(this.device.rfNode), options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setRfGroup(options) {
            let sent = Promise.resolve(null);
            sent = this.writeToStream('g' + Math.round(this.device.rfGroup), options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setRf433Toggle(options) {
            let sent = Promise.resolve(null);
            // x command: x0 = 433.92 MHz, x1 = 433.00 MHz
            sent = this.writeToStream('x' + (this.device.rf433High ? '1' : '0'), options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setRfPower(options) {
            let sent = Promise.resolve(null);
            const power = Math.max(0, Math.min(31, Math.round(this.device.rfPower)));
            sent = this.writeToStream('p' + power, options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        // Old emonTx firmware (avrdb): "k0 <vCal>" sets the calibration of every voltage input
        setVcal(options) {
            let sent = Promise.resolve(null);
            sent = this.writeToStream('k0 ' + Number(this.device.vcal).toFixed(2), options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        // Old emonTx firmware (avrdb): "m1 <period>" / "m0 <period>". The firmware also
        // stores the period when switching off, so always send it
        setPulse(options) {
            let sent = Promise.resolve(null);
            const period = Math.round(Number(this.device.pulsePeriod)) || 0;
            sent = this.writeToStream('m' + (this.device.pulse ? 1 : 0) + ' ' + period, options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setDatalog(options) {
            let sent = Promise.resolve(null);
            sent = this.writeToStream('d' + parseFloat(this.device.datalog), options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setJson(options) {
            let sent = Promise.resolve(null);
            sent = this.writeToStream('j' + this.device.json, options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setSerialMode(options) {
            let sent = Promise.resolve(null);
            const levelMap = { 'off': 0, 'normal': 1, 'verbose': 2 };
            const level = levelMap[this.device.serial];
            if (level !== undefined) {
                sent = this.writeToStream('c' + level, options);
            }
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        setOpa(idx, options) {
            let sent = Promise.resolve(null);
            const opa = this.device.opa[idx];
            const channel = idx + 1;
            const active = opa.active ? 1 : 0;
            const funcChar = opa.func;  // 'o' for OneWire, 'r'/'f'/'b' for pulse modes
            const pullUp = opa.pullUp ? 1 : 0;
            const period = Math.round(opa.period) || 0;

            sent = this.writeToStream('m' + channel + ' ' + active + ' ' + funcChar + ' ' + pullUp + ' ' + period, options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        async scanTempSensors() {
            this.device.tempSensors = [];  // Clear found sensors
            this.tempScanLoading = true;
            this.log('Scanning for temperature sensors...', 'info');
            // The firmware rescans the bus right after handling 'of', before it reads
            // the next command, so 'ol' lists the result of this scan
            await this.writeToStream('of', { expect: 'Searching for 1-Wire devices' }).catch(() => null);
            await this.listTempSensors();
            this.tempScanLoading = false;
        },

        async listTempSensors() {
            this.device.tempSensors = [];  // Clear before fetching new list
            try {
                await this.writeToStream('ol', { expect: 'list-end' });
            } catch (e) {
                this.log('List sensors timeout', 'warning');
            }
        },

        async listSavedTempSensors(reconcileAfter = false) {
            this.device.savedTempSensors = [];
            try {
                await this.writeToStream('on', { expect: 'list-end' });
                // Only reconcile on initial load, not after every refresh
                if (reconcileAfter) {
                    this.reconcileTempSensorSlots();
                }
            } catch (e) {
                this.log('List saved sensors timeout', 'warning');
            }
        },

        reconcileTempSensorSlots() {
            // Set each found sensor's slot to match its saved slot (if saved)
            // This ensures UI state matches saved state initially
            const normalizeAddr = (addr) => addr.replace(/[:\s]+/g, '').toUpperCase();
            const saved = this.device.savedTempSensors || [];
            const found = this.device.tempSensors || [];

            for (let i = 0; i < found.length; i++) {
                const sensor = found[i];
                const sensorAddr = normalizeAddr(sensor.addr);
                const savedEntry = saved.find(s => normalizeAddr(s.addr) === sensorAddr);
                if (savedEntry) {
                    // Sensor is saved - use the saved slot
                    this.$set(found[i], 'slot', savedEntry.slot);
                } else {
                    // Sensor not saved - mark as unassigned (slot 0)
                    this.$set(found[i], 'slot', 0);
                }
            }
        },

        saveTempMapping() {
            // Check if there are pending tempSlot changes that need to be applied first
            if (this.hasPendingTempSlotChanges) {
                if (confirm(this.t.tempSensors.applyFirst || 'You have pending slot changes. Apply them before saving?')) {
                    this.saveTempMappingAfterApply = true;
                    this.applyAllChanges();
                    return;
                }
                // User chose not to apply - pending changes will be lost on refresh
            }
            this.doSaveTempMapping();
        },

        async doSaveTempMapping() {
            await this.writeToStream('oh', { expect: '1-Wire addresses saved to config' }).catch(() => null);
            this.changes = true;
            this.hasUnsavedChanges = true;
            this.log('Temperature sensor mapping saved', 'info');
            // Refresh both found and saved sensors list to update status
            // Wait for list end markers - no need for delays
            await this.listTempSensors();
            await this.listSavedTempSensors();
        },

        async clearTempSlot(slot) {
            const ackPattern = `Cleared saved 1-Wire address for channel ${slot}`;
            this.log(`Clearing temperature slot T${slot}...`, 'info');
            try {
                await this.writeToStream('oc' + slot, { expect: ackPattern });
                this.log(`Cleared slot T${slot}`, 'info');
                this.changes = true;
                this.hasUnsavedChanges = true;
            } catch (e) {
                this.log(`Clear slot T${slot} timeout`, 'warning');
            }
            // Wait for list end markers - no need for delays
            await this.listTempSensors();
            await this.listSavedTempSensors();
        },

        async clearAllTempSlots() {
            const ackPattern = 'Cleared all saved 1-Wire addresses';
            this.log('Clearing all temperature slot assignments...', 'info');
            try {
                await this.writeToStream('oca', { expect: ackPattern });
                this.log('Cleared all slots', 'info');
                this.changes = true;
                this.hasUnsavedChanges = true;
            } catch (e) {
                this.log('Clear all slots timeout', 'warning');
            }
            // Wait for list end markers - no need for delays
            await this.listTempSensors();
            await this.listSavedTempSensors();
        },

        syncOriginalTempSensors() {
            // Sync originalDevice.tempSensors with current device.tempSensors
            // Called when sensors are parsed from device to establish baseline for change detection
            if (this.originalDevice) {
                this.originalDevice.tempSensors = JSON.parse(JSON.stringify(this.device.tempSensors));
            }
        },

        assignTempSensorToSlot(slot, addr) {
            // Update local state only - actual command sent on Apply
            if (!addr) {
                this.log('No sensor address provided', 'error');
                return;
            }
            // Find the sensor by address and update its slot
            const sensorIdx = this.device.tempSensors.findIndex(s => s.addr === addr);
            if (sensorIdx >= 0) {
                this.$set(this.device.tempSensors[sensorIdx], 'slot', slot);
            }
        },

        applyTempSensorSlot(addr, slot, options) {
            let sent = Promise.resolve(null);
            // Send the actual command to assign sensor to the specified slot
            const bytes = addr.replace(/:/g, ' ').trim();
            sent = this.writeToStream('o' + slot + ' ' + bytes, options);
            this.changes = true;
            this.hasUnsavedChanges = true;
            return sent;
        },

        // Command lock (firmware 'emonlock'/'emonunlock').
        // While locked the device only accepts ?, b, l*, v, ol and on - every
        // configuration command is answered with "> Error: Locked (...)".
        unlockDevice() {
            this.writeToStream('emonunlock');
            this.log(this.t.lock?.unlocking || 'Unlocking device...', 'info');
        },

        lockDevice() {
            this.showLockConfirm = true;
        },

        confirmLock() {
            this.showLockConfirm = false;
            this.writeToStream('emonlock');
            this.log(this.t.lock?.locking || 'Locking device...', 'info');
        },

        cancelLock() {
            this.showLockConfirm = false;
        },

        toggleLock() {
            if (this.deviceLocked) {
                this.unlockDevice();
            } else {
                this.lockDevice();
            }
        },

        async saveConfig() {
            if (this.deviceLocked) {
                this.log(this.t.lock?.applyRejected || 'Device is locked - unlock it to change settings.', 'error');
                return;
            }
            // Wait for the device to finish saving before sending anything else: the
            // firmware has a single command buffer, and a command arriving while it
            // writes the EEPROM is merged into 's' ("sol"), so neither runs (#27)
            // emon32: "> Saving configuration to NVM... Done!" / "> No changes to save."
            // old emonTx (avrdb): "Done. New config saved to EEPROM"
            try {
                await this.writeToStream('s', {
                    expect: /Saving configuration to NVM\.\.\. Done|No changes to save|New config saved to EEPROM/,
                    timeout: 10000
                });
            } catch (e) {
                const msg = e.message && e.message.includes('> Error:')
                    ? e.message.replace(/^.*>\s*Error:\s*/, '').trim()
                    : 'no answer from the device';
                this.log(`Configuration not saved: ${msg}`, 'error');
                return;
            }
            this.changes = false;
            this.hasUnsavedChanges = false;
            this.log('Configuration saved!', 'info');
            // Refresh both found and saved sensors lists to update status indicators
            // (emon32 only). After save, NVM matches runtime so no reconciliation needed
            if (this.device.hardware === 'emonPi3') {
                await this.listTempSensors();
                await this.listSavedTempSensors();
            }
        },

        resetDefaults() {
            if (confirm('Reset all settings to default values?')) {
                this.changes = true;
                this.hasUnsavedChanges = true;
                // emon32 answers "> Restored default values."; the old emonTx firmware
                // wipes its EEPROM and restarts instead (no answer)
                this.writeToStream('r', { expect: 'Restored default values', timeout: 3000 })
                    .catch(() => null)
                    .then(() => this.loadConfig());
            }
        },

        restoreSaved() {
            this.log('Restoring saved settings from NVM...', 'info');
            this.hasUnsavedChanges = false;
            this.writeToStream('rs', { expect: 'Restored values from NVM', timeout: 3000 })
                .catch(() => null)
                .then(() => this.loadConfig());
        },

        rebootDevice() {
            this.showRebootConfirm = true;
        },

        confirmReboot() {
            this.showRebootConfirm = false;
            // emon32 asks "... 'y' to proceed." and then reads the 'y'
            this.writeToStream('q', { expect: "'y' to proceed" })
                .then(() => {
                    this.writeToStream('y');
                    this.log('Rebooting device...', 'info');
                    // Reload config after reboot (give device time to restart)
                    setTimeout(() => this.loadConfig(), 5000);
                })
                .catch(() => this.log('The device did not offer to reboot', 'error'));
        },

        cancelReboot() {
            this.showRebootConfirm = false;
        },

        zeroEnergy() {
            this.showZeroConfirm = true;
        },

        confirmZero() {
            this.showZeroConfirm = false;
            // emon32 asks "... 'y' to proceed."; the old emonTx firmware zeroes at once
            // ("Energy values set to zero")
            this.writeToStream('z', { expect: /'y' to proceed|Energy values set to zero/ })
                .then(async line => {
                    if (line && line.includes("'y' to proceed")) {
                        await this.writeToStream('y', { expect: /Clearing accumulators|Cancelled/ });
                        await this.writeToStream('lh');  // refresh the accumulators
                    }
                })
                .catch(() => this.log('Zeroing the accumulators was not confirmed by the device', 'error'));
        },

        cancelZero() {
            this.showZeroConfirm = false;
        },

        confirmRfPower() {
            this.showRfPowerWarning = false;
            this.rfPowerWarningConfirmed = true;
            this.applyAllChanges();
        },

        cancelRfPower() {
            this.showRfPowerWarning = false;
        },

        showIndividualZeroConfirm(type, channel) {
            this.individualZeroTarget = { type, channel };
            this.showIndividualZeroModal = true;
        },

        confirmIndividualZero() {
            const { type, channel } = this.individualZeroTarget;
            this.showIndividualZeroModal = false;
            if (type !== 'e' && type !== 'p') return;
            this.writeToStream('z' + type + channel, { expect: "'y' to proceed" })
                .then(async () => {
                    await this.writeToStream('y', { expect: /cleared|Cancelled/ });
                    await this.writeToStream('lh');  // refresh the accumulators
                })
                .catch(() => this.log('Zeroing the accumulator was not confirmed by the device', 'error'));
        },

        cancelIndividualZero() {
            this.showIndividualZeroModal = false;
        },

        showSetAccumulatorConfirm(type, channel) {
            this.setAccumulatorTarget = { type, channel };
            this.showSetAccumulatorModal = true;
        },

        confirmSetAccumulator(value) {
            const { type, channel } = this.setAccumulatorTarget;
            const intValue = Math.round(value);
            this.showSetAccumulatorModal = false;
            if (type !== 'e' && type !== 'p') return;
            // emon32 answers "E<n>: <value>" / "pulse<n>: <value>"
            this.writeToStream('y' + type + channel + ' ' + intValue, { expect: /^(E|pulse)\d+: / })
                .catch(() => this.log('Setting the accumulator was not confirmed by the device', 'error'))
                .then(() => this.writeToStream('lh'));  // refresh the accumulators
        },

        cancelSetAccumulator() {
            this.showSetAccumulatorModal = false;
        }
    }
};
