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
    computed: {
        // The message cut at the two component names, so that they can be emphasised
        // without HTML in the translation files
        messageParts() {
            return this.t.migration.message
                .split(/(emontx_ha_bridge|emontx_updater)/)
                .map((text, i) => ({ text, isName: i % 2 === 1 }));
        }
    },
    template: `
        <div class="alert alert-warning migration-banner" role="alert">
            <strong>⚠️ {{ t.migration.title }}</strong>
            <span><template v-for="(part, i) in messageParts" :key="i"><code v-if="part.isName">{{ part.text }}</code><template v-else>{{ part.text }}</template></template></span>
            <a href="https://github.com/FredM67/ha-emon-config/blob/main/MIGRATION.md" target="_blank" rel="noopener">{{ t.migration.link }}</a>
        </div>
    `
});
