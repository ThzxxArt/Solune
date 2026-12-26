package com.thzxxart.solune;

import java.util.Locale;

/** Pure-Java validation helpers for native file downloads. */
final class DownloadPolicy {
    static final int MAX_BASE64_CHARS = 48 * 1024 * 1024;
    static final int MAX_FILE_BYTES = 32 * 1024 * 1024;

    private DownloadPolicy() {}

    static String sanitizeFilename(String raw) {
        if (raw == null) return "solune-download";
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < raw.length(); i++) {
            char ch = raw.charAt(i);
            if (ch < 32 || ch == 127) continue;
            if ("/\\:*?\"<>|".indexOf(ch) >= 0) continue;
            out.append(ch);
        }
        String cleaned = out.toString().trim();
        int start = 0;
        while (start < cleaned.length() && (cleaned.charAt(start) == '.' || cleaned.charAt(start) == ' ')) {
            start++;
        }
        int end = cleaned.length();
        while (end > start && (cleaned.charAt(end - 1) == '.' || cleaned.charAt(end - 1) == ' ')) {
            end--;
        }
        cleaned = cleaned.substring(start, end);
        if (cleaned.isEmpty()) return "solune-download";
        if (cleaned.length() > 120) {
            int limit = 120;
            // Never split a UTF-16 surrogate pair when truncating a long title.
            if (Character.isHighSurrogate(cleaned.charAt(limit - 1))) limit--;
            cleaned = cleaned.substring(0, limit);
        }
        // Truncation can expose trailing dots/spaces again; strip them just like the untruncated path.
        while (!cleaned.isEmpty()
                && (cleaned.charAt(cleaned.length() - 1) == '.' || cleaned.charAt(cleaned.length() - 1) == ' ')) {
            cleaned = cleaned.substring(0, cleaned.length() - 1);
        }
        return cleaned.isEmpty() ? "solune-download" : cleaned;
    }

    static boolean isValidSaveRequest(String base64) {
        return base64 != null && !base64.isEmpty() && base64.length() <= MAX_BASE64_CHARS;
    }

    static boolean isValidSaveSize(int byteCount) {
        return byteCount > 0 && byteCount <= MAX_FILE_BYTES;
    }

    /** Keep a well-formed MIME type for ACTION_CREATE_DOCUMENT; fall back to generic binary. */
    static String sanitizeMimeType(String raw) {
        if (raw == null) return "application/octet-stream";
        String value = raw.trim();
        if (value.isEmpty() || value.length() > 128) return "application/octet-stream";
        if (!value.matches("^[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+$")) {
            return "application/octet-stream";
        }
        return value.toLowerCase(Locale.ROOT);
    }
}
