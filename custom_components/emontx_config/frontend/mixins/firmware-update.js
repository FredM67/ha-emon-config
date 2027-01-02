/**
 * Firmware Update Mixin
 * Handles checking for firmware updates from GitHub releases and flashing them.
 *
 * A flash is started with the flash_emontx action of the ESPHome package
 * (esphome/emontx.yaml). Its progress is the state of the update entity, relayed
 * by the port subscription ('update' messages), and its result a line on the port.
 */

const FLASH_FAILED_LINE = 'ESPHome: firmware update failed: ';

// How long the action may take to start the flash (it can be refused without a word)
const FLASH_START_MS = 30000;
// How long the result line may come after the update entity says the flash has ended
const FLASH_RESULT_MS = 15000;

const FirmwareUpdateMixin = {
    computed: {
        showFirmwareTab() {
            const device = this.devices.find(d => d.name === this.selectedDevice);
            return !!(device && device.update_entity_id) && this.device.hardware === 'emonPi3';
        },

        // The tab on screen. activeTab keeps the user's choice: at start the firmware
        // tab is hidden until the configuration has named the hardware
        visibleTab() {
            return this.activeTab === 'firmware' && !this.showFirmwareTab ? 'config' : this.activeTab;
        }
    },

    methods: {
        async checkFirmwareUpdate() {
            // Auto-check based on frequency setting
            if (!this.device.firmware_version) return;
            if (!this.shouldCheckFirmware()) return;

            await this.doFirmwareCheck();
        },

        async checkFirmwareNow() {
            // Manual check — always fetch GitHub releases, even if device firmware
            // version is unknown (e.g. after a corrupt flash).  We treat the current
            // version as '0.0.0' in that case so the latest release always shows as
            // available, giving the user the option to reflash.
            await this.doFirmwareCheck(true);
        },

        async doFirmwareCheck(force = false) {
            this.checkingFirmware = true;

            try {
                // Fetch releases and find the latest non-prerelease
                const repo = (this.firmwareRepo || 'openenergymonitor/emon32-fw').trim();
                const response = await fetch(`https://api.github.com/repos/${repo}/releases`);
                if (!response.ok) {
                    this.log('Could not fetch firmware releases', 'warning');
                    return;
                }

                const releases = await response.json();
                const stableReleases = releases.filter(r => !r.prerelease && !r.draft);
                if (!stableReleases.length) {
                    if (force) this.log('No stable firmware release found', 'warning');
                    return;
                }

                // Build release list (newest first from API, present oldest-first in UI)
                this.firmwareReleases = stableReleases.map(r => ({
                    version: r.tag_name.replace(/^[vV]/, ''),
                    binUrl: (r.assets ? r.assets.find(a => a.name && a.name.endsWith('.bin')) : null)
                        ? r.assets.find(a => a.name && a.name.endsWith('.bin')).browser_download_url
                        : null
                }));

                const latestRelease = stableReleases[0];
                const latestVersion = latestRelease.tag_name.replace(/^[vV]/, '');
                this.latestFirmwareVersion = latestVersion;

                // Extract the .bin asset download URL for the latest release
                const binAsset = latestRelease.assets
                    ? latestRelease.assets.find(a => a.name && a.name.endsWith('.bin'))
                    : null;
                this.latestFirmwareBinUrl = binAsset ? binAsset.browser_download_url : null;

                // Compare versions (strip V/v prefix from device version).
                // If firmware_version is unknown (e.g. corrupt device), treat current
                // as '0.0.0' so any release shows as an available update.
                const current = (this.device.firmware_version || '0.0.0').replace(/^[vV]/, '');
                if (this.isNewerVersion(latestVersion, current)) {
                    this.firmwareUpdateAvailable = true;
                    this.log(`Firmware update available: ${current} → ${latestVersion}`, 'info');
                } else {
                    this.firmwareUpdateAvailable = false;
                    if (force) {
                        this.log(`Firmware is up to date (${current})`, 'info');
                    }
                }

                // Save after comparison so update_available reflects the real result
                this.firmwareLastCheck = Date.now();
                this.saveFirmwareSettings();
            } catch (e) {
                this.log('Could not check for firmware updates', 'warning');
            } finally {
                this.checkingFirmware = false;
            }
        },

        shouldCheckFirmware() {
            if (this.firmwareCheckFrequency === 'never') return false;

            const now = Date.now();
            const elapsed = now - this.firmwareLastCheck;

            const intervals = {
                'daily': 24 * 60 * 60 * 1000,
                'weekly': 7 * 24 * 60 * 60 * 1000,
                'monthly': 30 * 24 * 60 * 60 * 1000
            };

            const interval = intervals[this.firmwareCheckFrequency] || intervals['weekly'];
            return elapsed >= interval;
        },

        updateFirmwareFrequency(frequency) {
            this.firmwareCheckFrequency = frequency;
            this.saveFirmwareSettings();
        },

        async loadFirmwareSettings() {
            try {
                if (this.hass && this.hass.callWS) {
                    const result = await this.hass.callWS({ type: 'emontx_config/get_firmware_settings' });
                    if (result && result.firmware_settings) {
                        const settings = result.firmware_settings;
                        if (settings.check_frequency) {
                            this.firmwareCheckFrequency = settings.check_frequency;
                        }
                        if (settings.last_check) {
                            this.firmwareLastCheck = settings.last_check;
                        }
                        if (settings.latest_version) {
                            this.latestFirmwareVersion = settings.latest_version;
                        }
                        if (settings.latest_bin_url) {
                            this.latestFirmwareBinUrl = settings.latest_bin_url;
                        }
                        if (settings.update_available !== undefined) {
                            this.firmwareUpdateAvailable = settings.update_available;
                        }
                        if (settings.firmware_repo) {
                            this.firmwareRepo = settings.firmware_repo;
                        }
                        if (settings.firmware_direct_url !== undefined) {
                            this.firmwareDirectUrl = settings.firmware_direct_url;
                        }
                    }
                }
            } catch (e) {
                console.error('Failed to load firmware settings:', e);
            }
            // Always run a background check on startup so the badge is confirmed
            // against GitHub rather than relying solely on persisted state.
            // We reset firmwareLastCheck to 0 to bypass shouldCheckFirmware's
            // interval guard — this is a deliberate one-time startup refresh.
            this.firmwareLastCheck = 0;
            this.checkFirmwareUpdate();
        },

        async saveFirmwareSettings() {
            try {
                if (this.hass && this.hass.callWS) {
                    await this.hass.callWS({
                        type: 'emontx_config/save_firmware_settings',
                        firmware_settings: {
                            check_frequency: this.firmwareCheckFrequency,
                            last_check: this.firmwareLastCheck,
                            latest_version: this.latestFirmwareVersion,
                            latest_bin_url: this.latestFirmwareBinUrl,
                            update_available: this.firmwareUpdateAvailable,
                            firmware_repo: this.firmwareRepo,
                            firmware_direct_url: this.firmwareDirectUrl
                        }
                    });
                }
            } catch (e) {
                console.error('Failed to save firmware settings:', e);
            }
        },

        isNewerVersion(latest, current) {
            // Split into numeric core and pre-release suffix: "v1.2.0-beta" and
            // "1.2.0b" both give [1, 2, 0] with a pre-release flag. "+build"
            // metadata is ignored, as in semver.
            const parse = (v) => {
                const m = v.trim().replace(/^[vV]/, '').replace(/\+.*$/, '').match(/^(\d+(?:\.\d+)*)(.*)$/);
                return m ? { parts: m[1].split('.').map(Number), pre: m[2] !== '' } : null;
            };

            const l = parse(latest);
            const c = parse(current);
            if (!l || !c) return false;

            for (let i = 0; i < Math.max(l.parts.length, c.parts.length); i++) {
                const lp = l.parts[i] || 0;
                const cp = c.parts[i] || 0;
                if (lp > cp) return true;
                if (lp < cp) return false;
            }
            // Same numbers: a stable release supersedes a pre-release of it
            // (1.2.0 > 1.2.0b / 1.2.0-beta)
            return c.pre && !l.pre;
        },

        // ── Firmware flashing ──────────────────────────────────────────────

        /** Flash the selected firmware: direct URL, selected version or latest */
        flashFirmware() {
            let binUrl = this.latestFirmwareBinUrl;
            if (this.advancedFirmwareMode) {
                if (this.firmwareDirectUrl && this.firmwareDirectUrl.trim()) {
                    binUrl = this.firmwareDirectUrl.trim();
                } else if (this.selectedFirmwareVersion) {
                    const rel = this.firmwareReleases.find(r => r.version === this.selectedFirmwareVersion);
                    if (rel && rel.binUrl) binUrl = rel.binUrl;
                }
            }

            if (!binUrl) {
                this.log('No firmware binary URL available — run a firmware check first', 'warning');
                return;
            }
            this.startFlash(binUrl, false);
        },

        /**
         * Flash the change-bootloader-usb.bin file to switch the device from UART
         * SAM-BA bootloader back to the USB/UF2 bootloader.
         * After this, OTA flashing will no longer be possible without re-applying
         * the UART bootloader via USB.
         */
        switchToUsbBootloader() {
            const binUrl = 'https://raw.githubusercontent.com/openenergymonitor/emon32-fw/main/bin/bootloaders/change-bootloader-usb.bin';
            this.startFlash(binUrl, true);
        },

        startFlash(url, switchingBootloader) {
            this.clearFlashTimers();
            clearTimeout(this._reloadTimer);
            this._switchingBootloader = switchingBootloader;
            this.flashingFirmware = true;
            this.flashStatus = 'started';
            this.flashMessage = '';
            this.flashProgress = 0;
            // What the update entity still says about an earlier flash is not about this one
            this._updateInProgress = false;
            this._resultReceived = false;
            const startTimer = setTimeout(() => this.giveNoFlashVerdict(), FLASH_START_MS);
            this._flashStartTimer = startTimer;

            const service = this.deviceName + '_flash_emontx';
            // An empty SHA256: the download is flashed without that check
            const data = { url: url, firmware_sha256: '' };
            const failed = (err) => {
                // Too late to matter: the flash was seen to start, or it is not the latest one
                if (this._flashStartTimer !== startTimer || this.flashStatus !== 'started') return;
                const e = err?.error || err;
                this.clearFlashTimers();
                this.flashingFirmware = false;
                this.flashStatus = 'failed';
                this.flashMessage = e?.message || 'unknown error';
                this.log('Could not start the flash: ' + this.flashMessage, 'error');
            };
            if (this.hass && this.hass.callService) {
                Promise.resolve(this.hass.callService('esphome', service, data)).catch(failed);
            } else if (this.ws) {
                // Reached by the bootloader switch when the panel has no hass object
                this.callBackend({
                    type: 'call_service',
                    domain: 'esphome',
                    service: service,
                    service_data: data
                }).catch(failed);
            }
        },

        // The state of the update entity
        handleUpdateState(msg) {
            if (msg.in_progress) {
                // Progress that comes after the result line must not erase the result
                if (this._resultReceived) return;
                // A flash not started here, as from the update card of Home Assistant
                if (!this._updateInProgress && !this.flashingFirmware) this._switchingBootloader = false;
                this.clearFlashTimers();
                clearTimeout(this._reloadTimer);
                this._updateInProgress = true;
                this.flashingFirmware = true;
                this.flashStatus = 'flashing';
                this.flashMessage = '';
                this.flashProgress = msg.percentage || 0;
            } else {
                this._resultReceived = false;
                if (!this._updateInProgress) return;
                this._updateInProgress = false;
                if (this.flashingFirmware) {
                    this._flashResultTimer = setTimeout(() => this.giveNoFlashVerdict(), FLASH_RESULT_MS);
                }
            }
        },

        // One of the two result lines, said by ESPHome on the port
        handleFlashResult(line) {
            this.clearFlashTimers();
            // Until the update entity says the flash has ended
            this._resultReceived = !!this._updateInProgress;
            this.flashingFirmware = false;
            if (line.startsWith(FLASH_FAILED_LINE)) {
                this.flashStatus = 'failed';
                this.flashMessage = line.slice(FLASH_FAILED_LINE.length);
                this.log('Firmware flash failed: ' + this.flashMessage, 'error');
            } else {
                this.flashStatus = 'complete';
                this.flashMessage = '';
                this.firmwareUpdateAvailable = false;
                this.saveFirmwareSettings();
                this.log('Firmware flash complete — device is rebooting', 'info');
                this.reloadAfterFlash();
            }
        },

        // The flash has ended, or never began, and no result line came
        giveNoFlashVerdict() {
            this.clearFlashTimers();
            this.flashingFirmware = false;
            this.flashStatus = 'unknown';
            this.flashMessage = '';
            this.reloadAfterFlash();
        },

        reloadAfterFlash() {
            // After the USB bootloader switch the device no longer runs the firmware
            if (this._switchingBootloader) return;
            clearTimeout(this._reloadTimer);
            // Same boot delay as confirmReboot(). Clearing the last check makes the
            // version parsed from 'l' re-check GitHub, so the badge matches what was flashed.
            this._reloadTimer = setTimeout(() => {
                this.log('Reloading device configuration after the flash...', 'info');
                this.firmwareLastCheck = 0;
                this.loadConfig();
            }, 5000);
        },

        clearFlashTimers() {
            clearTimeout(this._flashStartTimer);
            clearTimeout(this._flashResultTimer);
        },

        // Forget the flash: another device is shown
        resetFlash() {
            this.clearFlashTimers();
            clearTimeout(this._reloadTimer);
            this._updateInProgress = false;
            this._resultReceived = false;
            this._switchingBootloader = false;
            this.flashingFirmware = false;
            this.flashStatus = null;
            this.flashMessage = '';
            this.flashProgress = 0;
        }
    }
};
