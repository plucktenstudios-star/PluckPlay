package studio.pluckten.pluckplay;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.UnsupportedEncodingException;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Consulta a API oficial do TMDB (api.themoviedb.org/3) com a credencial configurada pelo usuário. */
final class TmdbClient {
    private static final String API = "https://api.themoviedb.org/3";
    private static final String IMG = "https://image.tmdb.org/t/p/";
    private static final Pattern HEX32 = Pattern.compile("[a-fA-F0-9]{32}");
    private static final Pattern JWT = Pattern.compile("[\\w-]+\\.[\\w-]+\\.[\\w-]+");
    private static final Pattern PREFIX = Pattern.compile("^(?i)(?:\\[(?:BR|PT-BR|PT|LAT|MULTI|DUB|LEG|HD|FHD|4K|UHD)\\]\\s*|(?:BR|PT-BR|PT|LAT|MULTI|DUB|LEG|HD|FHD|4K|UHD)\\s*[|:]\\s*)+");
    private static final Pattern SUFFIX = Pattern.compile("(?i)(?:\\s*[\\[(](?:2160p|1080p|720p|480p|4K|UHD|FHD|HD|SD|HDR(?:10\\+?)?|DV|DUAL|MULTI|DUBLADO|LEGENDADO|LAN[CÇ]AMENTO|CAM|HDCAM|TS|HDTS|TC|NACIONAL|EXTENDED|UNRATED|IMAX|3D|WEB[ .-]?(?:DL|RIP)|BLU[ .-]?RAY|BDRIP|x26[45]|HEVC|MKV|MP4|AVI|L|LEG|DUB)[\\])]\\s*|\\s+(?:2160p|1080p|720p|480p|4K|UHD|FHD|HD|SD|DUBLADO|LEGENDADO|LAN[CÇ]AMENTO|LEG|DUB))$");
    private static final Pattern EXTRA_BRACKET_TAG = Pattern.compile("\\s*\\[(?!(?:18|19|20)\\d{2}\\])[^\\[\\]]{2,28}\\]\\s*$");
    private static final Pattern YEAR = Pattern.compile("(?:\\s*[\\[(](18\\d{2}|19\\d{2}|20\\d{2})[\\])]\\s*|\\s+(18\\d{2}|19\\d{2}|20\\d{2}))$");
    private static final Pattern TRAILING_SEP = Pattern.compile("[\\s._|-]+$");

    static String validate(String raw) throws IOException {
        if (raw == null) return "";
        String value = raw.trim();
        if (value.regionMatches(true, 0, "bearer ", 0, 7)) value = value.substring(7).trim();
        if (!HEX32.matcher(value).matches() && (value.length() > 2048 || !JWT.matcher(value).matches()))
            throw new IOException("Cole a API Key ou o API Read Access Token do TMDB.");
        request("/configuration", value);
        return value;
    }

    static String[] cleanQuery(String raw) {
        String title = raw == null ? "" : raw.trim();
        Matcher prefix = PREFIX.matcher(title);
        if (prefix.find()) title = title.substring(prefix.end()).trim();
        for (int i = 0; i < 6; i++) {
            Matcher suffix = SUFFIX.matcher(title);
            if (suffix.find()) {
                title = TRAILING_SEP.matcher(title.substring(0, suffix.start())).replaceFirst("").trim();
                continue;
            }
            Matcher extra = EXTRA_BRACKET_TAG.matcher(title);
            if (!extra.find()) break;
            title = TRAILING_SEP.matcher(title.substring(0, extra.start())).replaceFirst("").trim();
        }
        String year = "";
        Matcher yearMatch = YEAR.matcher(title);
        if (yearMatch.find()) {
            year = yearMatch.group(1) != null ? yearMatch.group(1) : yearMatch.group(2);
            title = TRAILING_SEP.matcher(title.substring(0, yearMatch.start())).replaceFirst("").trim();
        }
        return new String[]{title.isEmpty() ? (raw == null ? "" : raw.trim()) : title, year};
    }

