import type { GlobalThemeOverrides } from 'naive-ui'
import { createDiscreteApi, darkTheme } from 'naive-ui'

export const themeOverrides: GlobalThemeOverrides = {
  common: {
    primaryColor: '#f6b64b',
    primaryColorHover: '#ffd27a',
    primaryColorPressed: '#d99a34',
    primaryColorSuppl: '#f08a4b',
    infoColor: '#5b8cff',
    infoColorHover: '#7ea5ff',
    infoColorSuppl: '#8b6cff',
    successColor: '#3ecf8e',
    warningColor: '#f6b64b',
    errorColor: '#f26d6d',
    bodyColor: 'transparent',
    cardColor: '#0f1326',
    modalColor: '#101528',
    popoverColor: '#12172c',
    tableColor: 'transparent',
    tableHeaderColor: 'rgba(255,255,255,0.04)',
    inputColor: 'rgba(255,255,255,0.05)',
    inputColorDisabled: 'rgba(255,255,255,0.02)',
    actionColor: 'rgba(255,255,255,0.03)',
    borderColor: 'rgba(255,255,255,0.1)',
    dividerColor: 'rgba(255,255,255,0.08)',
    textColorBase: '#f4f5f8',
    textColor1: '#f4f5f8',
    textColor2: 'rgba(244,245,248,0.72)',
    textColor3: 'rgba(244,245,248,0.5)',
    borderRadius: '12px',
    borderRadiusSmall: '9px',
    fontFamily: '"PingFang SC","HarmonyOS Sans SC","MiSans","Noto Sans CJK SC","Microsoft YaHei",system-ui,sans-serif',
  },
  Card: { borderRadius: '18px', color: 'rgba(255,255,255,0.035)', borderColor: 'rgba(255,255,255,0.09)' },
  Button: { fontWeight: '600' },
  DataTable: { thColor: 'rgba(255,255,255,0.04)', tdColor: 'transparent', borderColor: 'rgba(255,255,255,0.07)' },
  Tag: { borderRadius: '8px' },
  Dialog: { color: '#11162b', borderRadius: '20px' },
}

export const { message, dialog, notification } = createDiscreteApi(['message', 'dialog', 'notification'], {
  configProviderProps: { theme: darkTheme, themeOverrides },
})

export { darkTheme }
