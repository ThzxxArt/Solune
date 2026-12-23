import { defineComponent, h, type VNode } from 'vue'
import { vi } from 'vitest'

function renderSlot(slots: Record<string, any>, name = 'default', props?: any): VNode[] {
  return slots[name] ? slots[name](props) : []
}

export const NButton = defineComponent({
  name: 'NButton',
  inheritAttrs: false,
  props: {
    loading: Boolean,
    disabled: Boolean,
    type: String,
    size: String,
    secondary: Boolean,
    quaternary: Boolean,
    dashed: Boolean,
    block: Boolean,
    circle: Boolean,
  },
  setup(props, { attrs, slots }) {
    return () =>
      h(
        'button',
        {
          ...attrs,
          disabled: props.disabled || undefined,
          'data-loading': props.loading ? 'true' : undefined,
          class: ['n-button', attrs.class],
        },
        [...renderSlot(slots, 'icon'), ...renderSlot(slots)],
      )
  },
})

export const NInput = defineComponent({
  name: 'NInput',
  inheritAttrs: false,
  props: {
    value: { type: [String, Number], default: '' },
    type: { type: String, default: 'text' },
    placeholder: String,
    disabled: Boolean,
    maxlength: [Number, String],
    autocomplete: String,
    showPasswordOn: String,
    clearable: Boolean,
    autosize: [Boolean, Object],
  },
  emits: ['update:value'],
  setup(props, { attrs, emit }) {
    const onInput = (event: Event) => emit('update:value', (event.target as HTMLInputElement).value)
    return () => {
      const common = {
        ...attrs,
        value: props.value ?? '',
        disabled: props.disabled || undefined,
        placeholder: props.placeholder,
        onInput,
      }
      if (props.type === 'textarea') {
        return h('textarea', { ...common, class: ['n-input', 'n-input--textarea', attrs.class] })
      }
      return h('input', {
        ...common,
        type: props.type === 'password' ? 'password' : 'text',
        maxlength: props.maxlength,
        autocomplete: props.autocomplete,
        class: ['n-input', attrs.class],
      })
    }
  },
})

export const NInputNumber = defineComponent({
  name: 'NInputNumber',
  inheritAttrs: false,
  props: {
    value: { type: [Number, String], default: null },
    min: Number,
    max: Number,
  },
  emits: ['update:value'],
  setup(props, { attrs, emit }) {
    return () =>
      h('input', {
        ...attrs,
        type: 'number',
        value: props.value ?? '',
        class: ['n-input-number', attrs.class],
        onInput: (event: Event) => {
          const raw = (event.target as HTMLInputElement).value
          emit('update:value', raw === '' ? null : Number(raw))
        },
      })
  },
})

export const NSelect = defineComponent({
  name: 'NSelect',
  inheritAttrs: false,
  props: {
    value: { type: [String, Number, Array, null], default: null },
    options: { type: Array as () => { label: string; value: any }[], default: () => [] },
    disabled: Boolean,
    multiple: Boolean,
    filterable: Boolean,
    placeholder: String,
  },
  emits: ['update:value'],
  setup(props, { attrs, emit }) {
    return () => {
      const selectedValues = Array.isArray(props.value) ? props.value : []
      const selectProps: Record<string, any> = {
        ...attrs,
        multiple: props.multiple || undefined,
        disabled: props.disabled || undefined,
        class: ['n-select', attrs.class],
        onChange: (event: Event) => {
          const target = event.target as HTMLSelectElement
          if (props.multiple) {
            emit(
              'update:value',
              Array.from(target.selectedOptions).map((option) => option.value),
            )
          } else {
            emit('update:value', target.value)
          }
        },
      }
      if (!Array.isArray(props.value)) selectProps.value = props.value ?? ''
      return h(
        'select',
        selectProps,
        (props.options || []).map((option) =>
          h(
            'option',
            {
              value: option.value,
              selected: props.multiple ? selectedValues.includes(option.value) : undefined,
            },
            option.label,
          ),
        ),
      )
    }
  },
})

