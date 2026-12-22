const CompA = { name: 'CompA', template: '<div class="a" />' }
const CompB = { name: 'CompB', template: '<div class="b" />' }

export default {
  activate(ctx) {
    ctx.registerSlot('home.sections', { id: 'beta', order: 20, component: CompA })
    ctx.registerSlot('home.sections', { id: 'alpha', order: 10, component: CompB })
    // non-component entry is ignored
    ctx.registerSlot('home.sections', { id: 'ignored' })
    // entry without id gets `${pluginId}:${list.length}`
    ctx.registerSlot('home.sections', { component: CompA })
    // same id again replaces the previous entry and re-sorts
    ctx.registerSlot('home.sections', { id: 'alpha', order: 5, component: CompA })
  },
}
