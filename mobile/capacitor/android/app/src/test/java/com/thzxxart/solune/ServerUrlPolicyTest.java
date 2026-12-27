package com.thzxxart.solune;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class ServerUrlPolicyTest {
    @Test
    public void acceptsHttpHttpsAndSubpathServers() {
        assertTrue(ServerUrlPolicy.isValidServerUrl("http://127.0.0.1:8000"));
        assertTrue(ServerUrlPolicy.isValidServerUrl("https://media.example.com"));
        assertTrue(ServerUrlPolicy.isValidServerUrl("https://example.com/solune"));
        assertTrue(ServerUrlPolicy.isValidServerUrl(" http://192.168.1.20:8000/ "));
        assertTrue(ServerUrlPolicy.isValidServerUrl("http://[::1]:8000/solune"));
    }

    @Test
    public void rejectsUnsupportedSchemesCredentialsAndMalformedUrls() {
        assertFalse(ServerUrlPolicy.isValidServerUrl(null));
        assertFalse(ServerUrlPolicy.isValidServerUrl(""));
        assertFalse(ServerUrlPolicy.isValidServerUrl("   "));
        assertFalse(ServerUrlPolicy.isValidServerUrl("ftp://example.com"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("javascript:alert(1)"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("file:///etc/passwd"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("http://user:pass@example.com"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("http:///no-host"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("not a url"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/solune?x=1"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/solune#frag"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com:70000/"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com:0/"));
    }

    @Test
    public void rejectsWhitespaceControlBackslashAndDotSegments() {
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/sol une"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/sol\nune"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/sol\u0000une"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com\\evil"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/a/../b"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/./solune"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/solune?"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/solune#"));
        // Percent-encoded traversal / backslash / whitespace must be rejected like raw forms.
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/%2e%2e/admin"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/solune/%2E%2E/admin"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/%2e/solune"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/solune%2f..%2fadmin"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/solune%5cevil"));
        assertFalse(ServerUrlPolicy.isValidServerUrl("https://example.com/sol%20une"));
        assertNull(ServerUrlPolicy.normalizeServerUrl("https://example.com/a/../b"));
        assertNull(ServerUrlPolicy.normalizeServerUrl("https://example.com/%2e%2e/admin"));
        assertNull(ServerUrlPolicy.normalizeServerUrl("https://example.com/sol une"));
    }

    @Test
    public void normalizesProtocolHostDefaultPortsAndTrailingSlashes() {
        assertEquals("http://example.com:8000", ServerUrlPolicy.normalizeServerUrl("HTTP://Example.COM:8000/"));
        assertEquals("http://example.com", ServerUrlPolicy.normalizeServerUrl("http://example.com:80/"));
        assertEquals("https://example.com", ServerUrlPolicy.normalizeServerUrl("https://example.com:443///"));
        assertEquals("https://example.com/solune", ServerUrlPolicy.normalizeServerUrl("https://example.com/solune/"));
        assertNull(ServerUrlPolicy.normalizeServerUrl("ftp://example.com"));
        assertNull(ServerUrlPolicy.normalizeServerUrl("https://example.com/?x=1"));
    }

    @Test
    public void detectsBundledLocalhostPages() {
        assertTrue(ServerUrlPolicy.isLocalPage("http://localhost/"));
        assertTrue(ServerUrlPolicy.isLocalPage("http://localhost/index.html?setup=1"));
        assertFalse(ServerUrlPolicy.isLocalPage("https://LOCALHOST/error.html"));
        assertFalse(ServerUrlPolicy.isLocalPage("http://localhost:8000/"));
        assertFalse(ServerUrlPolicy.isLocalPage("ftp://localhost/"));
        assertFalse(ServerUrlPolicy.isLocalPage("http://127.0.0.1:8000/"));
        assertFalse(ServerUrlPolicy.isLocalPage("http://localhost.evil.example/"));
        assertFalse(ServerUrlPolicy.isLocalPage(""));
        assertFalse(ServerUrlPolicy.isLocalPage(null));
        assertTrue(ServerUrlPolicy.isErrorPage("http://localhost/error.html"));
        assertFalse(ServerUrlPolicy.isErrorPage("https://localhost/error.html?x=1"));
        assertFalse(ServerUrlPolicy.isErrorPage("http://localhost/index.html?setup=1"));
        assertFalse(ServerUrlPolicy.isErrorPage("http://localhost:8000/error.html"));
    }

    @Test
    public void acceptsSafeExternalLinksOnly() {
        assertTrue(ServerUrlPolicy.isExternalLink("https://example.com/docs?x=1&y=2"));
        assertTrue(ServerUrlPolicy.isExternalLink("http://example.com"));
        assertTrue(ServerUrlPolicy.isExternalLink("mailto:admin@example.com"));
        assertTrue(ServerUrlPolicy.isExternalLink("tel:+8613800138000"));
        assertFalse(ServerUrlPolicy.isExternalLink(null));
        assertFalse(ServerUrlPolicy.isExternalLink(""));
        assertFalse(ServerUrlPolicy.isExternalLink("javascript:alert(1)"));
        assertFalse(ServerUrlPolicy.isExternalLink("file:///etc/passwd"));
        assertFalse(ServerUrlPolicy.isExternalLink("http://user:pass@example.com"));
        assertFalse(ServerUrlPolicy.isExternalLink("mailto:"));
        assertFalse(ServerUrlPolicy.isExternalLink("not a url"));
    }

    @Test
    public void comparesConfiguredServerOriginIncludingPorts() {
        String active = "http://192.168.1.20:8000/solune";
        assertTrue(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/solune"));
        assertTrue(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/solune/"));
        assertTrue(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/solune/item/1?tab=info"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/other"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/soluneer"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:9000/solune"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "https://192.168.1.20:8000/solune"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "http://evil.example/solune"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(null, "http://192.168.1.20:8000/solune"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, null));
        // Explicit default ports match omitted ones and root deployments accept every path.
        assertTrue(
            ServerUrlPolicy.isConfiguredServerPage("https://media.example.com", "https://media.example.com:443/x")
        );
        assertTrue(
            ServerUrlPolicy.isConfiguredServerPage("https://media.example.com/", "https://media.example.com/anything")
        );
        assertTrue(ServerUrlPolicy.pathWithinBasePath("/solune/", "/solune/settings"));
        assertFalse(ServerUrlPolicy.pathWithinBasePath("/solune", "/"));
    }
}
