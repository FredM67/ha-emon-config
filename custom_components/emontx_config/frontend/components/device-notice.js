/**
 * Device Notice Component
 * Shown in place of the tabs while the selected device cannot be used:
 * it still runs the 1.x configuration ('old_config'), it is not connected to
 * Home Assistant ('offline'), or there is no such device ('none').
 */
EmonVue.component('device-notice', {
    props: {
        t: Object,
        kind: String
    },
    template: `
        <div :class="['alert', kind === 'offline' ? 'alert-info' : 'alert-warning', 'device-notice']" role="status">
            <template v-if="kind === 'old_config'">
                <strong>{{ t.deviceNotice.oldConfigTitle }}</strong>
                <p>{{ t.deviceNotice.oldConfigMessage }}</p>
                <a href="https://github.com/FredM67/ha-emon-config/blob/main/MIGRATION.md" target="_blank" rel="noopener">{{ t.deviceNotice.oldConfigLink }}</a>
            </template>
            <template v-else-if="kind === 'offline'">
                <strong>{{ t.deviceNotice.offlineTitle }}</strong>
                <p>{{ t.deviceNotice.offlineMessage }}</p>
            </template>
            <template v-else>
                <strong>{{ t.deviceNotice.noneTitle }}</strong>
                <p>{{ t.deviceNotice.noneMessage }}</p>
                <a href="https://github.com/FredM67/ha-emon-config#esphome-setup" target="_blank" rel="noopener">{{ t.deviceNotice.noneLink }}</a>
            </template>
        </div>
    `
});
