package studio.pluckten.pluckplay;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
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
import java.util.Arrays;

/** Baixa o APK novo publicado no GitHub e instala por cima da versão atual com o PackageInstaller. */
final class Updater {
    static final String ACTION_INSTALLED = "studio.pluckten.pluckplay.INSTALL_STATUS";
    private static final long MAX_SIZE = 150L * 1024 * 1024;
    private final Activity activity;
    private File pending;
    private boolean busy;

    Updater(Activity activity) {
        this.activity = activity;
    }

    boolean busy() {
        return busy;
    }

    void offer(PreviewUpdates.Release release) {
        new AlertDialog.Builder(activity).setTitle("Atualização disponível")
            .setMessage("A Preview " + release.version + " do PluckPlay está pronta. Seus favoritos, playlists e histórico continuam salvos.")
            .setNegativeButton("Mais tarde", null)
            .setPositiveButton("Atualizar agora", (dialog, which) -> download(release)).show();
    }

    private void download(PreviewUpdates.Release release) {
        if (busy) return;
        busy = true;
        LinearLayout layout = new LinearLayout(activity);
        layout.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(20 * activity.getResources().getDisplayMetrics().density);
        layout.setPadding(pad, pad / 2, pad, 0);
        ProgressBar bar = new ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        bar.setIndeterminate(true);
        TextView label = new TextView(activity);
        label.setText("Baixando…");
        layout.addView(bar);
        layout.addView(label);
        AlertDialog dialog = new AlertDialog.Builder(activity).setTitle("Atualizando o PluckPlay").setView(layout).setCancelable(false).show();
        new Thread(() -> {
            File target = new File(new File(activity.getCacheDir(), "updates"), "PluckPlay-Preview-" + release.version + ".apk");
            try {
                File folder = target.getParentFile();
                if (folder != null && !folder.isDirectory() && !folder.mkdirs()) throw new IOException("Sem espaço para a atualização.");
                File[] old = folder == null ? null : folder.listFiles();
                if (old != null) for (File file : old) if (!file.equals(target)) file.delete();
                HttpURLConnection connection = LocalLibrary.open(release.url);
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
                                if (percent >= 0) { bar.setIndeterminate(false); bar.setProgress(percent); }
                                label.setText(String.format("Baixando… %.1f MB", done / 1048576.0));
                            });
                        }
                    }
                } finally {
                    connection.disconnect();
                }
                verify(target, release.version);
                activity.runOnUiThread(() -> {
                    dialog.dismiss();
                    busy = false;
                    pending = target;
                    installWhenAllowed();
                });
            } catch (IOException | RuntimeException failure) {
                target.delete();
                activity.runOnUiThread(() -> {
                    dialog.dismiss();
                    busy = false;
                    toast("Não foi possível baixar a atualização. " + (failure.getMessage() == null ? "" : failure.getMessage()));
                });
            }
        }, "PluckPlay update download").start();
    }

    /** Confere se o APK é do PluckPlay, mais novo e assinado pela mesma chave. */
    private void verify(File apk, long expected) throws IOException {
        PackageManager manager = activity.getPackageManager();
        int flags = Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageInfo downloaded = manager.getPackageArchiveInfo(apk.getPath(), flags);
        if (downloaded == null || !activity.getPackageName().equals(downloaded.packageName))
            throw new IOException("O arquivo baixado não é o PluckPlay.");
        try {
            PackageInfo installed = manager.getPackageInfo(activity.getPackageName(), flags);
            if (version(downloaded) <= version(installed)) throw new IOException("A versão baixada não é mais nova.");
            Signature[] mine = signatures(installed), theirs = signatures(downloaded);
            if (mine != null && theirs != null && !Arrays.equals(mine, theirs))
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
        if (Build.VERSION.SDK_INT >= 28 && info.signingInfo != null) return info.signingInfo.getApkContentsSigners();
        return info.signatures;
    }

    /** Chamado no onResume: continua a instalação quando o usuário volta da tela de permissão. */
    void resume() {
        if (pending != null && !busy) installWhenAllowed();
    }

    private void installWhenAllowed() {
        if (pending == null) return;
        if (Build.VERSION.SDK_INT >= 26 && !activity.getPackageManager().canRequestPackageInstalls()) {
            new AlertDialog.Builder(activity).setTitle("Permitir atualizações")
                .setMessage("Para instalar a nova versão, permita que o PluckPlay instale apps. Ative a opção e volte para o PluckPlay.")
                .setNegativeButton("Cancelar", (dialog, which) -> pending = null)
                .setPositiveButton("Abrir ajustes", (dialog, which) -> {
                    try {
                        activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + activity.getPackageName())));
                    } catch (RuntimeException unavailable) {
                        pending = null;
                        toast("Abra os ajustes do Android e permita que o PluckPlay instale apps.");
                    }
                }).show();
            return;
        }
        File apk = pending;
        pending = null;
        install(apk);
    }

    private void install(File apk) {
        busy = true;
        new Thread(() -> {
            try {
                PackageInstaller installer = activity.getPackageManager().getPackageInstaller();
                PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
                params.setAppPackageName(activity.getPackageName());
                params.setSize(apk.length());
                int id = installer.createSession(params);
                try (PackageInstaller.Session session = installer.openSession(id)) {
                    try (InputStream input = new FileInputStream(apk); OutputStream output = session.openWrite("pluckplay.apk", 0, apk.length())) {
                        byte[] buffer = new byte[64 * 1024];
                        for (int count; (count = input.read(buffer)) != -1;) output.write(buffer, 0, count);
                        session.fsync(output);
                    }
                    Intent callback = new Intent(activity, Library.class).setAction(ACTION_INSTALLED);
                    int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                    PendingIntent status = PendingIntent.getActivity(activity, 7, callback, flags);
                    session.commit(status.getIntentSender());
                }
                activity.runOnUiThread(() -> busy = false);
            } catch (IOException | RuntimeException failure) {
                activity.runOnUiThread(() -> {
                    busy = false;
                    toast("Não foi possível iniciar a instalação.");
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
