import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'com.thzxxart.solune',
  appName: 'Solune 拾光',
  webDir: 'www',
  server: {
    // Point to your Solune server. http://10.0.2.2:8000 is the Android emulator's host loopback.
    // Use an https:// origin for production.
    url: process.env.SOLUNE_MOBILE_URL || 'http://10.0.2.2:8000',
    cleartext: true,
  },
  android: {
    backgroundColor: '#070810',
  },
  ios: {
    contentInset: 'automatic',
  },
}

export default config
