/**
 * Migration Banner Component
 * Notice shown on every tab of the last 1.x versions: version 2.0 needs a new
 * ESPHome configuration on the device, and no longer works with the
 * emontx_ha_bridge and emontx_updater components.
 */
EmonVue.component('migration-banner', {
    props: {
        t: Object
    },
    template: `
        <div class="alert alert-warning migration-banner" role="alert">
            <strong>⚠️ {{ t.migration.title }}</strong>
            <span>{{ t.migration.message }}</span>
            <a href="https://github.com/FredM67/ha-emon-config/blob/main/MIGRATION.md" target="_blank" rel="noopener">{{ t.migration.link }}</a>
        </div>
    `
});