    static JSONObject fetch(String rawTitle, boolean isSeries, boolean full, String credential) throws IOException, JSONException {
        String[] query = cleanQuery(rawTitle);
        String title = query[0], year = query[1];
        if (title.isEmpty()) return new JSONObject();
        String media = isSeries ? "tv" : "movie";
        String path = "/search/" + media + "?query=" + encode(title) + "&language=pt-BR&include_adult=false"
            + (year.isEmpty() ? "" : (isSeries ? "&first_air_date_year=" : "&year=") + year);
        JSONArray results = request(path, credential).optJSONArray("results");
        if ((results == null || results.length() == 0) && !year.isEmpty()) {
            results = request("/search/" + media + "?query=" + encode(title) + "&language=pt-BR&include_adult=false", credential).optJSONArray("results");
        }
        if (results == null || results.length() == 0) return new JSONObject();
        JSONObject hit = results.getJSONObject(0);
        JSONObject out = new JSONObject();
        String poster = hit.optString("poster_path", "");
        String backdrop = hit.optString("backdrop_path", "");
        if (!poster.isEmpty() && !poster.equals("null")) out.put("poster", IMG + "w500" + poster);
        if (!backdrop.isEmpty() && !backdrop.equals("null")) out.put("backdrop", IMG + "w1280" + backdrop);
        String overview = hit.optString("overview", "");
        if (!overview.isEmpty()) out.put("overview", overview);
        String date = hit.optString(isSeries ? "first_air_date" : "release_date", "");
        if (date.length() >= 4) out.put("year", date.substring(0, 4));
        if (hit.optInt("vote_count", 0) > 0 && hit.optDouble("vote_average", 0) > 0)
            out.put("rating", Math.round(hit.getDouble("vote_average") * 10.0) / 10.0);
        if (!full) return out;

        long tmdbId = hit.optLong("id", 0);
        if (tmdbId <= 0) return out;
        String append = isSeries ? "content_ratings" : "release_dates";
        JSONObject details = request("/" + media + "/" + tmdbId + "?language=pt-BR&append_to_response=" + append, credential);
        String fullPoster = details.optString("poster_path", "");
        String fullBackdrop = details.optString("backdrop_path", "");
        if (!fullPoster.isEmpty() && !fullPoster.equals("null")) out.put("poster", IMG + "w500" + fullPoster);
        if (!fullBackdrop.isEmpty() && !fullBackdrop.equals("null")) out.put("backdrop", IMG + "w1280" + fullBackdrop);
        String fullOverview = details.optString("overview", "");
        if (!fullOverview.isEmpty()) out.put("overview", fullOverview);
        int runtime = details.optInt("runtime", 0);
        if (runtime > 0) out.put("runtime", runtime >= 60 ? (runtime / 60) + "h " + (runtime % 60) + "min" : runtime + " min");
        JSONArray genresArray = details.optJSONArray("genres");
        if (genresArray != null && genresArray.length() > 0) {
            JSONArray genres = new JSONArray();
            for (int i = 0; i < Math.min(3, genresArray.length()); i++) {
                String name = genresArray.getJSONObject(i).optString("name", "");
                if (!name.isEmpty()) genres.put(name);
            }
            if (genres.length() > 0) out.put("genres", genres);
        }
        String cert = isSeries ? tvCert(details.optJSONObject("content_ratings")) : movieCert(details.optJSONObject("release_dates"));
        if (!cert.isEmpty()) out.put("certification", cert);
        out.put("_full", true);
        return out;
    }

