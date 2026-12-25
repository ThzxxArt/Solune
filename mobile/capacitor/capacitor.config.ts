import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'com.thzxxart.solune',
  appName: 'Solune 拾光',
  webDir: '../../native/shell',
  loggingBehavior: 'debug',
  backgroundColor: '#070810',
  server: {
    hostname: 'localhost',
    androidScheme: 'http',
    iosScheme: 'capacitor',
    errorPath: 'error.html',
    // iOS loads the configured server inside the WebView from the bundled setup page.
    // Android overrides this with a localhost-only allowlist because MainActivity sets
    // server.url dynamically from native preferences.
    allowNavigation: ['*'],
  },
  android: {
    backgroundColor: '#070810',
    appendUserAgent: 'SoluneMobile/0.1.13 Android',
  },
  ios: {
    contentInset: 'automatic',
    backgroundColor: '#070810',
    appendUserAgent: 'SoluneMobile/0.1.13 iOS',
  },
}

export default config
