package com.thzxxart.solune;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Looper;
import android.util.Base64;
import android.view.View;
import android.view.Window;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import android.widget.Toast;
import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.CapConfig;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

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
    private static final String PENDING_SAVE_FILE = "pending-solune-save.bin";
    private static final String USER_AGENT_SUFFIX = "SoluneMobile/0.1.18 Android";
    private static final int SHELL_BACKGROUND = Color.parseColor("#070810");

    private SharedPreferences prefs;
    private ActivityResultLauncher<Intent> saveFileLauncher;
    private final AtomicBoolean saveBusy = new AtomicBoolean(false);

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
            builder.setServerUrl(ServerUrlPolicy.normalizeServerUrl(active));
        }
        this.config = builder.create();

        super.onCreate(savedInstanceState);

        saveFileLauncher =
            registerForActivityResult(
                new ActivityResultContracts.StartActivityForResult(),
                result -> {
                    Uri uri = null;
                    if (result.getResultCode() == Activity.RESULT_OK && result.getData() != null) {
                        uri = result.getData().getData();
                    }
                    onSaveFileResult(uri);
                }
            );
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
                        String current = webView != null && webView.getUrl() != null ? webView.getUrl() : "";
                        // Never replay a failed URL from the local error page in a back loop.
                        if (ServerUrlPolicy.isErrorPage(current)) {
                            moveTaskToBack(true);
                            return;
                        }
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

    /** Read the current WebView URL safely from the JavaBridge thread. */
    private String currentWebUrlSafely() {
        if (Looper.myLooper() == Looper.getMainLooper()) return currentWebUrl();
        AtomicReference<String> result = new AtomicReference<>("");
        CountDownLatch latch = new CountDownLatch(1);
        runOnUiThread(
            () -> {
                result.set(currentWebUrl());
                latch.countDown();
            }
        );
        try {
            latch.await(500, TimeUnit.MILLISECONDS);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
        return result.get();
    }

    private boolean isLocalPage(String rawUrl) {
        return ServerUrlPolicy.isLocalPage(rawUrl);
    }

    private boolean isConfiguredServerPage(String rawUrl) {
        return ServerUrlPolicy.isConfiguredServerPage(prefs.getString(KEY_ACTIVE_SERVER, null), rawUrl);
    }

    private File pendingSaveFile() {
        return new File(getCacheDir(), PENDING_SAVE_FILE);
    }

    private void onSaveFileResult(Uri uri) {
        final File source = pendingSaveFile();
        if (uri == null) {
            source.delete();
            saveBusy.set(false);
            Toast.makeText(this, "已取消保存", Toast.LENGTH_SHORT).show();
            return;
        }
        new Thread(
            () -> {
                boolean saved = false;
                if (source.isFile() && source.length() > 0) {
                    try (
                        FileInputStream in = new FileInputStream(source);
                        OutputStream out = getContentResolver().openOutputStream(uri)
                    ) {
                        if (out != null) {
                            byte[] buffer = new byte[64 * 1024];
                            int read;
                            while ((read = in.read(buffer)) > 0) {
                                out.write(buffer, 0, read);
                            }
                            out.flush();
                            saved = true;
                        }
                    } catch (Exception ignored) {
                        /* reported below */
                    }
                }
                source.delete();
                saveBusy.set(false);
                final boolean success = saved;
                runOnUiThread(
                    () -> Toast.makeText(this, success ? "已保存到所选位置" : "保存失败", Toast.LENGTH_SHORT).show()
                );
            }
        ).start();
    }

    private final class SoluneNativeBridge {
        private final MainActivity activity;

        SoluneNativeBridge(MainActivity activity) {
            this.activity = activity;
        }

        /** Persist a validated server URL and recreate the activity against it. */
        @JavascriptInterface
        public void connect(final String rawUrl) {
            final String url = ServerUrlPolicy.normalizeServerUrl(rawUrl);
            if (url == null) return;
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
                        webView.clearHistory();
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
            String current = activity.currentWebUrlSafely();
            if (!activity.isLocalPage(current)) return "";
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

        /** Open web/mail/phone links in the system browser from configured app pages. */
        @JavascriptInterface
        public boolean openExternal(final String rawUrl) {
            if (!ServerUrlPolicy.isExternalLink(rawUrl)) return false;
            String page = activity.currentWebUrlSafely();
            if (!activity.isConfiguredServerPage(page) && !activity.isLocalPage(page)) return false;
            final String url = rawUrl.trim();
            activity.runOnUiThread(
                () -> {
                    String current = activity.currentWebUrl();
                    if (!activity.isConfiguredServerPage(current) && !activity.isLocalPage(current)) return;
                    try {
                        Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
                        activity.startActivity(intent);
                    } catch (Exception error) {
                        Toast.makeText(activity, "无法打开外部链接", Toast.LENGTH_SHORT).show();
                    }
                }
            );
            return true;
        }

        /**
         * Save a base64 file using the system document picker (works on scoped storage without
         * storage permissions). Only configured app pages or bundled shell pages may call this.
         * Bytes are staged in the cache directory so configuration changes while the picker is open
         * do not lose the pending file; only one save can be pending at a time.
         */
        @JavascriptInterface
        public boolean saveFile(final String rawName, final String mime, final String base64) {
            if (!DownloadPolicy.isValidSaveRequest(base64)) return false;
            String page = activity.currentWebUrlSafely();
            if (!activity.isConfiguredServerPage(page) && !activity.isLocalPage(page)) return false;
            if (!activity.saveBusy.compareAndSet(false, true)) return false;
            final String filename = DownloadPolicy.sanitizeFilename(rawName);
            final String mimeType = DownloadPolicy.sanitizeMimeType(mime);
            byte[] decoded;
            try {
                decoded = Base64.decode(base64, Base64.DEFAULT);
            } catch (IllegalArgumentException error) {
                activity.saveBusy.set(false);
                return false;
            }
            if (!DownloadPolicy.isValidSaveSize(decoded.length)) {
                activity.saveBusy.set(false);
                return false;
            }
            final File target = activity.pendingSaveFile();
            try (FileOutputStream out = new FileOutputStream(target)) {
                out.write(decoded);
                out.flush();
            } catch (Exception error) {
                target.delete();
                activity.saveBusy.set(false);
                return false;
            }
            activity.runOnUiThread(
                () -> {
                    String current = activity.currentWebUrl();
                    if (!activity.isConfiguredServerPage(current) && !activity.isLocalPage(current)) {
                        activity.saveBusy.set(false);
                        target.delete();
                        return;
                    }
                    if (activity.saveFileLauncher == null) {
                        activity.saveBusy.set(false);
                        target.delete();
                        return;
                    }
                    try {
                        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
                        intent.addCategory(Intent.CATEGORY_OPENABLE);
                        intent.setType(mimeType);
                        intent.putExtra(Intent.EXTRA_TITLE, filename);
                        activity.saveFileLauncher.launch(intent);
                    } catch (Exception error) {
                        activity.saveBusy.set(false);
                        target.delete();
                        Toast.makeText(activity, "无法打开保存窗口", Toast.LENGTH_SHORT).show();
                    }
                }
            );
            return true;
        }
    }
}
