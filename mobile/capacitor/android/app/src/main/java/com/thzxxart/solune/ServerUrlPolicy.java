package com.thzxxart.solune;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;

/** Pure-Java URL policy shared by the Android shell and its JVM unit tests. */
final class ServerUrlPolicy {
    private ServerUrlPolicy() {}

    /** Validate a user-supplied server URL before persisting it. */
    static boolean isValidServerUrl(String raw) {
        URI uri = parse(raw);
        if (uri == null) return false;
        String scheme = uri.getScheme();
        if (scheme == null) return false;
        String lower = scheme.toLowerCase(Locale.ROOT);
        if (!lower.equals("http") && !lower.equals("https")) return false;
        String host = uri.getHost();
        if (host == null || host.isEmpty()) return false;
        return uri.getUserInfo() == null || uri.getUserInfo().isEmpty();
    }

    /** Whether the current WebView page is one of the bundled localhost setup/error pages. */
    static boolean isLocalPage(String rawUrl) {
        URI uri = parse(rawUrl);
        if (uri == null || uri.getHost() == null) return false;
        return "localhost".equalsIgnoreCase(uri.getHost());
    }

    /** Whether the current page belongs to the same origin as the configured server. */
    static boolean isConfiguredServerPage(String activeServer, String rawUrl) {
        URI expected = parse(activeServer);
        URI current = parse(rawUrl);
        if (expected == null || current == null) return false;
        if (expected.getScheme() == null || current.getScheme() == null) return false;
        if (!expected.getScheme().equalsIgnoreCase(current.getScheme())) return false;
        String expectedHost = expected.getHost();
        String currentHost = current.getHost();
        if (expectedHost == null || currentHost == null) return false;
        if (!expectedHost.equalsIgnoreCase(currentHost)) return false;
        return normalizedPort(expected) == normalizedPort(current);
    }

    private static int normalizedPort(URI uri) {
        int port = uri.getPort();
        if (port != -1) return port;
        String scheme = uri.getScheme();
        if (scheme == null) return -1;
        if (scheme.equalsIgnoreCase("http")) return 80;
        if (scheme.equalsIgnoreCase("https")) return 443;
        return -1;
    }

    private static URI parse(String raw) {
        if (raw == null) return null;
        String value = raw.trim();
        if (value.isEmpty()) return null;
        try {
            return new URI(value);
        } catch (URISyntaxException error) {
            return null;
        }
    }
}