export const NSwitch = defineComponent({
  name: 'NSwitch',
  inheritAttrs: false,
  props: {
    value: Boolean,
    loading: Boolean,
    disabled: Boolean,
    size: String,
  },
  emits: ['update:value'],
  setup(props, { attrs, emit }) {
    return () =>
      h('button', {
        ...attrs,
        type: 'button',
        class: ['n-switch', attrs.class],
        'data-value': String(!!props.value),
        'data-loading': props.loading ? 'true' : undefined,
        disabled: props.disabled || props.loading || undefined,
        onClick: () => emit('update:value', !props.value),
      })
  },
})

export const NCheckboxGroup = defineComponent({
  name: 'NCheckboxGroup',
  inheritAttrs: false,
  props: { value: { type: Array, default: () => [] } },
  emits: ['update:value'],
  setup(_, { attrs, slots }) {
    return () => h('div', { ...attrs, class: ['n-checkbox-group', attrs.class] }, renderSlot(slots))
  },
})

export const NCheckbox = defineComponent({
  name: 'NCheckbox',
  inheritAttrs: false,
  props: { value: String, label: String, checked: Boolean },
  setup(props, { attrs }) {
    return () =>
      h('label', { ...attrs, class: ['n-checkbox', attrs.class] }, [
        h('input', { type: 'checkbox', value: props.value, checked: props.checked || undefined }),
        h('span', props.label || props.value),
      ])
  },
})

export const NForm = defineComponent({
  name: 'NForm',
  inheritAttrs: false,
  props: { labelPlacement: String },
  setup(_, { attrs, slots }) {
    return () => h('form', { ...attrs, class: ['n-form', attrs.class] }, renderSlot(slots))
  },
})

export const NFormItem = defineComponent({
  name: 'NFormItem',
  inheritAttrs: false,
  props: { label: String },
  setup(props, { attrs, slots }) {
    return () =>
      h('div', { ...attrs, class: ['n-form-item', attrs.class] }, [
        props.label ? h('label', { class: 'n-form-item-label' }, props.label) : null,
        ...renderSlot(slots),
      ])
  },
})

export const NTag = defineComponent({
  name: 'NTag',
  inheritAttrs: false,
  props: { type: String, size: String, bordered: Boolean, color: Object },
  setup(props, { attrs, slots }) {
    return () =>
      h(
        'span',
        {
          ...attrs,
          class: ['n-tag', attrs.class],
          'data-type': props.type || 'default',
        },
        renderSlot(slots),
      )
  },
})

export const NAlert = defineComponent({
  name: 'NAlert',
  props: { type: String, showIcon: Boolean },
  setup(_, { attrs, slots }) {
    return () => h('div', { ...attrs, class: ['n-alert', attrs.class] }, renderSlot(slots))
  },
})

export const NSpin = defineComponent({
  name: 'NSpin',
  props: { size: String },
  setup(_, { attrs, slots }) {
    return () => h('span', { ...attrs, class: ['n-spin', attrs.class] }, renderSlot(slots))
  },
})

export const NProgress = defineComponent({
  name: 'NProgress',
  inheritAttrs: false,
  props: { type: String, percentage: Number, height: Number, showIndicator: Boolean, color: String, railColor: String },
  setup(props, { attrs }) {
    return () =>
      h('div', {
        ...attrs,
        class: ['n-progress', attrs.class],
        'data-percentage': String(props.percentage ?? 0),
      })
  },
})

export const NTooltip = defineComponent({
  name: 'NTooltip',
  inheritAttrs: false,
  setup(_, { attrs, slots }) {
    return () =>
      h('span', { ...attrs, class: ['n-tooltip', attrs.class] }, [
        ...renderSlot(slots, 'trigger'),
        h('span', { class: 'n-tooltip-content' }, renderSlot(slots)),
      ])
  },
})

export const NPopconfirm = defineComponent({
  name: 'NPopconfirm',
  inheritAttrs: false,
  setup(_, { attrs, slots }) {
    const onPositiveClick = (attrs.onPositiveClick || attrs['onPositive-click']) as (() => void) | undefined
    return () =>
      h('div', { class: 'n-popconfirm' }, [
        ...renderSlot(slots, 'trigger'),
        h('div', { class: 'n-popconfirm-body' }, renderSlot(slots)),
        h(
          'button',
          {
            type: 'button',
            class: 'popconfirm-confirm',
            onClick: () => onPositiveClick?.(),
          },
          'confirm',
        ),
      ])
  },
})

