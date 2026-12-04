package studio.pluckten.pluckplay;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.database.sqlite.SQLiteStatement;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.UnsupportedEncodingException;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Biblioteca local do aparelho: playlists M3U importadas pelo usuário, favoritos e progresso. */
final class LocalLibrary extends SQLiteOpenHelper {
    static final int FILM = 1, EPISODE = 2, LIVE = 3;
    private static final Pattern EPISODE_TAG = Pattern.compile("(?i)\\b[ST](\\d{1,3})[\\s._-]*EP?(\\d{1,4})\\b");
    private static final Pattern ATTRIBUTE = Pattern.compile("([A-Za-z0-9_-]+)=\"([^\"]*)\"");
    private static final Pattern FILM_CATEGORY = Pattern.compile("\\b(?:filmes?|movies?|cinema|vod)\\b");
    private static final Pattern LIVE_CATEGORY = Pattern.compile("\\b(?:tv ao vivo|ao vivo|canais|canal|esportes?|sports|iptv|live|24h)\\b");
    private static final Pattern SERIES_CATEGORY = Pattern.compile("\\b(?:series?|tv shows|novelas?|animes?|desenhos?)\\b");
    private static final String[] FILM_SUFFIXES = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"};
    private static final String LOGO_PROXY = "https://appassets.androidplatform.net/logo?u=";
    private static LocalLibrary instance;

    private final Context appContext;

    static synchronized LocalLibrary get(Context context) {
        if (instance == null) instance = new LocalLibrary(context.getApplicationContext());
        return instance;
    }

