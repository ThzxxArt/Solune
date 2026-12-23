package com.thzxxart.solune;

import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.Window;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import androidx.activity.OnBackPressedCallback;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.CapConfig;

/**
 * Solune mobile shell activity.
 *
 * <p>The bundled setup page (native/shell) probes the Solune server first and then calls the
 * {@code SoluneNative.connect(url)} JavaScript bridge. The URL is stored in private preferences and
 * the activity is recreated so Capacitor boots directly against that server with its bridge injected
 * into the configured origin. A local error page ({@code error.html}) always stays reachable and can
 * retry or return to the bundled setup flow thanks to the localhost allowlist.</p>
 */
public class MainActivity extends BridgeActivity {
    private static final String PREFS_NAME = "solune_native";
    private static final String KEY_ACTIVE_SERVER = "active_server_url";
    private static final String KEY_LAST_SERVER = "last_server_url";
    private static final String LOCAL_HOST = "localhost";
    private static final String USER_AGENT_SUFFIX = "SoluneMobile/0.1.0 Android";
    private static final int SHELL_BACKGROUND = Color.parseColor("#070810");

    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        String active = prefs.getString(KEY_ACTIVE_SERVER, null);

        CapConfig.Builder builder =
            new CapConfig.Builder(this)
                .setHostname(LOCAL_HOST)
                // Use http://localhost for the bundled setup/error pages so probing plain-HTTP LAN
                // servers is not blocked as mixed content; localhost is still a secure context.
                .setAndroidScheme("http")
                .setErrorPath("error.html")
                // Keep local error/setup pages inside the WebView while external links still open
                // in the system browser through Capacitor's default navigation policy.
                .setAllowNavigation(new String[] { LOCAL_HOST })
                .setBackgroundColor("#070810")
                .setLoggingEnabled((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0)
                .setAppendedUserAgentString(USER_AGENT_SUFFIX);
        if (active != null && ServerUrlPolicy.isValidServerUrl(active)) {
            builder.setServerUrl(active.trim());
        }
        this.config = builder.create();

        super.onCreate(savedInstanceState);

        configureSystemBars();
        installNativeBridge();
        registerBackNavigation();
    }

    private void configureSystemBars() {
        Window window = getWindow();
        window.setStatusBarColor(SHELL_BACKGROUND);
        window.setNavigationBarColor(SHELL_BACKGROUND);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            window.setNavigationBarContrastEnforced(false);
            window.setStatusBarContrastEnforced(false);
        }
        int flags = window.getDecorView().getSystemUiVisibility();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            flags &= ~View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        }
        window.getDecorView().setSystemUiVisibility(flags);
    }

    private void installNativeBridge() {
        if (bridge == null) return;
        WebView webView = bridge.getWebView();
        if (webView == null) return;
        webView.addJavascriptInterface(new SoluneNativeBridge(this), "SoluneNative");
    }

    private void registerBackNavigation() {
        getOnBackPressedDispatcher()
            .addCallback(
                this,
                new OnBackPressedCallback(true) {
                    @Override
                    public void handleOnBackPressed() {
                        WebView webView = bridge != null ? bridge.getWebView() : null;
                        if (webView != null && webView.canGoBack()) {
                            webView.goBack();
                            return;
                        }
                        moveTaskToBack(true);
                    }
                }
            );
    }

    private String currentWebUrl() {
        if (bridge == null) return "";
        WebView webView = bridge.getWebView();
        if (webView == null) return "";
        String url = webView.getUrl();
        return url == null ? "" : url;
    }

    private boolean isLocalPage(String rawUrl) {
        return ServerUrlPolicy.isLocalPage(rawUrl);
    }

    private boolean isConfiguredServerPage(String rawUrl) {
        return ServerUrlPolicy.isConfiguredServerPage(prefs.getString(KEY_ACTIVE_SERVER, null), rawUrl);
    }

    private final class SoluneNativeBridge {
        private final MainActivity activity;

        SoluneNativeBridge(MainActivity activity) {
            this.activity = activity;
        }

        /** Persist a validated server URL and recreate the activity against it. */
        @JavascriptInterface
        public void connect(final String rawUrl) {
            final String url = rawUrl == null ? "" : rawUrl.trim();
            if (!ServerUrlPolicy.isValidServerUrl(url)) return;
            activity.runOnUiThread(
                () -> {
                    if (!activity.isLocalPage(activity.currentWebUrl())) return;
                    activity
                        .prefs
                        .edit()
                        .putString(KEY_ACTIVE_SERVER, url)
                        .putString(KEY_LAST_SERVER, url)
                        .apply();
                    activity.recreate();
                }
            );
        }

        /** Clear the active server and return to the bundled setup page. */
        @JavascriptInterface
        public void openSetup() {
            activity.runOnUiThread(
                () -> {
                    String current = activity.currentWebUrl();
                    if (!activity.isLocalPage(current) && !activity.isConfiguredServerPage(current)) {
                        return;
                    }
                    activity.prefs.edit().remove(KEY_ACTIVE_SERVER).apply();
                    WebView webView = activity.bridge != null ? activity.bridge.getWebView() : null;
                    if (webView != null) {
                        // Load the bundled setup page explicitly with ?setup=1 so the shell does not
                        // immediately auto-connect back to the previous server from localStorage.
                        webView.loadUrl("http://localhost/index.html?setup=1");
                    } else {
                        activity.recreate();
                    }
                }
            );
        }

        /** Synchronous helper used by the setup/error pages to prefill the last known server. */
        @JavascriptInterface
        public String getLastUrl() {
            if (!activity.isLocalPage(activity.currentWebUrl())) return "";
            String active = activity.prefs.getString(KEY_ACTIVE_SERVER, null);
            if (active != null && !active.isEmpty()) return active;
            String last = activity.prefs.getString(KEY_LAST_SERVER, "");
            return last == null ? "" : last;
        }

        /** Forget the saved server address (only from a local setup/error page). */
        @JavascriptInterface
        public void clearLastUrl() {
            activity.runOnUiThread(
                () -> {
                    if (!activity.isLocalPage(activity.currentWebUrl())) return;
                    activity.prefs.edit().remove(KEY_ACTIVE_SERVER).remove(KEY_LAST_SERVER).apply();
                }
            );
        }
    }
}