export const NModal = defineComponent({
  name: 'NModal',
  inheritAttrs: false,
  props: { show: Boolean, title: String, preset: String, bordered: Boolean },
  emits: ['update:show'],
  setup(props, { attrs, slots }) {
    return () => {
      if (!props.show) return null
      return h('div', { ...attrs, class: ['n-modal', attrs.class] }, [
        props.title ? h('div', { class: 'n-modal-title' }, props.title) : null,
        h('div', { class: 'n-modal-body' }, renderSlot(slots)),
        h('div', { class: 'n-modal-footer' }, renderSlot(slots, 'footer')),
      ])
    }
  },
})

export const NDrawer = defineComponent({
  name: 'NDrawer',
  inheritAttrs: false,
  props: { show: Boolean, width: [Number, String], placement: String },
  emits: ['update:show'],
  setup(props, { attrs, slots }) {
    return () => {
      if (!props.show) return null
      return h('div', { ...attrs, class: ['n-drawer', attrs.class] }, renderSlot(slots))
    }
  },
})

export const NDrawerContent = defineComponent({
  name: 'NDrawerContent',
  inheritAttrs: false,
  props: { title: String, closable: Boolean },
  setup(props, { attrs, slots }) {
    return () =>
      h('div', { ...attrs, class: ['n-drawer-content', attrs.class] }, [
        props.title ? h('div', { class: 'n-drawer-title' }, props.title) : null,
        h('div', { class: 'n-drawer-body' }, renderSlot(slots)),
        h('div', { class: 'n-drawer-footer' }, renderSlot(slots, 'footer')),
      ])
  },
})

export const NDataTable = defineComponent({
  name: 'NDataTable',
  inheritAttrs: false,
  props: {
    columns: { type: Array as () => any[], default: () => [] },
    data: { type: Array as () => any[], default: () => [] },
    loading: Boolean,
    bordered: Boolean,
    rowKey: [Function, String],
    scrollX: [Number, String],
    maxHeight: [Number, String],
    size: String,
  },
  setup(props, { attrs }) {
    return () =>
      h(
        'div',
        { ...attrs, class: ['n-data-table', attrs.class], 'data-loading': props.loading ? 'true' : undefined },
        (props.data || []).map((row, rowIndex) => {
          const key = typeof props.rowKey === 'function' ? props.rowKey(row) : String(props.rowKey ?? rowIndex)
          return h(
            'div',
            { class: 'n-data-table-row', key },
            (props.columns || []).map((column) => {
              const content = column.render ? column.render(row, rowIndex) : row[column.key]
              const children = content === null || content === undefined ? [] : Array.isArray(content) ? content : [content]
              return h(
                'div',
                { class: ['n-data-table-cell', `cell-${String(column.key)}`], 'data-key': String(column.key) },
                typeof content === 'string' || typeof content === 'number' ? [String(content)] : children,
              )
            }),
          )
        }),
      )
  },
})

const slotWrapper = (name: string) =>
  defineComponent({
    name,
    inheritAttrs: false,
    setup(_, { attrs, slots }) {
      return () => h('div', { ...attrs, class: [`n-${name}`, attrs.class] }, renderSlot(slots))
    },
  })

export const NConfigProvider = defineComponent({
  name: 'NConfigProvider',
  inheritAttrs: false,
  props: {
    theme: { type: [Object, String], default: undefined },
    themeOverrides: { type: Object, default: undefined },
    locale: { type: Object, default: undefined },
    dateLocale: { type: Object, default: undefined },
  },
  setup(_, { attrs, slots }) {
    return () => h('div', { ...attrs, class: ['n-config-provider', attrs.class] }, renderSlot(slots))
  },
})
export const NMessageProvider = slotWrapper('message-provider')
export const NDialogProvider = slotWrapper('dialog-provider')

export const darkTheme = { name: 'darkTheme' }
export const zhCN = { name: 'zhCN' }
export const dateZhCN = { name: 'dateZhCN' }

export const createDiscreteApi = vi.fn((..._apis: string[]) => ({
  message: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
  dialog: { warning: vi.fn(), error: vi.fn(), info: vi.fn(), success: vi.fn() },
  notification: { create: vi.fn() },
}))

export const NAIVE_FEEDBACK = {
  success: vi.fn(),
  error: vi.fn(),
  warning: vi.fn(),
  info: vi.fn(),
}
