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
}
