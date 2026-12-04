package studio.pluckten.pluckplay;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.graphics.Color;
import android.graphics.PorterDuff;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Arrays;

/** Baixa o APK novo publicado no GitHub e instala por cima da versão atual com o PackageInstaller. */
final class Updater {
    static final String ACTION_INSTALLED = "studio.pluckten.pluckplay.INSTALL_STATUS";
    private static final String PREFS = "pluckplay_updater";
    private static final String KEY_PENDING_PATH = "pending_apk_path";
    private static final long MAX_SIZE = 150L * 1024 * 1024;
    private final Activity activity;
    private File pending;
    private boolean busy;

    Updater(Activity activity) {
        this.activity = activity;
        String saved = prefs().getString(KEY_PENDING_PATH, null);
        if (saved != null) {
            File file = new File(saved);
            if (file.isFile()) this.pending = file;
            else prefs().edit().remove(KEY_PENDING_PATH).apply();
        }
    }

    private SharedPreferences prefs() {
        return activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    private void setPending(File file) {
        this.pending = file;
        if (file != null) prefs().edit().putString(KEY_PENDING_PATH, file.getAbsolutePath()).apply();
        else prefs().edit().remove(KEY_PENDING_PATH).apply();
    }

    private boolean uiAlive() {
        return !activity.isFinishing() && !activity.isDestroyed();
    }

    boolean busy() {
        return busy;
    }

    private int dp(int value) {
        return Math.round(value * activity.getResources().getDisplayMetrics().density);
    }

    private static GradientDrawable roundedBox(int fill, int stroke, int radiusPx) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill);
        d.setCornerRadius(radiusPx);
        if (stroke != 0) d.setStroke(2, stroke);
        return d;
    }

    private static StateListDrawable pillButtonBg(boolean primary) {
        StateListDrawable states = new StateListDrawable();
        int normal = primary ? 0xFF7C3AED : 0x1AFFFFFF;
        int focused = primary ? 0xFF8B5CF6 : 0x33FFFFFF;
        int stroke = primary ? 0x55FFFFFF : 0x2EFFFFFF;
        states.addState(new int[]{android.R.attr.state_focused}, roundedBox(focused, 0xFFFFFFFF, 999));
        states.addState(new int[]{android.R.attr.state_pressed}, roundedBox(focused, stroke, 999));
        states.addState(new int[]{}, roundedBox(normal, stroke, 999));
        return states;
    }

    private LinearLayout glassCard() {
        LinearLayout card = new LinearLayout(activity);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(22), dp(20), dp(22), dp(18));
        card.setBackground(roundedBox(0xF212101C, 0x38FFFFFF, dp(22)));
        return card;
    }

    private TextView badgeView(String text) {
        TextView badge = new TextView(activity);
        badge.setText(text);
        badge.setTextSize(11);
        badge.setTypeface(Typeface.DEFAULT_BOLD);
        badge.setTextColor(0xFFD8CCFF);
        badge.setPadding(dp(10), dp(4), dp(10), dp(4));
        badge.setBackground(roundedBox(0x2E8B5CF6, 0x55A78BFA, dp(99)));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
        lp.bottomMargin = dp(10);
        badge.setLayoutParams(lp);
        return badge;
    }

    private TextView titleView(String text) {
        TextView title = new TextView(activity);
        title.setText(text);
        title.setTextSize(19);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextColor(0xFFF5F4FB);
        return title;
    }

    private TextView bodyView(String text) {
        TextView body = new TextView(activity);
        body.setText(text);
        body.setTextSize(14);
        body.setTextColor(0xFFABA8C0);
        body.setLineSpacing(dp(3), 1f);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(8);
        body.setLayoutParams(lp);
        return body;
    }

    private Button actionButton(String text, boolean primary) {
        Button btn = new Button(activity);
        btn.setText(text);
        btn.setAllCaps(false);
        btn.setTextSize(14);
        btn.setTypeface(Typeface.DEFAULT_BOLD);
        btn.setTextColor(Color.WHITE);
        btn.setPadding(dp(18), 0, dp(18), 0);
        btn.setBackground(pillButtonBg(primary));
        return btn;
    }

    private AlertDialog showGlassDialog(LinearLayout card, boolean cancelable) {
        AlertDialog dialog = new AlertDialog.Builder(activity).setView(card).setCancelable(cancelable).create();
        if (dialog.getWindow() != null) {
            dialog.getWindow().setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        }
        dialog.show();
        return dialog;
    }

    void offer(PreviewUpdates.Release release) {
        if (!uiAlive()) return;
        String label = release.versionName != null && !release.versionName.isEmpty() ? "v" + release.versionName : "nova versão";
        LinearLayout card = glassCard();
        card.addView(badgeView("ATUALIZAÇÃO DISPONÍVEL"));
        card.addView(titleView("PluckPlay " + label));
        card.addView(bodyView("A versão " + label + " está pronta. Seus favoritos, playlists e histórico continuam salvos."));

        LinearLayout actions = new LinearLayout(activity);
        actions.setOrientation(LinearLayout.HORIZONTAL);
        actions.setGravity(Gravity.END);
        LinearLayout.LayoutParams actionsLp = new LinearLayout.LayoutParams(-1, -2);
        actionsLp.topMargin = dp(18);
        actions.setLayoutParams(actionsLp);

        Button later = actionButton("Mais tarde", false);
        Button updateNow = actionButton("Atualizar agora", true);
        LinearLayout.LayoutParams laterLp = new LinearLayout.LayoutParams(-2, dp(42));
        laterLp.rightMargin = dp(10);
        actions.addView(later, laterLp);
        actions.addView(updateNow, new LinearLayout.LayoutParams(-2, dp(42)));
        card.addView(actions);

        AlertDialog dialog = showGlassDialog(card, true);
        later.setOnClickListener(v -> dialog.dismiss());
        updateNow.setOnClickListener(v -> {
            dialog.dismiss();
            download(release);
        });
        updateNow.requestFocus();
    }

    private void download(PreviewUpdates.Release release) {
        if (busy || !uiAlive()) return;
        busy = true;
        LinearLayout card = glassCard();
        card.addView(badgeView("BAIXANDO ATUALIZAÇÃO"));
        card.addView(titleView("Atualizando o PluckPlay"));
        ProgressBar bar = new ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        bar.setIndeterminate(true);
        bar.getProgressDrawable().setColorFilter(0xFFA78BFA, PorterDuff.Mode.SRC_IN);
        bar.getIndeterminateDrawable().setColorFilter(0xFF22D3EE, PorterDuff.Mode.SRC_IN);
        LinearLayout.LayoutParams barLp = new LinearLayout.LayoutParams(-1, dp(8));
        barLp.topMargin = dp(16);
        barLp.bottomMargin = dp(10);
        card.addView(bar, barLp);
        TextView label = bodyView("Conectando ao servidor…");
        card.addView(label);
        AlertDialog dialog = showGlassDialog(card, false);
        new Thread(() -> {
            File target = new File(new File(activity.getCacheDir(), "updates"), "PluckPlay-Preview-" + release.version + ".apk");
            try {
                File folder = target.getParentFile();
                if (folder != null && !folder.isDirectory() && !folder.mkdirs()) throw new IOException("Sem espaço para a atualização.");
                File[] old = folder == null ? null : folder.listFiles();
                if (old != null) for (File file : old) if (!file.equals(target)) file.delete();
                HttpURLConnection connection = openHttps(release.url);
                long total = connection.getContentLengthLong();
                if (total > MAX_SIZE) throw new IOException("Arquivo de atualização muito grande.");
                try (InputStream input = connection.getInputStream(); OutputStream output = new FileOutputStream(target)) {
                    byte[] buffer = new byte[64 * 1024];
                    long received = 0;
                    int lastPercent = -1;
                    for (int count; (count = input.read(buffer)) != -1;) {
                        received += count;
                        if (received > MAX_SIZE) throw new IOException("Arquivo de atualização muito grande.");
                        output.write(buffer, 0, count);
                        int percent = total > 0 ? (int) (received * 100 / total) : -1;
                        if (percent != lastPercent) {
                            lastPercent = percent;
                            final long done = received;
                            activity.runOnUiThread(() -> {
                                if (!uiAlive()) return;
                                if (percent >= 0) {
                                    bar.setIndeterminate(false);
                                    bar.setProgress(percent);
                                    label.setText(String.format("Baixando… %d%% (%.1f MB)", percent, done / 1048576.0));
                                } else {
                                    label.setText(String.format("Baixando… %.1f MB", done / 1048576.0));
                                }
                            });
                        }
                    }
                } finally {
                    connection.disconnect();
                }
                verify(target, release.version);
                activity.runOnUiThread(() -> {
                    if (uiAlive() && dialog.isShowing()) dialog.dismiss();
                    busy = false;
                    setPending(target);
                    if (uiAlive()) installWhenAllowed();
                });
            } catch (IOException | RuntimeException failure) {
                target.delete();
                activity.runOnUiThread(() -> {
                    if (uiAlive() && dialog.isShowing()) dialog.dismiss();
                    busy = false;
                    if (uiAlive()) toast("Não foi possível baixar a atualização. " + (failure.getMessage() == null ? "" : failure.getMessage()));
                });
            }
        }, "PluckPlay update download").start();
    }

    private static HttpURLConnection openHttps(String initial) throws IOException {
        URL current = new URL(initial);
        for (int hops = 0; hops < 6; hops++) {
            if (!"https".equalsIgnoreCase(current.getProtocol())) throw new IOException("Download inseguro bloqueado.");
            HttpURLConnection connection = (HttpURLConnection) current.openConnection();
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(15_000);
            connection.setReadTimeout(30_000);
            connection.setRequestProperty("User-Agent", "PluckPlay-Android");
            int code = connection.getResponseCode();
            if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                String location = connection.getHeaderField("Location");
                connection.disconnect();
                if (location == null || location.isEmpty()) throw new IOException("Redirecionamento inválido.");
                current = new URL(current, location);
                continue;
            }
            if (code < 200 || code >= 300) {
                connection.disconnect();
                throw new IOException("HTTP " + code);
            }
            return connection;
        }
        throw new IOException("Muitos redirecionamentos.");
    }

    /** Confere se o APK é do PluckPlay, mais novo e assinado pela mesma chave. */
    @SuppressWarnings("deprecation")
    private void verify(File apk, long expected) throws IOException {
        PackageManager manager = activity.getPackageManager();
        int flags = Build.VERSION.SDK_INT >= 28
            ? (PackageManager.GET_SIGNING_CERTIFICATES | PackageManager.GET_SIGNATURES)
            : PackageManager.GET_SIGNATURES;
        PackageInfo downloaded = manager.getPackageArchiveInfo(apk.getPath(), flags);
        if (downloaded == null || !activity.getPackageName().equals(downloaded.packageName))
            throw new IOException("O arquivo baixado não é o PluckPlay.");
        try {
            PackageInfo installed = manager.getPackageInfo(activity.getPackageName(), flags);
            long downloadedVersion = version(downloaded);
            if (downloadedVersion <= version(installed) || (expected > 0 && downloadedVersion != expected))
                throw new IOException("A versão baixada não confere.");
            Signature[] mine = signatures(installed), theirs = signatures(downloaded);
            if (mine == null || mine.length == 0 || theirs == null || theirs.length == 0 || !Arrays.equals(mine, theirs))
                throw new IOException("A assinatura do arquivo não confere.");
        } catch (PackageManager.NameNotFoundException impossible) {
            throw new IOException("Instalação atual não encontrada.");
        }
    }

    @SuppressWarnings("deprecation")
    private static long version(PackageInfo info) {
        return Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
    }

    @SuppressWarnings("deprecation")
    private static Signature[] signatures(PackageInfo info) {
        if (Build.VERSION.SDK_INT >= 28 && info.signingInfo != null) {
            Signature[] signers = info.signingInfo.getApkContentsSigners();
            if (signers != null && signers.length > 0) return signers;
        }
        return info.signatures;
    }

    /** Chamado no onResume: continua a instalação quando o usuário volta da tela de permissão. */
    void resume() {
        if (pending != null && !busy) installWhenAllowed();
    }

    private void installWhenAllowed() {
        if (pending == null || !uiAlive()) return;
        if (!pending.isFile()) { setPending(null); return; }
        if (Build.VERSION.SDK_INT >= 26 && !activity.getPackageManager().canRequestPackageInstalls()) {
            LinearLayout card = glassCard();
            card.addView(badgeView("PERMISSÃO NECESSÁRIA"));
            card.addView(titleView("Permitir atualizações"));
            card.addView(bodyView("Para instalar a nova versão, permita que o PluckPlay instale apps. Ative a opção e volte para o PluckPlay."));
            LinearLayout actions = new LinearLayout(activity);
            actions.setOrientation(LinearLayout.HORIZONTAL);
            actions.setGravity(Gravity.END);
            LinearLayout.LayoutParams actionsLp = new LinearLayout.LayoutParams(-1, -2);
            actionsLp.topMargin = dp(18);
            actions.setLayoutParams(actionsLp);
            Button cancel = actionButton("Cancelar", false);
            Button open = actionButton("Abrir ajustes", true);
            LinearLayout.LayoutParams cancelLp = new LinearLayout.LayoutParams(-2, dp(42));
            cancelLp.rightMargin = dp(10);
            actions.addView(cancel, cancelLp);
            actions.addView(open, new LinearLayout.LayoutParams(-2, dp(42)));
            card.addView(actions);
            AlertDialog dialog = showGlassDialog(card, true);
            cancel.setOnClickListener(v -> {
                setPending(null);
                dialog.dismiss();
            });
            open.setOnClickListener(v -> {
                dialog.dismiss();
                try {
                    activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + activity.getPackageName())));
                } catch (RuntimeException unavailable) {
                    setPending(null);
                    toast("Abra os ajustes do Android e permita que o PluckPlay instale apps.");
                }
            });
            open.requestFocus();
            return;
        }
        File apk = pending;
        setPending(null);
        install(apk);
    }

    private void install(File apk) {
        busy = true;
        new Thread(() -> {
            PackageInstaller installer = activity.getPackageManager().getPackageInstaller();
            int sessionId = -1;
            try {
                PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
                params.setAppPackageName(activity.getPackageName());
                params.setSize(apk.length());
                sessionId = installer.createSession(params);
                try (PackageInstaller.Session session = installer.openSession(sessionId)) {
                    try (InputStream input = new FileInputStream(apk); OutputStream output = session.openWrite("pluckplay.apk", 0, apk.length())) {
                        byte[] buffer = new byte[64 * 1024];
                        for (int count; (count = input.read(buffer)) != -1;) output.write(buffer, 0, count);
                        session.fsync(output);
                    }
                    Intent callback = new Intent(activity, Library.class).setAction(ACTION_INSTALLED);
                    int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                    PendingIntent status = PendingIntent.getActivity(activity, 7, callback, flags);
                    session.commit(status.getIntentSender());
                    sessionId = -1;
                }
                activity.runOnUiThread(() -> busy = false);
            } catch (IOException | RuntimeException failure) {
                if (sessionId >= 0) {
                    try { installer.abandonSession(sessionId); } catch (RuntimeException ignored) {}
                }
                activity.runOnUiThread(() -> {
                    busy = false;
                    if (uiAlive()) toast("Não foi possível iniciar a instalação.");
                });
            }
        }, "PluckPlay update install").start();
    }

    /** Recebe o retorno do PackageInstaller (Library usa launchMode singleTop). */
    @SuppressWarnings("deprecation")
    void handle(Intent intent) {
        if (intent == null || !ACTION_INSTALLED.equals(intent.getAction())) return;
        int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm != null) {
                try { activity.startActivity(confirm); } catch (RuntimeException unavailable) { toast("Não foi possível abrir o instalador."); }
            }
        } else if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
            String message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
            toast("A atualização não foi instalada." + (message == null ? "" : " " + message));
        }
    }

    private void toast(String text) {
        Toast.makeText(activity, text, Toast.LENGTH_LONG).show();
    }
}
