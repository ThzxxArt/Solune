package com.thzxxart.solune;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class ServerUrlPolicyTest {
    @Test
    public void acceptsHttpHttpsAndSubpathServers() {
        assertTrue(ServerUrlPolicy.isValidServerUrl("http://127.0.0.1:8000"));
        assertTrue(ServerUrlPolicy.isValidServerUrl("https://media.example.com"));
        assertTrue(ServerUrlPolicy.isValidServerUrl("https://example.com/solune"));
        assertTrue(ServerUrlPolicy.isValidServerUrl(" http://192.168.1.20:8000/ "));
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
    }

    @Test
    public void detectsBundledLocalhostPages() {
        assertTrue(ServerUrlPolicy.isLocalPage("http://localhost/"));
        assertTrue(ServerUrlPolicy.isLocalPage("http://localhost/index.html?setup=1"));
        assertTrue(ServerUrlPolicy.isLocalPage("https://LOCALHOST/error.html"));
        assertFalse(ServerUrlPolicy.isLocalPage("http://localhost:8000/"));
        assertFalse(ServerUrlPolicy.isLocalPage("ftp://localhost/"));
        assertFalse(ServerUrlPolicy.isLocalPage("http://127.0.0.1:8000/"));
        assertFalse(ServerUrlPolicy.isLocalPage("http://localhost.evil.example/"));
        assertFalse(ServerUrlPolicy.isLocalPage(""));
        assertFalse(ServerUrlPolicy.isLocalPage(null));
    }

    @Test
    public void comparesConfiguredServerOriginIncludingPorts() {
        String active = "http://192.168.1.20:8000/solune";
        assertTrue(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/"));
        assertTrue(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:8000/item/1?tab=info"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "http://192.168.1.20:9000/"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "https://192.168.1.20:8000/"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, "http://evil.example/"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(null, "http://192.168.1.20:8000/"));
        assertFalse(ServerUrlPolicy.isConfiguredServerPage(active, null));
        // Explicit default ports match omitted ones.
        assertTrue(
            ServerUrlPolicy.isConfiguredServerPage("https://media.example.com", "https://media.example.com:443/x")
        );
    }
}
