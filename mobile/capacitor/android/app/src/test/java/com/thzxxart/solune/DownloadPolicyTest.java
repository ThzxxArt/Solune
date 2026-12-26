package com.thzxxart.solune;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class DownloadPolicyTest {
    @Test
    public void sanitizesFilenamesAndFallsBackWhenEmpty() {
        assertEquals("solune-poster.jpg", DownloadPolicy.sanitizeFilename("solune-poster.jpg"));
        assertEquals("etcpasswd", DownloadPolicy.sanitizeFilename("../etc/passwd"));
        assertEquals("report.json", DownloadPolicy.sanitizeFilename(" report.json...  "));
        assertEquals("ab", DownloadPolicy.sanitizeFilename("a\u0000b"));
        assertEquals("solune-download", DownloadPolicy.sanitizeFilename(""));
        assertEquals("solune-download", DownloadPolicy.sanitizeFilename("..."));
        assertEquals("solune-download", DownloadPolicy.sanitizeFilename(null));
        assertEquals(120, DownloadPolicy.sanitizeFilename("a".repeat(200)).length());
        assertEquals(119, DownloadPolicy.sanitizeFilename("a".repeat(119) + "." + "b".repeat(50)).length());
        assertEquals("a".repeat(118) + "😀", DownloadPolicy.sanitizeFilename("a".repeat(118) + "😀tail"));
    }

    @Test
    public void validatesSaveRequestAndSizeLimits() {
        assertTrue(DownloadPolicy.isValidSaveRequest("YWJj"));
        assertFalse(DownloadPolicy.isValidSaveRequest(null));
        assertFalse(DownloadPolicy.isValidSaveRequest(""));
        assertFalse(DownloadPolicy.isValidSaveRequest("a".repeat(DownloadPolicy.MAX_BASE64_CHARS + 1)));
        assertTrue(DownloadPolicy.isValidSaveSize(1));
        assertTrue(DownloadPolicy.isValidSaveSize(DownloadPolicy.MAX_FILE_BYTES));
        assertFalse(DownloadPolicy.isValidSaveSize(0));
        assertFalse(DownloadPolicy.isValidSaveSize(DownloadPolicy.MAX_FILE_BYTES + 1));
    }

    @Test
    public void sanitizesMimeTypesForDocumentPicker() {
        assertEquals("application/json", DownloadPolicy.sanitizeMimeType(" Application/JSON "));
        assertEquals("image/jpeg", DownloadPolicy.sanitizeMimeType("image/jpeg"));
        assertEquals("application/octet-stream", DownloadPolicy.sanitizeMimeType(null));
        assertEquals("application/octet-stream", DownloadPolicy.sanitizeMimeType(""));
        assertEquals("application/octet-stream", DownloadPolicy.sanitizeMimeType("text/html; charset=utf-8"));
        assertEquals("application/octet-stream", DownloadPolicy.sanitizeMimeType("text/html\r\nX-Evil: 1"));
        assertEquals("application/octet-stream", DownloadPolicy.sanitizeMimeType("no-slash"));
        assertEquals("application/octet-stream", DownloadPolicy.sanitizeMimeType("a".repeat(140) + "/b"));
    }
}
