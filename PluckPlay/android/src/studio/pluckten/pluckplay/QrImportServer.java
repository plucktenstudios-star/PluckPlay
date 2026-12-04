package studio.pluckten.pluckplay;

import android.content.Context;
import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Collections;
import java.util.Locale;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Servidor HTTP local temporário para enviar playlists pelo celular via QR Code (Wi-Fi). */
final class QrImportServer {
    interface Listener {
        void onImported(String message);
    }

    private final Context context;
    private final Listener listener;
    private final ExecutorService importExecutor;
    private ServerSocket server;
    private ExecutorService clientPool;
    private volatile String token = "";
    private volatile boolean running;

    QrImportServer(Context context, ExecutorService importExecutor, Listener listener) {
        this.context = context.getApplicationContext();
        this.importExecutor = importExecutor;
        this.listener = listener;
    }

    synchronized String start() throws IOException {
        stop();
        String ip = localIp();
        if (ip == null) throw new IOException("Conecte o aparelho a uma rede Wi-Fi.");
        byte[] raw = new byte[12];
        new SecureRandom().nextBytes(raw);
        StringBuilder hex = new StringBuilder(24);
        for (byte b : raw) hex.append(String.format(Locale.US, "%02x", b & 0xff));
        token = hex.toString();
        server = new ServerSocket(0);
        clientPool = Executors.newFixedThreadPool(4);
        running = true;
        int port = server.getLocalPort();
        Thread accept = new Thread(() -> {
            while (running) {
                try {
                    Socket client = server.accept();
                    ExecutorService pool = clientPool;
                    if (pool != null && !pool.isShutdown()) pool.execute(() -> handle(client));
                    else client.close();
                } catch (IOException ignored) {
                    if (!running) break;
                }
            }
        }, "PluckPlay QR server");
        accept.setDaemon(true);
        accept.start();
        return "http://" + ip + ":" + port + "/?t=" + token;
    }

    synchronized void stop() {
        running = false;
        if (server != null) {
            try { server.close(); } catch (IOException ignored) {}
            server = null;
        }
        if (clientPool != null) {
            clientPool.shutdownNow();
            clientPool = null;
        }
    }