    private LocalLibrary(Context context) {
        super(context, "library.db", null, 4);
        this.appContext = context.getApplicationContext();
        setWriteAheadLoggingEnabled(true);
    }

    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE playlists (id INTEGER PRIMARY KEY, name TEXT NOT NULL, source TEXT NOT NULL UNIQUE," +
            " remote INTEGER NOT NULL, added INTEGER NOT NULL, gen INTEGER NOT NULL DEFAULT 0)");
        db.execSQL("CREATE TABLE shows (id INTEGER PRIMARY KEY, playlist INTEGER NOT NULL, title TEXT NOT NULL, norm TEXT NOT NULL," +
            " grp TEXT NOT NULL, logo TEXT NOT NULL, gen INTEGER NOT NULL, UNIQUE(playlist, norm, grp))");
        db.execSQL("CREATE TABLE media (id INTEGER PRIMARY KEY, playlist INTEGER NOT NULL, title TEXT NOT NULL, norm TEXT NOT NULL," +
            " film_key TEXT NOT NULL DEFAULT '', grp TEXT NOT NULL, kind INTEGER NOT NULL, show INTEGER NOT NULL, season INTEGER NOT NULL, episode INTEGER NOT NULL," +
            " url TEXT NOT NULL, logo TEXT NOT NULL, agent TEXT NOT NULL, referrer TEXT NOT NULL, gen INTEGER NOT NULL," +
            " UNIQUE(playlist, url))");
        db.execSQL("CREATE INDEX media_kind ON media(kind, id)");
        db.execSQL("CREATE INDEX media_film_key ON media(kind, film_key, id)");
        db.execSQL("CREATE INDEX media_group ON media(kind, grp, id)");
        db.execSQL("CREATE INDEX media_show ON media(show, season, episode, id)");
        db.execSQL("CREATE INDEX shows_group ON shows(grp, id)");
        db.execSQL("CREATE TABLE favorites (ref TEXT PRIMARY KEY, added INTEGER NOT NULL)");
        db.execSQL("CREATE TABLE progress (media INTEGER PRIMARY KEY, position INTEGER NOT NULL, duration INTEGER NOT NULL," +
            " updated INTEGER NOT NULL)");
        db.execSQL("CREATE TABLE tmdb_cache (cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, full INTEGER NOT NULL DEFAULT 0)");
        db.execSQL("CREATE TABLE media_genres (cache_key TEXT NOT NULL, genre TEXT NOT NULL, PRIMARY KEY(cache_key, genre))");
    }

    @Override public void onUpgrade(SQLiteDatabase db, int from, int to) {
        if (from < 2) {
            db.execSQL("CREATE TABLE IF NOT EXISTS tmdb_cache (cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, full INTEGER NOT NULL DEFAULT 0)");
        }
        if (from < 3) {
            db.execSQL("CREATE TABLE IF NOT EXISTS media_genres (cache_key TEXT NOT NULL, genre TEXT NOT NULL, PRIMARY KEY(cache_key, genre))");
        }
        if (from < 4) {
            db.execSQL("ALTER TABLE media ADD COLUMN film_key TEXT NOT NULL DEFAULT ''");
            db.execSQL("CREATE INDEX IF NOT EXISTS media_film_key ON media(kind, film_key, id)");
            backfillFilmKeys(db);
        }
    }

    private static void backfillFilmKeys(SQLiteDatabase db) {
        SQLiteStatement update = db.compileStatement("UPDATE media SET film_key=? WHERE id=?");
        Cursor cursor = db.rawQuery("SELECT id, title FROM media WHERE kind=1 AND film_key=''", null);
        db.beginTransaction();
        try {
            while (cursor.moveToNext()) {
                String clean = TmdbClient.cleanQuery(cursor.getString(1))[0];
                update.bindString(1, fold(clean));
                update.bindLong(2, cursor.getLong(0));
                update.executeUpdateDelete();
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
            cursor.close();
            update.close();
        }
    }

    // ---------------------------------------------------------------- importação

    interface Progress { void update(int count); }

    static final class Imported {
        int films, episodes, live;
        String message() {
            if (films + episodes + live == 0) return "A playlist não tem links de vídeo HTTP ou HTTPS.";
            return String.format(new Locale("pt", "BR"), "Playlist importada: %,d filmes, %,d episódios e %,d canais.", films, episodes, live);
        }
    }

    Imported importUrl(String address, Progress progress) throws IOException {
        URI parsed;
        try { parsed = URI.create(address.trim()); } catch (IllegalArgumentException invalid) { throw new IOException("Endereço inválido."); }
        String scheme = parsed.getScheme() == null ? "" : parsed.getScheme().toLowerCase(Locale.ROOT);
        if (!scheme.equals("http") && !scheme.equals("https") || parsed.getHost() == null)
            throw new IOException("Use um endereço HTTP ou HTTPS.");
        HttpURLConnection connection = open(parsed.toString());
        try (InputStream body = connection.getInputStream()) {
            String path = parsed.getPath() == null ? "" : parsed.getPath();
            String name = path.substring(path.lastIndexOf('/') + 1);
            return importStream(body, parsed.toString(), true, name.isEmpty() ? parsed.getHost() : name, progress);
        } finally {
            connection.disconnect();
        }
    }

    /** Abre um link seguindo redirecionamentos entre http e https, como o VLC faz. */
    static HttpURLConnection open(String address) throws IOException {
        String current = address;
        for (int hop = 0; hop < 6; hop++) {
            HttpURLConnection connection = (HttpURLConnection) new URL(current).openConnection();
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(15000);
            connection.setReadTimeout(60000);
            connection.setRequestProperty("User-Agent", "PluckPlay-Android");
            int code = connection.getResponseCode();
            if (code >= 300 && code < 400) {
                String next = connection.getHeaderField("Location");
                connection.disconnect();
                if (next == null) throw new IOException("Redirecionamento inválido.");
                current = new URL(new URL(current), next).toString();
                if (!current.startsWith("http://") && !current.startsWith("https://")) throw new IOException("Redirecionamento inválido.");
                continue;
            }
            if (code != 200) {
                connection.disconnect();
                throw new IOException("O servidor respondeu " + code + ".");
            }
            return connection;
        }
        throw new IOException("Muitos redirecionamentos.");
    }

    Imported importStream(InputStream stream, String source, boolean remote, String name, Progress progress) throws IOException {
        SQLiteDatabase db = getWritableDatabase();
        Imported result = new Imported();
        long playlist;
        int generation;
        Cursor existing = db.rawQuery("SELECT id, gen FROM playlists WHERE source=?", new String[]{source});
        try {
            if (existing.moveToFirst()) { playlist = existing.getLong(0); generation = existing.getInt(1) + 1; }
            else {
                ContentValues values = new ContentValues();
                values.put("name", name);
                values.put("source", source);
                values.put("remote", remote ? 1 : 0);
                values.put("added", System.currentTimeMillis());
                playlist = db.insertOrThrow("playlists", null, values);
                generation = 1;
            }
        } finally { existing.close(); }

        SQLiteStatement insertMedia = db.compileStatement("INSERT OR IGNORE INTO media (playlist,title,norm,film_key,grp,kind,show,season,episode,url,logo,agent,referrer,gen)" +
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)");
        SQLiteStatement updateMedia = db.compileStatement("UPDATE media SET title=?,norm=?,film_key=?,grp=?,kind=?,show=?,season=?,episode=?,logo=?,agent=?,referrer=?,gen=?" +
            " WHERE playlist=? AND url=?");
        SQLiteStatement insertShow = db.compileStatement("INSERT OR IGNORE INTO shows (playlist,title,norm,grp,logo,gen) VALUES (?,?,?,?,?,?)");
        SQLiteStatement findShow = db.compileStatement("SELECT id FROM shows WHERE playlist=? AND norm=? AND grp=?");
        SQLiteStatement touchShow = db.compileStatement("UPDATE shows SET gen=?, logo=CASE WHEN logo='' THEN ? ELSE logo END WHERE id=?");
        Map<String, Long> shows = new HashMap<>();
        BufferedReader reader = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8), 1 << 16);
        String title = null, group = "", logo = "", agent = "", referrer = "";
        int count = 0;
        db.beginTransaction();
        try {
            for (String line; (line = reader.readLine()) != null;) {
                line = line.trim();
                if (count == 0 && !line.isEmpty() && line.charAt(0) == '\uFEFF') line = line.substring(1).trim();
                if (line.isEmpty()) continue;
                if (line.regionMatches(true, 0, "#EXTINF:", 0, 8)) {
                    int comma = topLevelComma(line);
                    String attributes = comma < 0 ? line : line.substring(0, comma);
                    title = comma < 0 ? "" : line.substring(comma + 1).trim();
                    group = ""; logo = ""; agent = ""; referrer = "";
                    Matcher match = ATTRIBUTE.matcher(attributes);
                    while (match.find()) {
                        String key = match.group(1).toLowerCase(Locale.ROOT);
                        if (key.equals("group-title")) group = match.group(2).trim();
                        else if (key.equals("tvg-logo")) logo = match.group(2).trim();
                        else if (key.equals("tvg-name") && title.isEmpty()) title = match.group(2).trim();
                    }
                } else if (line.regionMatches(true, 0, "#EXTGRP:", 0, 8)) {
                    if (group.isEmpty()) group = line.substring(8).trim();
                } else if (line.regionMatches(true, 0, "#EXTVLCOPT:", 0, 11)) {
                    String option = line.substring(11);
                    int equals = option.indexOf('=');
                    if (equals > 0) {
                        String key = option.substring(0, equals).trim().toLowerCase(Locale.ROOT);
                        if (key.equals("http-user-agent")) agent = option.substring(equals + 1).trim();
                        else if (key.equals("http-referrer") || key.equals("http-referer")) referrer = option.substring(equals + 1).trim();
                    }
                } else if (line.charAt(0) != '#') {
                    String url = line;
                    String lower = url.toLowerCase(Locale.ROOT);
                    if ((lower.startsWith("http://") || lower.startsWith("https://")) && url.length() < 4096) {
                        String label = title == null || title.isEmpty() ? url.substring(url.lastIndexOf('/') + 1) : title;
                        int kind = classify(label, group, lower);
                        long show = 0;
                        int season = 0, episode = 0;
                        if (kind == EPISODE) {
                            Matcher tag = EPISODE_TAG.matcher(label);
                            String showTitle = label;
                            if (tag.find()) {
                                season = Integer.parseInt(tag.group(1));
                                episode = Integer.parseInt(tag.group(2));
                                showTitle = trimSeparators(label.substring(0, tag.start()));
                                if (showTitle.isEmpty()) showTitle = label;
                            } else season = 1;
                            String showNorm = fold(showTitle);
                            String key = showNorm + '\u001f' + group;
                            Long known = shows.get(key);
                            if (known == null) {
                                insertShow.bindLong(1, playlist); insertShow.bindString(2, showTitle); insertShow.bindString(3, showNorm);
                                insertShow.bindString(4, group); insertShow.bindString(5, logo); insertShow.bindLong(6, generation);
                                insertShow.executeInsert();
                                findShow.bindLong(1, playlist); findShow.bindString(2, showNorm); findShow.bindString(3, group);
                                known = findShow.simpleQueryForLong();
                                touchShow.bindLong(1, generation); touchShow.bindString(2, logo); touchShow.bindLong(3, known);
                                touchShow.executeUpdateDelete();
                                shows.put(key, known);
                            }
                            show = known;
                            result.episodes++;
                        } else if (kind == FILM) result.films++;
                        else result.live++;
                        String norm = fold(label);
                        String filmKey = "";
                        if (kind == FILM) {
                            filmKey = fold(TmdbClient.cleanQuery(label)[0]);
                            if (filmKey.isEmpty()) filmKey = norm.isEmpty() ? label : norm;
                        }
                        updateMedia.bindString(1, label); updateMedia.bindString(2, norm); updateMedia.bindString(3, filmKey); updateMedia.bindString(4, group);
                        updateMedia.bindLong(5, kind); updateMedia.bindLong(6, show); updateMedia.bindLong(7, season);
                        updateMedia.bindLong(8, episode); updateMedia.bindString(9, logo); updateMedia.bindString(10, agent);
                        updateMedia.bindString(11, referrer); updateMedia.bindLong(12, generation); updateMedia.bindLong(13, playlist);
                        updateMedia.bindString(14, url);
                        if (updateMedia.executeUpdateDelete() == 0) {
                            insertMedia.bindLong(1, playlist); insertMedia.bindString(2, label); insertMedia.bindString(3, norm); insertMedia.bindString(4, filmKey);
                            insertMedia.bindString(5, group); insertMedia.bindLong(6, kind); insertMedia.bindLong(7, show);
                            insertMedia.bindLong(8, season); insertMedia.bindLong(9, episode); insertMedia.bindString(10, url);
                            insertMedia.bindString(11, logo); insertMedia.bindString(12, agent); insertMedia.bindString(13, referrer);
                            insertMedia.bindLong(14, generation);
                            insertMedia.executeInsert();
                        }
                        count++;
                        if (count % 2000 == 0) {
                            db.setTransactionSuccessful();
                            db.endTransaction();
                            if (progress != null) progress.update(count);
                            db.beginTransaction();
                        }
                    }
                    title = null; group = ""; logo = ""; agent = ""; referrer = "";
                }
            }
            String[] stale = {String.valueOf(playlist), String.valueOf(generation)};
            db.execSQL("DELETE FROM media WHERE playlist=? AND gen<>?", stale);
            db.execSQL("DELETE FROM shows WHERE playlist=? AND gen<>?", stale);
            ContentValues done = new ContentValues();
            done.put("gen", generation);
            done.put("name", name);
            db.update("playlists", done, "id=?", new String[]{String.valueOf(playlist)});
            if (count == 0) db.delete("playlists", "id=?", new String[]{String.valueOf(playlist)});
            db.execSQL("DELETE FROM progress WHERE media NOT IN (SELECT id FROM media)");
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
            insertMedia.close(); updateMedia.close(); insertShow.close(); findShow.close(); touchShow.close();
        }
        return result;
    }

    private static int topLevelComma(String line) {
        boolean quoted = false;
        for (int i = 8; i < line.length(); i++) {
            char c = line.charAt(i);
            if (c == '"') quoted = !quoted;
            else if (c == ',' && !quoted) return i;
        }
        return -1;
    }

    private static String trimSeparators(String value) {
        int end = value.length();
        while (end > 0 && " -:._|[(".indexOf(value.charAt(end - 1)) >= 0) end--;
        return value.substring(0, end).trim();
    }

    static int classify(String name, String group, String lowerUrl) {
        String category = fold(group);
        String path = lowerUrl;
        int query = path.indexOf('?');
        if (query >= 0) path = path.substring(0, query);
        if (path.contains("/series/") || EPISODE_TAG.matcher(name).find()) return EPISODE;
        if (path.contains("/movie/") || FILM_CATEGORY.matcher(category).find()) return FILM;
        if (path.contains("/live/") || LIVE_CATEGORY.matcher(category).find()) return LIVE;
        if (SERIES_CATEGORY.matcher(category).find()) return EPISODE;
        for (String suffix : FILM_SUFFIXES) if (path.endsWith(suffix)) return FILM;
        return LIVE;
    }

    static String fold(String text) {
        if (text == null || text.isEmpty()) return "";
        String plain = MARKS.matcher(Normalizer.normalize(text, Normalizer.Form.NFD)).replaceAll("");
        return NON_ALNUM.matcher(plain.toLowerCase(Locale.ROOT)).replaceAll(" ").trim();
    }

    private static final Pattern MARKS = Pattern.compile("\\p{M}+");
    private static final Pattern NON_ALNUM = Pattern.compile("[^\\p{L}\\p{N}]+");

    // ---------------------------------------------------------------- consultas para a interface

    String call(String operation, JSONArray args) throws JSONException, IOException {
        switch (operation) {
            case "home": return home().toString();
            case "list": return list(args.getJSONObject(0)).toString();
            case "genres": return genres(args.isNull(0) ? null : args.optString(0)).toString();
            case "detail": return detail(args.getString(0)).toString();
            case "episodes": return episodes(args.getString(0), args.getInt(1), args.getInt(2)).toString();
            case "favorite": return String.valueOf(favorite(args.getString(0)));
            case "summary": return summary();
            case "clear": clear(); return JSONObject.quote("Biblioteca limpa. Importe uma playlist para começar.");
            case "playbackSettings": return playbackSettings().toString();
            case "setTmdb": return setTmdb(args.isNull(0) ? null : args.optString(0, "")).toString();
            case "enrichTitle": return enrichTitle(args.getString(0), args.optBoolean(1, false)).toString();
            default: throw new IOException("Operação desconhecida.");
        }
    }

    private String tmdbCredential() {
        return appContext.getSharedPreferences("tmdb", Context.MODE_PRIVATE).getString("credential", "");
    }

    private JSONObject playbackSettings() throws JSONException {
        JSONObject out = new JSONObject();
        out.put("vlcDirectory", "");
        out.put("tmdbConfigured", !tmdbCredential().isEmpty());
        return out;
    }

    private JSONObject setTmdb(String secret) throws IOException, JSONException {
        android.content.SharedPreferences prefs = appContext.getSharedPreferences("tmdb", Context.MODE_PRIVATE);
        if (secret == null || secret.trim().isEmpty()) {
            prefs.edit().remove("credential").apply();
        } else {
            String validated = TmdbClient.validate(secret);
            prefs.edit().putString("credential", validated).apply();
        }
        return playbackSettings();
    }

    private JSONObject enrichTitle(String ref, boolean full) throws IOException, JSONException {
        SQLiteDatabase db = getReadableDatabase();
        String title;
        boolean isSeries = ref.startsWith("s");
        if (isSeries) {
            long show = number(ref, 's');
            Cursor cursor = db.rawQuery("SELECT title FROM shows WHERE id=?", new String[]{String.valueOf(show)});
            try {
                if (!cursor.moveToFirst()) return new JSONObject();
                title = cursor.getString(0);
            } finally { cursor.close(); }
        } else {
            long id = number(ref, 'm');
            Cursor cursor = db.rawQuery("SELECT title, kind FROM media WHERE id=?", new String[]{String.valueOf(id)});
            try {
                if (!cursor.moveToFirst() || cursor.getInt(1) == LIVE) return new JSONObject();
                title = cursor.getString(0);
                isSeries = cursor.getInt(1) == EPISODE;
            } finally { cursor.close(); }
        }
        String cacheKey = (isSeries ? "s:" : "m:") + fold(title);
        Cursor cached = db.rawQuery("SELECT payload, full FROM tmdb_cache WHERE cache_key=?", new String[]{cacheKey});
        try {
            if (cached.moveToFirst() && (!full || cached.getInt(1) == 1)) {
                return new JSONObject(cached.getString(0));
            }
        } finally { cached.close(); }
        String credential = tmdbCredential();
        JSONObject data;
        if (!credential.isEmpty()) {
            data = TmdbClient.fetch(title, isSeries, full, credential);
        } else {
            String proxyKey = appContext.getString(R.string.pluckplay_tmdb_proxy_key);
            if (proxyKey.isEmpty()) return new JSONObject();
            data = TmdbClient.fetchRemote(title, isSeries, full, "https://owslvysogpudchvhrafh.supabase.co", proxyKey);
        }
        boolean hasFull = data.optBoolean("_full", false);
        data.remove("_full");
        if (data.length() > 0) {
            SQLiteDatabase writable = getWritableDatabase();
            ContentValues values = new ContentValues();
            values.put("cache_key", cacheKey);
            values.put("payload", data.toString());
            values.put("full", hasFull ? 1 : 0);
            writable.insertWithOnConflict("tmdb_cache", null, values, SQLiteDatabase.CONFLICT_REPLACE);
            JSONArray genresArray = data.optJSONArray("genres");
            if (genresArray != null) {
                for (int i = 0; i < genresArray.length(); i++) {
                    String g = genresArray.optString(i, "").trim();
                    if (!g.isEmpty()) {
                        ContentValues gv = new ContentValues();
                        gv.put("cache_key", cacheKey);
                        gv.put("genre", g);
                        writable.insertWithOnConflict("media_genres", null, gv, SQLiteDatabase.CONFLICT_IGNORE);
                    }
                }
            }
        }
        return data;
    }

    private static String art(String logo) {
        if (logo == null || logo.isEmpty()) return null;
        if (logo.startsWith("https://")) return logo;
        if (logo.startsWith("http://")) {
            try { return LOGO_PROXY + URLEncoder.encode(logo, "UTF-8"); }
            catch (UnsupportedEncodingException impossible) { return null; }
        }
        return null;
    }

    private boolean isFavorite(SQLiteDatabase db, String ref) {
        Cursor cursor = db.rawQuery("SELECT 1 FROM favorites WHERE ref=?", new String[]{ref});
        try { return cursor.moveToFirst(); } finally { cursor.close(); }
    }

    private JSONObject card(SQLiteDatabase db, String ref, String title, int kind, String logo, String group) throws JSONException {
        JSONObject item = new JSONObject();
        item.put("id", ref);
        item.put("title", title);
        item.put("kind", kind == FILM ? "film" : kind == EPISODE ? "series" : "live");
        String image = art(logo);
        if (image != null) {
            item.put("poster", image);
            if (kind == LIVE) item.put("backdrop", image);
        }
        JSONArray genres = new JSONArray();
        if (group != null && !group.isEmpty()) genres.put(group);
        item.put("genres", genres);
        if (group != null && !group.isEmpty()) item.put("group", group);
        item.put("favorite", isFavorite(db, ref));
        if (kind != LIVE) applyTmdbCache(db, item, title, kind == EPISODE);
        return item;
    }

    private static void applyTmdbPayload(JSONObject item, String raw) {
        if (raw == null || raw.isEmpty()) return;
        try {
            JSONObject cached = new JSONObject(raw);
            for (String field : new String[]{"poster", "backdrop", "overview", "year", "runtime", "certification"}) {
                String value = cached.optString(field, "");
                if (!value.isEmpty() && (!item.has(field) || item.optString(field).isEmpty())) item.put(field, value);
            }
            if (cached.has("rating") && !item.has("rating")) item.put("rating", cached.getDouble("rating"));
            if (cached.has("genres")) item.put("genres", cached.getJSONArray("genres"));
        } catch (JSONException ignored) { /* Cache corrompido é ignorado. */ }
    }

    private void applyTmdbCache(SQLiteDatabase db, JSONObject item, String title, boolean isSeries) throws JSONException {
        Cursor cursor = db.rawQuery("SELECT payload FROM tmdb_cache WHERE cache_key=?",
            new String[]{(isSeries ? "s:" : "m:") + fold(title)});
        try {
            if (cursor.moveToFirst()) applyTmdbPayload(item, cursor.getString(0));
        } finally { cursor.close(); }
    }

    /** Lê linhas "ref, title, kind, logo, grp" de um cursor e monta os cards em lote (evita N+1). */
    private JSONArray cards(SQLiteDatabase db, String sql, String... args) throws JSONException {
        List<String[]> rows = new ArrayList<>();
        List<Integer> kinds = new ArrayList<>();
        Cursor cursor = db.rawQuery(sql, args);
        try {
            while (cursor.moveToNext()) {
                rows.add(new String[]{cursor.getString(0), cursor.getString(1), cursor.getString(3), cursor.getString(4)});
                kinds.add(cursor.getInt(2));
            }
        } finally { cursor.close(); }
        JSONArray items = new JSONArray();
        if (rows.isEmpty()) return items;

        Set<String> favSet = new HashSet<>();
        StringBuilder favPlaceholders = new StringBuilder();
        String[] favArgs = new String[rows.size()];
        for (int i = 0; i < rows.size(); i++) {
            if (i > 0) favPlaceholders.append(',');
            favPlaceholders.append('?');
            favArgs[i] = rows.get(i)[0];
        }
        Cursor favCur = db.rawQuery("SELECT ref FROM favorites WHERE ref IN (" + favPlaceholders + ")", favArgs);
        try {
            while (favCur.moveToNext()) favSet.add(favCur.getString(0));
        } finally { favCur.close(); }

        Map<String, String> tmdbMap = new HashMap<>();
        List<String> cacheKeys = new ArrayList<>();
        for (int i = 0; i < rows.size(); i++) {
            int kind = kinds.get(i);
            if (kind != LIVE) cacheKeys.add((kind == EPISODE ? "s:" : "m:") + fold(rows.get(i)[1]));
        }
        if (!cacheKeys.isEmpty()) {
            StringBuilder tmdbPlaceholders = new StringBuilder();
            String[] tmdbArgs = cacheKeys.toArray(new String[0]);
            for (int i = 0; i < tmdbArgs.length; i++) {
                if (i > 0) tmdbPlaceholders.append(',');
                tmdbPlaceholders.append('?');
            }
            Cursor tmdbCur = db.rawQuery("SELECT cache_key, payload FROM tmdb_cache WHERE cache_key IN (" + tmdbPlaceholders + ")", tmdbArgs);
            try {
                while (tmdbCur.moveToNext()) tmdbMap.put(tmdbCur.getString(0), tmdbCur.getString(1));
            } finally { tmdbCur.close(); }
        }

        for (int i = 0; i < rows.size(); i++) {
            String[] row = rows.get(i);
            int kind = kinds.get(i);
            JSONObject item = new JSONObject();
            item.put("id", row[0]);
            item.put("title", row[1]);
            item.put("kind", kind == FILM ? "film" : kind == EPISODE ? "series" : "live");
            String image = art(row[2]);
            if (image != null) {
                item.put("poster", image);
                if (kind == LIVE) item.put("backdrop", image);
            }
            JSONArray genres = new JSONArray();
            if (row[3] != null && !row[3].isEmpty()) genres.put(row[3]);
            item.put("genres", genres);
            if (row[3] != null && !row[3].isEmpty()) item.put("group", row[3]);
            item.put("favorite", favSet.contains(row[0]));
            if (kind != LIVE) {
                String key = (kind == EPISODE ? "s:" : "m:") + fold(row[1]);
                applyTmdbPayload(item, tmdbMap.get(key));
            }
            items.put(item);
        }
        return items;
    }

    private JSONObject home() throws JSONException {
        SQLiteDatabase db = getReadableDatabase();
        JSONObject home = new JSONObject();
        JSONArray films = cards(db, "SELECT 'm'||min(id), min(title), 1, max(logo), min(grp) FROM media WHERE kind=1" +
            " GROUP BY film_key ORDER BY max(id) DESC LIMIT 18");
        JSONArray series = cards(db, "SELECT 's'||id, title, 2, logo, grp FROM shows ORDER BY id DESC LIMIT 12");
        JSONArray live = cards(db, "SELECT 'm'||id, title, kind, logo, grp FROM media WHERE kind=3 ORDER BY logo='' ASC, id LIMIT 12");
        JSONArray features = cards(db, "SELECT 'm'||id, title, kind, logo, grp FROM media WHERE kind=1 AND logo<>'' ORDER BY id DESC LIMIT 5");
        if (features.length() == 0) features = cards(db, "SELECT 's'||id, title, 2, logo, grp FROM shows WHERE logo<>'' ORDER BY id DESC LIMIT 5");
        if (features.length() == 0) features = cards(db, "SELECT 'm'||id, title, kind, logo, grp FROM media WHERE kind=3 AND logo<>'' ORDER BY random() LIMIT 5");
        if (features.length() == 0 && films.length() > 0) { features = new JSONArray(); features.put(films.get(0)); }
        if (features.length() == 0 && series.length() > 0) { features = new JSONArray(); features.put(series.get(0)); }
        if (features.length() == 0 && live.length() > 0) { features = new JSONArray(); features.put(live.get(0)); }
        home.put("features", features);
        home.put("watching", watching(db));
        JSONArray around = cards(db, "SELECT 'm'||id, title, kind, logo, grp FROM media WHERE id IN" +
            " (SELECT id FROM media WHERE kind=1 AND logo<>'' ORDER BY random() LIMIT 12)");
        if (around.length() == 0) {
            around = cards(db, "SELECT 'm'||id, title, kind, logo, grp FROM media WHERE id IN" +
                " (SELECT id FROM media WHERE kind=3 AND logo<>'' ORDER BY random() LIMIT 12)");
        }
        home.put("around", around);
        home.put("films", films);
        home.put("series", series);
        home.put("live", live);
        JSONArray genres = new JSONArray();
        Cursor cursor = db.rawQuery("SELECT grp FROM media WHERE kind=1 AND grp<>'' GROUP BY grp ORDER BY count(*) DESC LIMIT 16", null);
        try { while (cursor.moveToNext()) genres.put(cursor.getString(0)); } finally { cursor.close(); }
        if (genres.length() == 0) {
            Cursor liveGenres = db.rawQuery("SELECT grp FROM media WHERE kind=3 AND grp<>'' GROUP BY grp ORDER BY count(*) DESC LIMIT 16", null);
            try { while (liveGenres.moveToNext()) genres.put(liveGenres.getString(0)); } finally { liveGenres.close(); }
        }
        home.put("genres", genres);
        return home;
    }

    private JSONArray watching(SQLiteDatabase db) throws JSONException {
        JSONArray items = new JSONArray();
        java.util.Set<Long> seenShows = new java.util.HashSet<>();
        Cursor cursor = db.rawQuery("SELECT m.id, m.title, m.kind, m.logo, m.grp, m.show, m.season, m.episode, p.position, p.duration," +
            " s.title, s.logo FROM progress p JOIN media m ON m.id=p.media LEFT JOIN shows s ON s.id=m.show" +
            " WHERE p.duration>0 AND p.position < p.duration*0.95 ORDER BY p.updated DESC LIMIT 30", null);
        try {
            while (cursor.moveToNext() && items.length() < 10) {
                long show = cursor.getLong(5);
                double fraction = Math.max(0.02, Math.min(1, cursor.getDouble(8) / cursor.getDouble(9)));
                JSONObject item;
                if (show > 0) {
                    if (!seenShows.add(show)) continue;
                    item = card(db, "s" + show, cursor.isNull(10) ? cursor.getString(1) : cursor.getString(10), EPISODE,
                        cursor.isNull(11) || cursor.getString(11).isEmpty() ? cursor.getString(3) : cursor.getString(11), cursor.getString(4));
                    item.put("resumeId", "m" + cursor.getLong(0));
                    item.put("resumeSeason", cursor.getInt(6));
                    item.put("resumeLabel", "T" + cursor.getInt(6) + " · E" + cursor.getInt(7));
                } else {
                    item = card(db, "m" + cursor.getLong(0), cursor.getString(1), cursor.getInt(2), cursor.getString(3), cursor.getString(4));
                    long left = Math.max(1, (cursor.getLong(9) - cursor.getLong(8)) / 60000);
                    item.put("resumeLabel", "Restam " + left + " min");
                }
                item.put("progress", fraction);
                items.put(item);
            }
        } finally { cursor.close(); }
        return items;
    }

    private JSONObject list(JSONObject query) throws JSONException {
        SQLiteDatabase db = getReadableDatabase();
        String kind = query.optString("kind", "");
        String genre = query.optString("genre", "");
        boolean mine = query.optBoolean("mine");
        int limit = Math.max(1, Math.min(60, query.optInt("limit", 24)));
        int offset = Math.max(0, query.optInt("offset", 0));
        String[] terms = fold(query.optString("term", "")).split(" ");
        List<String> mediaArgs = new ArrayList<>(), showArgs = new ArrayList<>();
        StringBuilder mediaWhere = new StringBuilder(), showWhere = new StringBuilder(" WHERE 1=1");
        if (kind.equals("film")) mediaWhere.append(" WHERE m.kind=1");
        else if (kind.equals("live")) mediaWhere.append(" WHERE m.kind=3");
        else mediaWhere.append(" WHERE m.kind IN (1,3)");
        for (String term : terms) {
            if (term.isEmpty()) continue;
            mediaWhere.append(" AND m.norm LIKE ?"); mediaArgs.add("%" + term + "%");
            showWhere.append(" AND s.norm LIKE ?"); showArgs.add("%" + term + "%");
        }
        if (!genre.isEmpty()) {
            mediaWhere.append(" AND (m.grp=? OR ('m:'||m.norm) IN (SELECT cache_key FROM media_genres WHERE genre=?))");
            mediaArgs.add(genre); mediaArgs.add(genre);
            showWhere.append(" AND (s.grp=? OR ('s:'||s.norm) IN (SELECT cache_key FROM media_genres WHERE genre=?))");
            showArgs.add(genre); showArgs.add(genre);
        }
        if (mine) {
            mediaWhere.append(" AND ('m'||m.id) IN (SELECT ref FROM favorites)");
            showWhere.append(" AND ('s'||s.id) IN (SELECT ref FROM favorites)");
        }
        String media = kind.equals("film")
            ? "SELECT 'm'||min(m.id) AS ref, min(m.title) AS title, 1 AS kind, max(m.logo) AS logo, min(m.grp) AS grp," +
              " m.film_key AS norm, max(m.id) AS ord FROM media m" + mediaWhere + " GROUP BY m.film_key"
            : "SELECT 'm'||min(m.id) AS ref, min(m.title) AS title, m.kind, max(m.logo) AS logo, min(m.grp) AS grp," +
              " CASE WHEN m.kind=1 AND m.film_key<>'' THEN m.film_key ELSE m.norm END AS norm, max(m.id) AS ord FROM media m" + mediaWhere +
              " GROUP BY CASE WHEN m.kind=1 AND m.film_key<>'' THEN m.film_key ELSE 'id:'||m.id END";
        String shows = "SELECT 's'||s.id AS ref, s.title, 2 AS kind, s.logo, s.grp, s.norm, s.id AS ord FROM shows s" + showWhere;
        boolean searching = terms.length > 0 && !terms[0].isEmpty();
        String order = searching ? " ORDER BY length(norm), norm" : " ORDER BY ord DESC";
        String sql;
        List<String> args = new ArrayList<>();
        if (kind.equals("series")) { sql = shows; args.addAll(showArgs); }
        else if (kind.isEmpty()) { sql = media + " UNION ALL " + shows; args.addAll(mediaArgs); args.addAll(showArgs); }
        else { sql = media; args.addAll(mediaArgs); }
        sql = "SELECT ref, title, kind, logo, grp FROM (" + sql + ")" + order + " LIMIT " + (limit + 1) + " OFFSET " + offset;
        JSONArray rows = cards(db, sql, args.toArray(new String[0]));
        JSONArray items = new JSONArray();
        for (int i = 0; i < Math.min(limit, rows.length()); i++) items.put(rows.get(i));
        JSONObject result = new JSONObject();
        result.put("items", items);
        result.put("more", rows.length() > limit);
        return result;
    }

    private JSONArray genres(String kind) {
        SQLiteDatabase db = getReadableDatabase();
        String sql;
        if ("series".equals(kind)) {
            sql = "SELECT genre FROM media_genres WHERE cache_key LIKE 's:%' UNION SELECT grp FROM shows WHERE grp<>'' ORDER BY 1 LIMIT 80";
        } else if ("live".equals(kind)) {
            sql = "SELECT grp FROM media WHERE kind=3 AND grp<>'' GROUP BY grp ORDER BY grp LIMIT 80";
        } else {
            sql = "SELECT genre FROM media_genres WHERE cache_key LIKE 'm:%' UNION SELECT grp FROM media WHERE kind=1 AND grp<>'' ORDER BY 1 LIMIT 80";
        }
        JSONArray values = new JSONArray();
        Cursor cursor = db.rawQuery(sql, null);
        try { while (cursor.moveToNext()) values.put(cursor.getString(0)); } finally { cursor.close(); }
        return values;
    }

    private static long number(String ref, char prefix) throws IOException {
        if (ref == null || ref.length() < 2 || ref.charAt(0) != prefix) throw new IOException("Título inválido.");
        try { return Long.parseLong(ref.substring(1)); } catch (NumberFormatException invalid) { throw new IOException("Título inválido."); }
    }

    private JSONObject detail(String ref) throws JSONException, IOException {
        SQLiteDatabase db = getReadableDatabase();
        JSONObject detail = new JSONObject();
        JSONArray seasons = new JSONArray();
        JSONObject title;
        JSONArray related;
        if (ref.startsWith("s")) {
            long show = number(ref, 's');
            Cursor cursor = db.rawQuery("SELECT title, logo, grp FROM shows WHERE id=?", new String[]{String.valueOf(show)});
            try {
                if (!cursor.moveToFirst()) throw new IOException("Título indisponível.");
                title = card(db, ref, cursor.getString(0), EPISODE, cursor.getString(1), cursor.getString(2));
                related = relatedCards(db, true, show, "s:" + fold(cursor.getString(0)), cursor.getString(2), "");
            } finally { cursor.close(); }
            Cursor numbers = db.rawQuery("SELECT season, count(*) FROM media WHERE show=? GROUP BY season ORDER BY season",
                new String[]{String.valueOf(show)});
            int total = 0;
            try {
                while (numbers.moveToNext()) {
                    JSONObject season = new JSONObject();
                    season.put("number", numbers.getInt(0));
                    season.put("name", numbers.getInt(0) == 0 ? "Extras" : "Temporada " + numbers.getInt(0));
                    season.put("episodes", new JSONArray());
                    seasons.put(season);
                    total++;
                }
            } finally { numbers.close(); }
            title.put("runtime", total == 1 ? "1 temporada" : total + " temporadas");
            Cursor resume = db.rawQuery("SELECT m.id, m.season, m.episode, p.position, p.duration FROM progress p JOIN media m ON m.id=p.media" +
                " WHERE m.show=? ORDER BY p.updated DESC LIMIT 1", new String[]{String.valueOf(show)});
            try {
                if (resume.moveToFirst() && resume.getLong(4) > 0) {
                    title.put("resumeId", "m" + resume.getLong(0));
                    title.put("resumeSeason", resume.getInt(1));
                    title.put("resumeLabel", "T" + resume.getInt(1) + " · E" + resume.getInt(2));
                    title.put("progress", Math.max(0.02, Math.min(1, resume.getDouble(3) / resume.getDouble(4))));
                }
            } finally { resume.close(); }
        } else {
            long id = number(ref, 'm');
            Cursor cursor = db.rawQuery("SELECT title, kind, logo, grp, film_key FROM media WHERE id=?", new String[]{String.valueOf(id)});
            String filmKey = "";
            int mediaKind = FILM;
            String rawTitle = "";
            try {
                if (!cursor.moveToFirst()) throw new IOException("Título indisponível.");
                rawTitle = cursor.getString(0);
                mediaKind = cursor.getInt(1);
                title = card(db, ref, rawTitle, mediaKind, cursor.getString(2), cursor.getString(3));
                filmKey = cursor.getString(4);
                String safeKey = filmKey == null ? "" : filmKey;
                String cacheKey = (mediaKind == FILM ? "m:" : "l:") + (safeKey.isEmpty() ? fold(rawTitle) : safeKey);
                related = relatedCards(db, false, id, cacheKey, cursor.getString(3), safeKey, mediaKind);
            } finally { cursor.close(); }
            if (mediaKind == FILM && filmKey != null && !filmKey.isEmpty()) {
                Cursor eds = db.rawQuery("SELECT m.id, m.title, p.position, p.duration FROM media m LEFT JOIN progress p ON p.media=m.id" +
                    " WHERE m.kind=1 AND m.film_key=? ORDER BY m.id", new String[]{filmKey});
                JSONArray versions = new JSONArray();
                try {
                    while (eds.moveToNext()) {
                        JSONObject v = new JSONObject();
                        long vId = eds.getLong(0);
                        String vTitle = eds.getString(1);
                        v.put("id", "m" + vId);
                        v.put("title", vTitle);
                        v.put("labels", versionLabels(vTitle));
                        if (!eds.isNull(3) && eds.getLong(3) > 0 && eds.getLong(2) < eds.getLong(3) * 0.95) {
                            v.put("resume", true);
                            title.put("resumeId", "m" + vId);
                        }
                        versions.put(v);
                    }
                } finally { eds.close(); }
                if (versions.length() > 1) {
                    detail.put("versions", versions);
                    title.put("versionCount", versions.length());
                    String cleanTitle = TmdbClient.cleanQuery(rawTitle)[0];
                    if (!cleanTitle.isEmpty()) title.put("title", cleanTitle);
                }
            }
            Cursor resume = db.rawQuery("SELECT position, duration FROM progress WHERE media=?", new String[]{String.valueOf(id)});
            try {
                if (resume.moveToFirst() && resume.getLong(1) > 0 && resume.getLong(0) < resume.getLong(1) * 0.95) {
                    title.put("progress", Math.max(0.02, resume.getDouble(0) / resume.getDouble(1)));
                    title.put("resumeLabel", "Restam " + Math.max(1, (resume.getLong(1) - resume.getLong(0)) / 60000) + " min");
                }
            } finally { resume.close(); }
        }
        detail.put("title", title);
        detail.put("seasons", seasons);
        detail.put("related", related);
        return detail;
    }

    private JSONArray relatedCards(SQLiteDatabase db, boolean isSeries, long currentId, String cacheKey, String grp, String filmKey) throws JSONException {
        return relatedCards(db, isSeries, currentId, cacheKey, grp, filmKey, isSeries ? EPISODE : FILM);
    }

    private JSONArray relatedCards(SQLiteDatabase db, boolean isSeries, long currentId, String cacheKey, String grp, String filmKey, int mediaKind) throws JSONException {
        if (!isSeries && mediaKind == FILM) {
            List<String> genres = new ArrayList<>();
            Cursor gCur = db.rawQuery("SELECT genre FROM media_genres WHERE cache_key=? LIMIT 3", new String[]{cacheKey});
            try {
                while (gCur.moveToNext()) genres.add(gCur.getString(0));
            } finally { gCur.close(); }
            if (!genres.isEmpty()) {
                StringBuilder gp = new StringBuilder();
                String[] gArgs = new String[genres.size() + 2];
                for (int i = 0; i < genres.size(); i++) {
                    if (i > 0) gp.append(',');
                    gp.append('?');
                    gArgs[i] = genres.get(i);
                }
                gArgs[genres.size()] = cacheKey;
                gArgs[genres.size() + 1] = String.valueOf(currentId);
                List<String> matchedKeys = new ArrayList<>();
                Cursor kCur = db.rawQuery(
                    "SELECT substr(cache_key, 3) FROM media_genres WHERE genre IN (" + gp + ") AND cache_key LIKE 'm:%' AND cache_key<>?" +
                    " GROUP BY cache_key ORDER BY count(*) DESC, ((max(rowid) * 2654435761 + ?) & 2147483647) LIMIT 12", gArgs);
                try {
                    while (kCur.moveToNext()) matchedKeys.add(kCur.getString(0));
                } finally { kCur.close(); }
                if (!matchedKeys.isEmpty()) {
                    StringBuilder kp = new StringBuilder();
                    String[] kArgs = matchedKeys.toArray(new String[0]);
                    for (int i = 0; i < kArgs.length; i++) {
                        if (i > 0) kp.append(',');
                        kp.append('?');
                    }
                    JSONArray byGenre = cards(db,
                        "SELECT 'm'||min(id), min(title), 1, max(logo), min(grp) FROM media WHERE kind=1 AND film_key IN (" + kp + ") GROUP BY film_key LIMIT 12",
                        kArgs);
                    if (byGenre.length() >= 4) return byGenre;
                }
            }
        }
        String seed = String.valueOf(currentId);
        if (isSeries) {
            return cards(db,
                "SELECT 's'||id, title, 2, logo, grp FROM (SELECT id, title, logo, grp FROM shows WHERE grp=? AND id<>? ORDER BY id DESC LIMIT 90)" +
                " ORDER BY ((id * 2654435761 + ?) & 2147483647) LIMIT 12",
                grp, seed, seed);
        }
        String safeKey = filmKey == null ? "" : filmKey;
        return cards(db,
            "SELECT 'm'||min(id), min(title), kind, max(logo), min(grp) FROM (" +
            "SELECT id, title, kind, logo, grp, film_key FROM media WHERE kind=? AND grp=? AND id<>? AND (kind<>1 OR film_key<>?) ORDER BY id DESC LIMIT 140)" +
            " GROUP BY CASE WHEN kind=1 AND film_key<>'' THEN film_key ELSE 'id:'||id END" +
            " ORDER BY ((min(id) * 2654435761 + ?) & 2147483647) LIMIT 12",
            String.valueOf(mediaKind), grp, seed, safeKey, seed);
    }

    private static JSONArray versionLabels(String rawTitle) {
        String upper = rawTitle == null ? "" : rawTitle.toUpperCase(Locale.ROOT);
        JSONArray labels = new JSONArray();
        if (upper.contains("4K") || upper.contains("UHD") || upper.contains("2160P")) labels.put("4K");
        else if (upper.contains("1080P") || upper.contains("FHD")) labels.put("1080p");
        else if (upper.contains("720P") || upper.contains("[HD]") || upper.contains("(HD)")) labels.put("720p");
        else if (upper.contains("480P") || upper.contains("[SD]") || upper.contains("(SD)")) labels.put("480p");
        if (upper.contains("DOLBY VISION") || upper.contains("[DV]") || upper.contains("(DV)")) labels.put("Dolby Vision");
        else if (upper.contains("HDR10+")) labels.put("HDR10+");
        else if (upper.contains("HDR10")) labels.put("HDR10");
        else if (upper.contains("HDR")) labels.put("HDR");
        if (upper.contains("[L]") || upper.contains("(L)") || upper.contains("LEGENDADO") || upper.contains("[LEG]") || upper.contains("(LEG)")) labels.put("Legendado");
        else if (upper.contains("DUBLADO") || upper.contains("[DUB]") || upper.contains("(DUB)")) labels.put("Dublado");
        else if (upper.contains("DUAL") || upper.contains("MULTI")) labels.put("Áudio duplo");
        if (labels.length() == 0) labels.put("Padrão");
        return labels;
    }

    private JSONObject episodes(String ref, int season, int offset) throws JSONException, IOException {
        SQLiteDatabase db = getReadableDatabase();
        long show = number(ref, 's');
        Cursor cursor = db.rawQuery("SELECT m.id, m.title, m.episode, p.position, p.duration FROM media m LEFT JOIN progress p ON p.media=m.id" +
            " WHERE m.show=? AND m.season=? ORDER BY m.episode, m.id LIMIT 25 OFFSET ?",
            new String[]{String.valueOf(show), String.valueOf(season), String.valueOf(Math.max(0, offset))});
        JSONArray items = new JSONArray();
        try {
            while (cursor.moveToNext()) {
                JSONObject episode = new JSONObject();
                episode.put("id", "m" + cursor.getLong(0));
                episode.put("title", (cursor.getInt(2) > 0 ? cursor.getInt(2) + ". " : "") + cursor.getString(1));
                if (!cursor.isNull(4) && cursor.getLong(4) > 0) {
                    long percent = Math.round(100.0 * cursor.getLong(3) / cursor.getLong(4));
                    episode.put("subtitle", percent >= 95 ? "Assistido" : "Assistido " + percent + "%");
                }
                items.put(episode);
            }
        } finally { cursor.close(); }
        JSONArray page = new JSONArray();
        for (int i = 0; i < Math.min(24, items.length()); i++) page.put(items.get(i));
        JSONObject result = new JSONObject();
        result.put("items", page);
        result.put("more", items.length() > 24);
        return result;
    }

    private boolean favorite(String ref) throws IOException {
        if (!ref.matches("[ms][0-9]{1,18}")) throw new IOException("Título inválido.");
        SQLiteDatabase db = getWritableDatabase();
        if (db.delete("favorites", "ref=?", new String[]{ref}) > 0) return false;
        ContentValues values = new ContentValues();
        values.put("ref", ref);
        values.put("added", System.currentTimeMillis());
        db.insertWithOnConflict("favorites", null, values, SQLiteDatabase.CONFLICT_REPLACE);
        return true;
    }

    private String summary() throws JSONException {
        SQLiteDatabase db = getReadableDatabase();
        JSONObject value = new JSONObject();
        Cursor cursor = db.rawQuery("SELECT (SELECT count(*) FROM playlists), (SELECT count(*) FROM playlists WHERE remote=1)," +
            " (SELECT count(*) FROM media)", null);
        try {
            cursor.moveToFirst();
            value.put("playlists", cursor.getInt(0));
            value.put("remote", cursor.getInt(1));
            value.put("items", cursor.getInt(2));
        } finally { cursor.close(); }
        return value.toString();
    }

    List<String> remoteSources() {
        List<String> sources = new ArrayList<>();
        Cursor cursor = getReadableDatabase().rawQuery("SELECT source FROM playlists WHERE remote=1 ORDER BY id", null);
        try { while (cursor.moveToNext()) sources.add(cursor.getString(0)); } finally { cursor.close(); }
        return sources;
    }

    private void clear() {
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            for (String table : new String[]{"media", "shows", "playlists", "favorites", "progress"}) db.delete(table, null, null);
            db.setTransactionSuccessful();
        } finally { db.endTransaction(); }
    }

    // ---------------------------------------------------------------- reprodução

    static final class Playable {
        long id;
        String title, url, agent, referrer;
        boolean live;
        long position;
    }

    /** Resolve um filme, canal, episódio ou série (retoma o episódio em andamento ou o primeiro). */
    Playable playable(String ref) throws IOException {
        SQLiteDatabase db = getReadableDatabase();
        long id;
        if (ref.startsWith("s")) {
            long show = number(ref, 's');
            Cursor cursor = db.rawQuery("SELECT m.id FROM progress p JOIN media m ON m.id=p.media WHERE m.show=? ORDER BY p.updated DESC LIMIT 1",
                new String[]{String.valueOf(show)});
            try {
                if (cursor.moveToFirst()) id = cursor.getLong(0);
                else {
                    Cursor first = db.rawQuery("SELECT id FROM media WHERE show=? ORDER BY season, episode, id LIMIT 1", new String[]{String.valueOf(show)});
                    try { if (!first.moveToFirst()) throw new IOException("Série sem episódios."); id = first.getLong(0); }
                    finally { first.close(); }
                }
            } finally { cursor.close(); }
        } else id = number(ref, 'm');
        Cursor cursor = db.rawQuery("SELECT m.title, m.url, m.agent, m.referrer, m.kind, p.position, p.duration FROM media m" +
            " LEFT JOIN progress p ON p.media=m.id WHERE m.id=?", new String[]{String.valueOf(id)});
        try {
            if (!cursor.moveToFirst()) throw new IOException("Título indisponível.");
            Playable playable = new Playable();
            playable.id = id;
            playable.title = cursor.getString(0);
            playable.url = cursor.getString(1);
            playable.agent = cursor.getString(2);
            playable.referrer = cursor.getString(3);
            playable.live = cursor.getInt(4) == LIVE;
            long position = cursor.isNull(5) ? 0 : cursor.getLong(5), duration = cursor.isNull(6) ? 0 : cursor.getLong(6);
            playable.position = position > 10_000 && (duration == 0 || position < duration - 60_000) ? position : 0;
            return playable;
        } finally { cursor.close(); }
    }

    void saveProgress(long media, long position, long duration) {
        if (media <= 0 || duration <= 0 || position < 0) return;
        ContentValues values = new ContentValues();
        values.put("media", media);
        values.put("position", position);
        values.put("duration", duration);
        values.put("updated", System.currentTimeMillis());
        getWritableDatabase().insertWithOnConflict("progress", null, values, SQLiteDatabase.CONFLICT_REPLACE);
    }
}