    static JSONObject fetchRemote(String rawTitle, boolean isSeries, boolean full, String origin, String publishableKey) throws IOException {
        if (publishableKey == null || publishableKey.isEmpty()) return new JSONObject();
        String[] query = cleanQuery(rawTitle);
        String title = query[0], year = query[1];
        if (title.isEmpty()) return new JSONObject();
        String address = origin + "/functions/v1/pluckplay-tmdb?title=" + encode(title)
            + "&kind=" + (isSeries ? "series" : "film")
            + (year.isEmpty() ? "" : "&year=" + year)
            + (full ? "&full=1" : "");
        HttpURLConnection connection = (HttpURLConnection) new URL(address).openConnection();
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(8000);
        connection.setReadTimeout(8000);
        connection.setRequestProperty("Accept", "application/json");
        connection.setRequestProperty("apikey", publishableKey);
        try {
            if (connection.getResponseCode() != 200) throw new IOException("TMDB indisponível.");
            try (InputStream in = connection.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[8192];
                for (int count; (count = in.read(buffer)) != -1;) {
                    if (out.size() + count > 512 * 1024) throw new IOException("Resposta muito grande.");
                    out.write(buffer, 0, count);
                }
                JSONObject json = new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
                if (full && json.length() > 0) json.put("_full", true);
                return json;
            } catch (JSONException invalid) {
                throw new IOException("Resposta inválida.");
            }
        } finally {
            connection.disconnect();
        }
    }

    private static String movieCert(JSONObject root) {
        if (root == null) return "";
        JSONArray list = root.optJSONArray("results");
        if (list == null) return "";
        for (String country : new String[]{"BR", "US"}) {
            for (int i = 0; i < list.length(); i++) {
                JSONObject entry = list.optJSONObject(i);
                if (entry == null || !country.equals(entry.optString("iso_3166_1"))) continue;
                JSONArray dates = entry.optJSONArray("release_dates");
                if (dates == null) continue;
                for (int j = 0; j < dates.length(); j++) {
                    JSONObject date = dates.optJSONObject(j);
                    String cert = date == null ? "" : date.optString("certification", "").trim();
                    if (!cert.isEmpty()) return cert.equals("L") ? "Livre" : cert;
                }
            }
        }
        return "";
    }

    private static String tvCert(JSONObject root) {
        if (root == null) return "";
        JSONArray list = root.optJSONArray("results");
        if (list == null) return "";
        for (String country : new String[]{"BR", "US"}) {
            for (int i = 0; i < list.length(); i++) {
                JSONObject entry = list.optJSONObject(i);
                if (entry != null && country.equals(entry.optString("iso_3166_1"))) {
                    String rating = entry.optString("rating", "").trim();
                    if (!rating.isEmpty()) return rating.equals("L") ? "Livre" : rating;
                }
            }
        }
        return "";
    }

    private static JSONObject request(String path, String credential) throws IOException {
        boolean bearer = credential.indexOf('.') >= 0;
        String url = API + path + (bearer ? "" : (path.indexOf('?') >= 0 ? "&" : "?") + "api_key=" + encode(credential));
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        connection.setConnectTimeout(8000);
        connection.setReadTimeout(8000);
        connection.setRequestProperty("Accept", "application/json");
        connection.setRequestProperty("User-Agent", "PluckPlay-Android");
        if (bearer) connection.setRequestProperty("Authorization", "Bearer " + credential);
        try {
            int code = connection.getResponseCode();
            if (code == 401 || code == 403) throw new IOException("Credencial do TMDB inválida.");
            if (code != 200) throw new IOException("TMDB indisponível (" + code + ").");
            try (InputStream in = connection.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[8192];
                for (int count; (count = in.read(buffer)) != -1;) {
                    if (out.size() + count > 1024 * 1024) throw new IOException("Resposta muito grande.");
                    out.write(buffer, 0, count);
                }
                return new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            } catch (JSONException invalid) {
                throw new IOException("Resposta inválida do TMDB.");
            }
        } finally {
            connection.disconnect();
        }
    }

    private static String encode(String value) {
        try { return URLEncoder.encode(value, "UTF-8"); }
        catch (UnsupportedEncodingException impossible) { return value; }
    }
}