    private void handle(Socket socket) {
        try (Socket client = socket) {
            client.setSoTimeout(30_000);
            BufferedInputStream in = new BufferedInputStream(client.getInputStream());
            OutputStream out = client.getOutputStream();
            String requestLine = readLine(in);
            if (requestLine == null || requestLine.isEmpty()) return;
            String[] parts = requestLine.split(" ");
            if (parts.length < 2) return;
            String method = parts[0].toUpperCase(Locale.ROOT);
            String target = parts[1];
            int contentLength = 0;
            int headerCount = 0;
            for (String header; (header = readLine(in)) != null && !header.isEmpty();) {
                if (++headerCount > 64) {
                    respond(out, 431, "text/plain; charset=utf-8", "Cabeçalhos demais.".getBytes(StandardCharsets.UTF_8));
                    return;
                }
                int colon = header.indexOf(':');
                if (colon > 0 && header.substring(0, colon).trim().equalsIgnoreCase("Content-Length")) {
                    try { contentLength = Integer.parseInt(header.substring(colon + 1).trim()); } catch (NumberFormatException ignored) {}
                }
            }
            int qIndex = target.indexOf('?');
            String path = qIndex >= 0 ? target.substring(0, qIndex) : target;
            String query = qIndex >= 0 ? target.substring(qIndex + 1) : "";
            String reqToken = queryParam(query, "t");
            if (!token.equals(reqToken)) {
                respond(out, 403, "text/plain; charset=utf-8", "Sessão QR inválida. Escaneie o QR Code novamente.".getBytes(StandardCharsets.UTF_8));
                return;
            }
            if (method.equals("GET") && path.equals("/")) {
                respond(out, 200, "text/html; charset=utf-8", PAGE.getBytes(StandardCharsets.UTF_8));
                return;
            }
            if (method.equals("POST") && path.equals("/url")) {
                if (contentLength <= 0 || contentLength > 16 * 1024) {
                    respond(out, 400, "text/plain; charset=utf-8", "Endereço inválido.".getBytes(StandardCharsets.UTF_8));
                    return;
                }
                String body = new String(readExact(in, contentLength), StandardCharsets.UTF_8);
                String address = queryParam(body, "url");
                try {
                    String msg = runSerialized(() -> LocalLibrary.get(context).importUrl(address, null).message());
                    respond(out, 200, "text/plain; charset=utf-8", msg.getBytes(StandardCharsets.UTF_8));
                    listener.onImported(msg);
                } catch (IOException | RuntimeException failure) {
                    String err = failure.getMessage() == null ? "Falha ao baixar a playlist." : failure.getMessage();
                    respond(out, 400, "text/plain; charset=utf-8", err.getBytes(StandardCharsets.UTF_8));
                }
                return;
            }
            if (method.equals("POST") && path.equals("/file")) {
                if (contentLength <= 0 || contentLength > 64 * 1024 * 1024) {
                    respond(out, 400, "text/plain; charset=utf-8", "Arquivo muito grande ou vazio.".getBytes(StandardCharsets.UTF_8));
                    return;
                }
                String name = "Playlist.m3u";
                String rawName = queryParam(query, "name");
                if (!rawName.isEmpty() && rawName.length() < 80) name = rawName;
                File temp = File.createTempFile("qr-upload-", ".m3u", context.getCacheDir());
                try {
                    copyExactToFile(in, contentLength, temp);
                    final String finalName = name;
                    String msg = runSerialized(() -> {
                        try (InputStream stream = new FileInputStream(temp)) {
                            return LocalLibrary.get(context).importStream(stream, "qr://" + finalName, false, finalName, null).message();
                        }
                    });
                    respond(out, 200, "text/plain; charset=utf-8", msg.getBytes(StandardCharsets.UTF_8));
                    listener.onImported(msg);
                } catch (IOException | RuntimeException failure) {
                    String err = failure.getMessage() == null ? "Não foi possível ler o arquivo." : failure.getMessage();
                    respond(out, 400, "text/plain; charset=utf-8", err.getBytes(StandardCharsets.UTF_8));
                } finally {
                    temp.delete();
                }
                return;
            }
            respond(out, 404, "text/plain; charset=utf-8", "Não encontrado".getBytes(StandardCharsets.UTF_8));
        } catch (IOException ignored) {}
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        int b;
        while ((b = in.read()) != -1) {
            if (b == '\n') break;
            if (b != '\r') buf.write(b);
            if (buf.size() > 8192) throw new IOException("Linha muito longa");
        }
        if (b == -1 && buf.size() == 0) return null;
        return new String(buf.toByteArray(), StandardCharsets.UTF_8);
    }

    private interface ImportTask {
        String run() throws IOException;
    }

    private String runSerialized(ImportTask task) throws IOException {
        if (importExecutor == null || importExecutor.isShutdown()) return task.run();
        try {
            return importExecutor.submit(task::run).get();
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IOException("Importação interrompida.");
        } catch (ExecutionException failed) {
            Throwable cause = failed.getCause();
            if (cause instanceof IOException) throw (IOException) cause;
            if (cause instanceof RuntimeException) throw (RuntimeException) cause;
            throw new IOException(cause == null ? "Erro ao importar." : cause.getMessage());
        }
    }

    private static String queryParam(String query, String key) {
        if (query == null || query.isEmpty()) return "";
        for (String pair : query.split("&")) {
            int eq = pair.indexOf('=');
            if (eq > 0 && pair.substring(0, eq).equals(key)) {
                try { return URLDecoder.decode(pair.substring(eq + 1), "UTF-8").trim(); }
                catch (IOException | RuntimeException ignored) { return ""; }
            }
        }
        return "";
    }

    private static void copyExactToFile(InputStream in, int length, File target) throws IOException {
        byte[] buf = new byte[32 * 1024];
        int remaining = length;
        try (OutputStream out = new FileOutputStream(target)) {
            while (remaining > 0) {
                int count = in.read(buf, 0, Math.min(buf.length, remaining));
                if (count < 0) throw new IOException("Conexão encerrada");
                out.write(buf, 0, count);
                remaining -= count;
            }
        }
    }

