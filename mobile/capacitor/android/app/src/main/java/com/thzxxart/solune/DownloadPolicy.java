package com.thzxxart.solune;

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
        if (cleaned.length() > 120) cleaned = cleaned.substring(0, 120);
        return cleaned;
    }

    static boolean isValidSaveRequest(String base64) {
        return base64 != null && !base64.isEmpty() && base64.length() <= MAX_BASE64_CHARS;
    }

    static boolean isValidSaveSize(int byteCount) {
        return byteCount > 0 && byteCount <= MAX_FILE_BYTES;
    }
}
