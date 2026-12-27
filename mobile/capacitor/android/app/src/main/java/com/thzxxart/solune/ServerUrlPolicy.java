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
        if (uri.getUserInfo() != null && !uri.getUserInfo().isEmpty()) return false;
        if (uri.getRawQuery() != null || uri.getRawFragment() != null) return false;
        String rawPath = uri.getRawPath();
        String decodedPath = uri.getPath();
        if (hasDotSegment(rawPath) || hasDotSegment(decodedPath) || hasUnsafePathChars(decodedPath)) {
            return false;
        }
        int port = uri.getPort();
        return port == -1 || (port >= 1 && port <= 65535);
    }

    /** Return a canonical http(s) base URL (lowercase host/protocol, no trailing slash). */
    static String normalizeServerUrl(String raw) {
        if (!isValidServerUrl(raw)) return null;
        URI uri = parse(raw);
        if (uri == null) return null;
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost().toLowerCase(Locale.ROOT);
        int port = uri.getPort();
        boolean defaultPort = (scheme.equals("http") && port == 80) || (scheme.equals("https") && port == 443);
        StringBuilder out = new StringBuilder(scheme).append("://").append(host);
        if (port != -1 && !defaultPort) out.append(':').append(port);
        String path = uri.getRawPath();
        if (path == null) path = "";
        while (path.endsWith("/")) {
            path = path.substring(0, path.length() - 1);
        }
        out.append(path);
        return out.toString();
    }

    /** Whether the current WebView page is one of the bundled localhost setup/error pages. */
    static boolean isLocalPage(String rawUrl) {
        URI uri = parse(rawUrl);
        if (uri == null || uri.getHost() == null || uri.getScheme() == null) return false;
        if (!"localhost".equalsIgnoreCase(uri.getHost())) return false;
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        if (!scheme.equals("http")) return false;
        int port = normalizedPort(uri);
        // The bundled shell is served on the default http://localhost origin; a self-hosted
        // Solune instance (including https://localhost) must never be treated as the trusted shell.
        return port == 80;
    }

    /** Whether the current page is the bundled offline/error recovery screen. */
    static boolean isErrorPage(String rawUrl) {
        if (!isLocalPage(rawUrl)) return false;
        URI uri = parse(rawUrl);
        if (uri == null || uri.getPath() == null) return false;
        String path = uri.getPath();
        return path.equals("/error.html") || path.endsWith("/error.html");
    }

    /** Whether a URL is a safe external target for ACTION_VIEW (web, mail or phone links). */
    static boolean isExternalLink(String rawUrl) {
        if (rawUrl == null) return false;
        String value = rawUrl.trim();
        if (value.isEmpty() || value.length() > 4096) return false;
        URI uri = parse(value);
        if (uri == null || uri.getScheme() == null) return false;
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        if (scheme.equals("mailto") || scheme.equals("tel")) {
            String part = uri.getSchemeSpecificPart();
            return part != null && !part.trim().isEmpty();
        }
        if (!scheme.equals("http") && !scheme.equals("https")) return false;
        String host = uri.getHost();
        if (host == null || host.isEmpty()) return false;
        return uri.getUserInfo() == null || uri.getUserInfo().isEmpty();
    }

    /** Whether the current page belongs to the same origin and sub-path as the configured server. */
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
        if (normalizedPort(expected) != normalizedPort(current)) return false;
        return pathWithinBasePath(expected.getRawPath(), current.getRawPath());
    }

    /** Whether ``currentPath`` stays inside the configured server's sub-path (if any). */
    static boolean pathWithinBasePath(String basePath, String currentPath) {
        String base = trimTrailingSlashes(basePath);
        String current = currentPath == null || currentPath.isEmpty() ? "/" : currentPath;
        if (!current.startsWith("/")) current = "/" + current;
        if (base.isEmpty()) return true;
        return current.equals(base) || current.startsWith(base + "/");
    }

    private static String trimTrailingSlashes(String raw) {
        if (raw == null) return "";
        String value = raw;
        while (value.endsWith("/")) {
            value = value.substring(0, value.length() - 1);
        }
        return value;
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

    private static boolean hasDotSegment(String rawPath) {
        if (rawPath == null || rawPath.isEmpty()) return false;
        String[] parts = rawPath.split("/", -1);
        for (String part : parts) {
            if (part.equals(".") || part.equals("..")) return true;
        }
        return false;
    }

    private static boolean hasUnsafePathChars(String path) {
        if (path == null || path.isEmpty()) return false;
        for (int index = 0; index < path.length(); index++) {
            char ch = path.charAt(index);
            if (
                Character.isWhitespace(ch)
                    || Character.isSpaceChar(ch)
                    || Character.isISOControl(ch)
                    || ch == '\\'
            ) {
                return true;
            }
        }
        return false;
    }

    private static URI parse(String raw) {
        if (raw == null) return null;
        String value = raw.trim();
        if (value.isEmpty()) return null;
        for (int index = 0; index < value.length(); index++) {
            char ch = value.charAt(index);
            if (
                Character.isWhitespace(ch)
                    || Character.isSpaceChar(ch)
                    || Character.isISOControl(ch)
                    || ch == '\\'
            ) {
                return null;
            }
        }
        try {
            return new URI(value);
        } catch (URISyntaxException error) {
            return null;
        }
    }
}