    private static byte[] readExact(InputStream in, int length) throws IOException {
        byte[] data = new byte[length];
        int offset = 0;
        while (offset < length) {
            int count = in.read(data, offset, length - offset);
            if (count < 0) throw new IOException("Conexão encerrada");
            offset += count;
        }
        return data;
    }

    private static void respond(OutputStream out, int code, String type, byte[] body) throws IOException {
        String head = "HTTP/1.1 " + code + (code == 200 ? " OK" : " Error") + "\r\nContent-Type: " + type
            + "\r\nContent-Length: " + body.length + "\r\nConnection: close\r\n\r\n";
        out.write(head.getBytes(StandardCharsets.US_ASCII));
        out.write(body);
        out.flush();
    }

    private static String localIp() {
        String fallback = null;
        try {
            for (NetworkInterface iface : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!iface.isUp() || iface.isLoopback()) continue;
                for (InetAddress addr : Collections.list(iface.getInetAddresses())) {
                    if (!(addr instanceof Inet4Address) || addr.isLoopbackAddress()) continue;
                    String ip = addr.getHostAddress();
                    if (ip != null && ip.startsWith("192.168.")) return ip;
                    if (ip != null && addr.isSiteLocalAddress() && fallback == null) fallback = ip;
                }
            }
        } catch (IOException ignored) {}
        return fallback;
    }

    private static final String PAGE = "<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>"
        + "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        + "<title>Enviar para o PluckPlay</title>"
        + "<style>body{margin:0;padding:24px;font-family:system-ui,sans-serif;background:#09090b;color:#f5f2fa;display:grid;place-items:center;min-height:100dvh}"
        + ".box{width:min(420px,100%);background:#13111c;border:1px solid #ffffff1a;border-radius:18px;padding:24px;display:flex;flex-direction:column;gap:16px}"
        + "h1{font-size:20px;margin:0}p{font-size:14px;color:#a69fb5;margin:0}"
        + "input[type=url],input[type=file]{width:100%;box-sizing:border-box;padding:12px;border-radius:10px;border:1px solid #ffffff22;background:#09090b;color:#fff;font-size:15px}"
        + "button{height:44px;border:0;border-radius:99px;background:linear-gradient(135deg,#9868ff,#6e43df);color:#fff;font-weight:700;font-size:15px;cursor:pointer}"
        + ".sec{background:#ffffff14}.msg{font-size:14px;padding:10px 12px;border-radius:10px;background:#ffffff0d;display:none}</style></head>"
        + "<body><div class='box'><h1>Enviar playlist para a TV</h1><p>Cole o link da sua lista M3U/M3U8 ou envie um arquivo do celular.</p>"
        + "<input id='u' type='url' placeholder='https://...'>"
        + "<button onclick='sendUrl()'>Enviar link</button>"
        + "<input id='f' type='file' accept='.m3u,.m3u8,*/*'>"
        + "<button class='sec' onclick='sendFile()'>Enviar arquivo M3U</button>"
        + "<div id='m' class='msg'></div></div><script>"
        + "const tok=new URLSearchParams(location.search).get('t')||'';"
        + "const msg=(t)=>{const e=document.getElementById('m');e.textContent=t;e.style.display='block';};"
        + "async function sendUrl(){const u=document.getElementById('u').value.trim();if(!u)return;msg('Importando…');"
        + "const r=await fetch('/url?t='+encodeURIComponent(tok),{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'url='+encodeURIComponent(u)});"
        + "msg(await r.text());}"
        + "async function sendFile(){const f=document.getElementById('f').files[0];if(!f)return;msg('Enviando arquivo…');"
        + "const r=await fetch('/file?t='+encodeURIComponent(tok)+'&name='+encodeURIComponent(f.name),{method:'POST',body:f});msg(await r.text());}"
        + "</script></body></html>";
}
