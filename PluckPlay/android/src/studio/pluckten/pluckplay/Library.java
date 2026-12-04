package studio.pluckten.pluckplay;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.UiModeManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Collections;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class Library extends Activity {
    private static final String HOST = "appassets.androidplatform.net";
    private static final int PICK_PLAYLIST = 41;
    private static final long UPDATE_INTERVAL = 3L * 60 * 60 * 1000;
    private WebView web;
    private boolean checkingUpdates;
    private Updater updater;
    private final Object qrLock = new Object();
    private volatile QrImportServer qrServer;
    private int pickRequest;
    private final ExecutorService catalogWorker = Executors.newFixedThreadPool(4);
    private final ExecutorService importWorker = Executors.newSingleThreadExecutor();

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        updater = new Updater(this);
        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(9, 9, 11));
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.addJavascriptInterface(new PreviewBridge(), "PluckPlayAndroid");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return true;
            }

            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String path = uri.getPath();
                if (!"https".equals(uri.getScheme())) return missing();
                if (!HOST.equals(uri.getHost())) return null;
                if (path == null) return missing();
                if (path.equals("/logo")) return logo(uri.getQueryParameter("u"));
                if (!path.matches("/site/[A-Za-z0-9_./-]+") || path.contains("..")) return missing();
                try {
                    InputStream body = getAssets().open(path.substring(1));
                    String mime = typeOf(path);
                    return new WebResourceResponse(mime, mime.startsWith("text/") ? "UTF-8" : null, body);
                } catch (IOException unavailable) {
                    return missing();
                }
            }
        });
        setContentView(web);
        web.loadUrl("https://" + HOST + "/site/index.html");
        web.requestFocus();
        updater.handle(getIntent());
        checkUpdates(false);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        updater.handle(intent);
    }

    @Override protected void onResume() {
        super.onResume();
        updater.resume();
        if (web != null) web.evaluateJavascript("window.dispatchEvent(new Event('pluckplay:resume'))", null);
    }

    @Override public void onBackPressed() {
        if (web == null) { super.onBackPressed(); return; }
        web.evaluateJavascript("window.__pluckBack ? window.__pluckBack() : false", handled -> {
            if (!"true".equals(handled) && !isFinishing()) Library.super.onBackPressed();
        });
    }

    private static String typeOf(String path) {
        if (path.endsWith(".html")) return "text/html";
        if (path.endsWith(".css")) return "text/css";
        if (path.endsWith(".js")) return "text/javascript";
        if (path.endsWith(".webp")) return "image/webp";
        if (path.endsWith(".png")) return "image/png";
        if (path.endsWith(".woff2")) return "font/woff2";
        if (path.endsWith(".ttf")) return "font/ttf";
        return "application/octet-stream";
    }

    private static WebResourceResponse missing() {
        return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", Collections.emptyMap(),
                new ByteArrayInputStream(new byte[0]));
    }

    /** Busca capas http:// da playlist, que a página https não pode carregar diretamente. */
    private static WebResourceResponse logo(String address) {
        if (address == null || !address.startsWith("http://") || address.length() > 4096) return missing();
        HttpURLConnection connection = null;
        try {
            URL current = new URL(address);
            for (int hops = 0; hops < 5; hops++) {
                String protocol = current.getProtocol();
                if (!"http".equalsIgnoreCase(protocol) && !"https".equalsIgnoreCase(protocol)) return missing();
                connection = (HttpURLConnection) current.openConnection();
                connection.setInstanceFollowRedirects(false);
                connection.setConnectTimeout(8000);
                connection.setReadTimeout(8000);
                connection.setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android) PluckPlay");
                int code = connection.getResponseCode();
                if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                    String location = connection.getHeaderField("Location");
                    connection.disconnect();
                    connection = null;
                    if (location == null || location.isEmpty()) return missing();
                    current = new URL(current, location);
                    continue;
                }
                if (code != 200) return missing();
                String type = connection.getContentType();
                if (type == null || !type.toLowerCase(Locale.ROOT).startsWith("image/")) return missing();
                try (InputStream input = connection.getInputStream(); ByteArrayOutputStream memory = new ByteArrayOutputStream()) {
                    byte[] buffer = new byte[16 * 1024];
                    for (int count; (count = input.read(buffer)) != -1;) {
                        if (memory.size() + count > 5 * 1024 * 1024) return missing();
                        memory.write(buffer, 0, count);
                    }
                    int semicolon = type.indexOf(';');
                    return new WebResourceResponse(semicolon > 0 ? type.substring(0, semicolon).trim() : type, null,
                        new ByteArrayInputStream(memory.toByteArray()));
                }
            }
            return missing();
        } catch (IOException | RuntimeException unavailable) {
            return missing();
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    /** Responde a uma chamada da interface com o evento pluckplay:local. */
    private void reply(int id, String body, String error) {
        String script = "window.dispatchEvent(new CustomEvent('pluckplay:local',{detail:{id:" + id +
            ",body:" + (body == null ? "null" : JSONObject.quote(body)) + ",error:" + (error == null ? "null" : JSONObject.quote(error)) + "}}))";
        runOnUiThread(() -> {
            if (!isDestroyed() && web != null) web.evaluateJavascript(script, null);
        });
    }

    private static String message(Exception failure, String fallback) {
        String text = failure.getMessage();
        return text == null || text.isEmpty() || text.length() > 200 ? fallback : text;
    }

    private LocalLibrary.Progress importProgress() {
        return count -> {
            if (count % 20000 == 0) runOnUiThread(() -> toast(String.format(new Locale("pt", "BR"), "Importando… %,d itens", count)));
        };
    }

    public final class PreviewBridge {
        @JavascriptInterface public boolean hasCatalog() {
            return !getString(R.string.pluckplay_catalog_key).isEmpty();
        }

        @JavascriptInterface public boolean hasLocalLibrary() {
            return true;
        }

        @JavascriptInterface public String supabaseKey() {
            return getString(R.string.pluckplay_tmdb_proxy_key);
        }

        @JavascriptInterface public String version() {
            try { return getPackageManager().getPackageInfo(getPackageName(), 0).versionName; }
            catch (PackageManager.NameNotFoundException impossible) { return ""; }
        }

        @JavascriptInterface public boolean isLiteMode() {
            ActivityManager am = (ActivityManager) getSystemService(ACTIVITY_SERVICE);
            boolean lowRam = am != null && am.isLowRamDevice();
            if (am != null) {
                ActivityManager.MemoryInfo mem = new ActivityManager.MemoryInfo();
                am.getMemoryInfo(mem);
                if (mem.totalMem > 0 && mem.totalMem <= 1_600_000_000L) lowRam = true;
            }
            String info = (Build.MANUFACTURER + " " + Build.BRAND + " " + Build.MODEL).toLowerCase(Locale.ROOT);
            if (lowRam || info.contains("hy300")) return true;
            UiModeManager ui = (UiModeManager) getSystemService(UI_MODE_SERVICE);
            boolean isTv = (ui != null && ui.getCurrentModeType() == Configuration.UI_MODE_TYPE_TELEVISION)
                || getPackageManager().hasSystemFeature(PackageManager.FEATURE_LEANBACK);
            if (!isTv) return false;
            boolean tclOrStick = info.contains("tcl") || info.contains("beyondtv") || info.contains("amazon") || info.contains("aft");
            return tclOrStick || Build.VERSION.SDK_INT < 31;
        }

        @JavascriptInterface public void catalogRequest(int id, String path) {
            if (!hasCatalog() || catalogWorker.isShutdown()) return;
            catalogWorker.execute(() -> {
                String body = null;
                try { body = CatalogRemote.fetch(path, getString(R.string.pluckplay_catalog_key)); }
                catch (IOException | IllegalArgumentException unavailable) { /* The React library handles cached results and failure. */ }
                String payload = body == null ? "null" : JSONObject.quote(body);
                runOnUiThread(() -> {
                    if (!isDestroyed() && web != null) web.evaluateJavascript("window.dispatchEvent(new CustomEvent('pluckplay:catalog'," +
                        "{detail:{id:" + id + ",body:" + payload + "}}))", null);
                });
            });
        }

        @JavascriptInterface public void call(int id, String operation, String args) {
            if (catalogWorker.isShutdown()) return;
            catalogWorker.execute(() -> {
                try { reply(id, LocalLibrary.get(Library.this).call(operation, new JSONArray(args)), null); }
                catch (JSONException | IOException | RuntimeException failure) { reply(id, null, message(failure, "Não foi possível concluir a operação.")); }
            });
        }

        @JavascriptInterface public void importUrl(int id, String address) {
            if (importWorker.isShutdown()) return;
            importWorker.execute(() -> {
                try { reply(id, JSONObject.quote(LocalLibrary.get(Library.this).importUrl(address, importProgress()).message()), null); }
                catch (IOException | RuntimeException failure) { reply(id, null, message(failure, "Não foi possível baixar a playlist.")); }
            });
        }

        @JavascriptInterface public void pickPlaylist(int id) {
            runOnUiThread(() -> {
                if (pickRequest != 0) reply(pickRequest, "null", null);
                pickRequest = id;
                Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
                try { startActivityForResult(picker, PICK_PLAYLIST); }
                catch (RuntimeException unavailable) { pickRequest = 0; reply(id, null, "Nenhum gerenciador de arquivos disponível."); }
            });
        }

        @JavascriptInterface public void sync(int id) {
            if (importWorker.isShutdown()) return;
            importWorker.execute(() -> {
                LocalLibrary library = LocalLibrary.get(Library.this);
                int done = 0, failed = 0;
                for (String source : library.remoteSources()) {
                    try { library.importUrl(source, importProgress()); done++; }
                    catch (IOException | RuntimeException failure) { failed++; }
                }
                String text = done + failed == 0 ? "Nenhuma playlist por link para atualizar."
                    : failed == 0 ? (done == 1 ? "Playlist atualizada." : done + " playlists atualizadas.")
                    : done + " atualizada(s), " + failed + " com falha. Confira a conexão e os links.";
                reply(id, JSONObject.quote(text), null);
            });
        }

        @JavascriptInterface public void play(int id, String reference) {
            if (catalogWorker.isShutdown()) return;
            catalogWorker.execute(() -> {
                try {
                    LocalLibrary.Playable media = LocalLibrary.get(Library.this).playable(reference);
                    runOnUiThread(() -> {
                        if (isFinishing()) return;
                        startActivity(new Intent(Library.this, Player.class)
                            .putExtra(Player.EXTRA_MEDIA, media.id).putExtra(Player.EXTRA_TITLE, media.title)
                            .putExtra(Player.EXTRA_URL, media.url).putExtra(Player.EXTRA_AGENT, media.agent)
                            .putExtra(Player.EXTRA_REFERRER, media.referrer).putExtra(Player.EXTRA_LIVE, media.live)
                            .putExtra(Player.EXTRA_POSITION, media.position));
                    });
                    reply(id, "null", null);
                } catch (IOException | RuntimeException failure) { reply(id, null, message(failure, "Não foi possível abrir o vídeo.")); }
            });
        }

        @JavascriptInterface public void playDemo() {
            runOnUiThread(() -> {
                if (!isFinishing()) startActivity(new Intent(Library.this, Player.class));
            });
        }

        @JavascriptInterface public void checkUpdates() {
            runOnUiThread(() -> Library.this.checkUpdates(true));
        }

        @JavascriptInterface public String startQrImport() {
            try {
                synchronized (qrLock) {
                    if (isDestroyed() || isFinishing()) return "";
                    if (qrServer == null) {
                        qrServer = new QrImportServer(Library.this, importWorker, msg -> runOnUiThread(() -> {
                            if (!isDestroyed() && web != null) {
                                web.evaluateJavascript("window.dispatchEvent(new CustomEvent('pluckplay:qr-imported',{detail:"
                                    + JSONObject.quote(msg) + "}))", null);
                            }
                        }));
                    }
                    return qrServer.start();
                }
            } catch (IOException | RuntimeException failure) {
                runOnUiThread(() -> toast(message(failure, "Conecte o aparelho ao Wi-Fi.")));
                return "";
            }
        }

        @JavascriptInterface public void stopQrImport() {
            synchronized (qrLock) {
                if (qrServer != null) qrServer.stop();
            }
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_PLAYLIST || pickRequest == 0) return;
        int id = pickRequest;
        pickRequest = 0;
        Uri uri = data == null ? null : data.getData();
        if (result != RESULT_OK || uri == null) { reply(id, "null", null); return; }
        if (importWorker.isShutdown()) { reply(id, null, "Importação indisponível."); return; }
        importWorker.execute(() -> {
            String name = "Playlist";
            try (Cursor cursor = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
                if (cursor != null && cursor.moveToFirst() && !cursor.isNull(0)) name = cursor.getString(0);
            } catch (RuntimeException ignored) { /* O nome é só informativo. */ }
            try (InputStream input = getContentResolver().openInputStream(uri)) {
                if (input == null) throw new IOException("Arquivo indisponível.");
                LocalLibrary.Imported imported = LocalLibrary.get(this).importStream(input, uri.toString(), false, name, importProgress());
                reply(id, JSONObject.quote(imported.message()), null);
            } catch (IOException | RuntimeException failure) {
                reply(id, null, message(failure, "Não foi possível ler a playlist."));
            }
        });
    }

    private void checkUpdates(boolean manual) {
        if (checkingUpdates || updater.busy() || isFinishing()) return;
        SharedPreferences settings = getSharedPreferences("updates", MODE_PRIVATE);
        long lastChecked = settings.getLong("checked", 0);
        long elapsed = System.currentTimeMillis() - lastChecked;
        if (!manual && elapsed >= 0 && elapsed < UPDATE_INTERVAL) return;
        checkingUpdates = true;
        if (manual) toast("Buscando atualizações…");
        new Thread(() -> {
            try {
                android.content.pm.PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
                @SuppressWarnings("deprecation")
                long version = Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
                PreviewUpdates.Release update = PreviewUpdates.latest(version);
                runOnUiThread(() -> {
                    checkingUpdates = false;
                    settings.edit().putLong("checked", System.currentTimeMillis()).apply();
                    if (isFinishing() || isDestroyed()) return;
                    if (update == null) {
                        if (manual) toast("Você já tem a versão mais recente.");
                        return;
                    }
                    updater.offer(update);
                });
            } catch (IOException | PackageManager.NameNotFoundException | JSONException unavailable) {
                runOnUiThread(() -> {
                    checkingUpdates = false;
                    if (manual && !isFinishing() && !isDestroyed()) toast("Não foi possível consultar as versões agora.");
                });
            }
        }, "PluckPlay updates").start();
    }

    private void toast(String text) {
        Toast.makeText(this, text, Toast.LENGTH_SHORT).show();
    }

    @Override protected void onDestroy() {
        synchronized (qrLock) {
            if (qrServer != null) { qrServer.stop(); qrServer = null; }
        }
        catalogWorker.shutdownNow();
        importWorker.shutdownNow();
        if (web != null) {
            web.removeJavascriptInterface("PluckPlayAndroid");
            web.destroy();
        }
        super.onDestroy();
    }
}
