package studio.pluckten.pluckplay;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;

final class CatalogRemote {
    private static final String ORIGIN = "https://owslvysogpudchvhrafh.supabase.co";

    static String fetch(String path, String publicKey) throws IOException {
        if (path == null || path.length() > 1800 || !path.startsWith("/") || path.indexOf('#') >= 0)
            throw new IOException("Consulta inválida");
        URI target = URI.create(ORIGIN + path);
        String route = target.getPath();
        if (!route.matches("/rest/v1/pluckplay_(titles|episodes|categories)|/functions/v1/pluckplay-catalog/(status|metadata/[a-f0-9]{40})"))
            throw new IOException("Consulta inválida");
        HttpURLConnection response = (HttpURLConnection) target.toURL().openConnection();
        response.setInstanceFollowRedirects(false);
        response.setConnectTimeout(8000);
        response.setReadTimeout(8000);
        response.setRequestProperty("apikey", publicKey);
        response.setRequestProperty("Accept", "application/json");
        try {
            if (response.getResponseCode() != 200) throw new IOException("Catálogo temporariamente indisponível");
            try (InputStream content = response.getInputStream(); ByteArrayOutputStream memory = new ByteArrayOutputStream()) {
                byte[] bytes = new byte[4096];
                for (int count; (count = content.read(bytes)) != -1;) {
                    if (memory.size() + count > 512 * 1024) throw new IOException("Página muito grande");
                    memory.write(bytes, 0, count);
                }
                return new String(memory.toByteArray(), StandardCharsets.UTF_8);
            }
        } finally {
            response.disconnect();
        }
    }
}
