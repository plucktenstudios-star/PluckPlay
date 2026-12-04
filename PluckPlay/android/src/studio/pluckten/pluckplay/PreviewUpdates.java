package studio.pluckten.pluckplay;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class PreviewUpdates {
    private static final String REPOSITORY = "plucktenstudios-star/PluckPlay-Releases";
    private static final String API = "https://api.github.com/repos/" + REPOSITORY + "/releases?per_page=15";
    private static final String DOWNLOAD = "https://github.com/" + REPOSITORY + "/releases/download/";
    private static final Pattern APK = Pattern.compile("PluckPlay-Android-(?:Preview-([1-9][0-9]{0,7})|([0-9]{1,3})\\.([0-9]{1,2})\\.([0-9]{1,2}))\\.apk");

    static final class Release {
        final long version;
        final String versionName;
        final String url;

        Release(long version, String versionName, String url) {
            this.version = version;
            this.versionName = versionName;
            this.url = url;
        }
    }

    static Release latest(long installed) throws IOException, JSONException {
        HttpURLConnection request = (HttpURLConnection) new URL(API).openConnection();
        request.setInstanceFollowRedirects(false);
        request.setConnectTimeout(6000);
        request.setReadTimeout(6000);
        request.setRequestProperty("Accept", "application/vnd.github+json");
        request.setRequestProperty("User-Agent", "PluckPlay-Android");
        try {
            if (request.getResponseCode() != 200) throw new IOException("Release list unavailable");
            try (InputStream source = request.getInputStream(); ByteArrayOutputStream buffer = new ByteArrayOutputStream()) {
                byte[] data = new byte[4096];
                for (int count; (count = source.read(data)) != -1;) {
                    if (buffer.size() + count > 1_048_576) throw new IOException("Release list too large");
                    buffer.write(data, 0, count);
                }
                return select(new JSONArray(new String(buffer.toByteArray(), StandardCharsets.UTF_8)), installed);
            }
        } finally {
            request.disconnect();
        }
    }

    static Release select(JSONArray releases, long installed) {
        Release newest = null;
        for (int i = 0; i < releases.length(); i++) {
            JSONObject release = releases.optJSONObject(i);
            if (release == null || release.optBoolean("draft")) continue;
            String tag = release.optString("tag_name");
            JSONArray assets = release.optJSONArray("assets");
            if (assets == null || !tag.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,79}")) continue;
            for (int j = 0; j < assets.length(); j++) {
                JSONObject asset = assets.optJSONObject(j);
                if (asset == null || !"uploaded".equals(asset.optString("state"))) continue;
                String name = asset.optString("name");
                Matcher match = APK.matcher(name);
                if (!match.matches()) continue;
                String url = DOWNLOAD + tag + "/" + name;
                if (!url.equals(asset.optString("browser_download_url"))) continue;
                long version;
                String versionName;
                if (match.group(1) != null) {
                    version = Long.parseLong(match.group(1));
                    versionName = "Preview " + match.group(1);
                } else {
                    version = Long.parseLong(match.group(2)) * 10_000L + Long.parseLong(match.group(3)) * 100L + Long.parseLong(match.group(4));
                    versionName = match.group(2) + "." + match.group(3) + "." + match.group(4);
                }
                if (version > installed && (newest == null || version > newest.version)) newest = new Release(version, versionName, url);
            }
        }
        return newest;
    }
}
