package studio.pluckten.pluckplay;

import android.app.Activity;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.MediaController;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.VideoView;
import java.util.HashMap;
import java.util.Map;

public final class Player extends Activity {
    static final String EXTRA_MEDIA = "media", EXTRA_TITLE = "title", EXTRA_URL = "url", EXTRA_AGENT = "agent",
        EXTRA_REFERRER = "referrer", EXTRA_LIVE = "live", EXTRA_POSITION = "position";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private VideoView video;
    private ProgressBar loading;
    private TextView notice;
    private MediaController controls;
    private int position;
    private long media;
    private boolean live, prepared;

    private final Runnable saver = new Runnable() {
        @Override public void run() {
            save();
            handler.postDelayed(this, 15_000);
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        String url = getIntent().getStringExtra(EXTRA_URL);
        String name = getIntent().getStringExtra(EXTRA_TITLE);
        media = getIntent().getLongExtra(EXTRA_MEDIA, 0);
        live = getIntent().getBooleanExtra(EXTRA_LIVE, false);
        position = state != null ? state.getInt("position", 0) : (int) getIntent().getLongExtra(EXTRA_POSITION, 0);

        FrameLayout surface = new FrameLayout(this);
        surface.setBackgroundColor(Color.BLACK);
        video = new VideoView(this);
        surface.addView(video, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        loading = new ProgressBar(this);
        surface.addView(loading, new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER));
        notice = new TextView(this);
        notice.setTextColor(Color.WHITE);
        notice.setTextSize(16);
        notice.setGravity(Gravity.CENTER);
        notice.setPadding(dp(24), 0, dp(24), 0);
        notice.setVisibility(View.GONE);
        surface.addView(notice, new FrameLayout.LayoutParams(-1, -2, Gravity.CENTER));
        LinearLayout heading = new LinearLayout(this);
        heading.setGravity(Gravity.CENTER_VERTICAL);
        heading.setBackgroundColor(0xdd17131f);
        heading.setPadding(dp(8), dp(4), dp(12), dp(4));
        Button back = new Button(this);
        back.setText("Voltar");
        back.setOnClickListener(view -> finish());
        heading.addView(back);
        TextView title = new TextView(this);
        title.setText(name == null || name.isEmpty() ? "Vídeo de demonstração" : name);
        title.setTextColor(Color.WHITE);
        title.setTextSize(18);
        title.setSingleLine(true);
        title.setPadding(dp(10), 0, 0, 0);
        heading.addView(title);
        surface.addView(heading, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));
        surface.setOnClickListener(view -> heading.setVisibility(heading.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE));
        setContentView(surface);

        controls = new MediaController(this);
        controls.setAnchorView(video);
        video.setMediaController(controls);
        if (url == null || url.isEmpty()) video.setVideoURI(Uri.parse("android.resource://" + getPackageName() + "/" + R.raw.demo));
        else {
            Map<String, String> headers = new HashMap<>();
            String agent = getIntent().getStringExtra(EXTRA_AGENT), referrer = getIntent().getStringExtra(EXTRA_REFERRER);
            headers.put("User-Agent", agent == null || agent.isEmpty() ? "PluckPlay-Android" : agent);
            if (referrer != null && !referrer.isEmpty()) headers.put("Referer", referrer);
            video.setVideoURI(Uri.parse(url), headers);
        }
        video.setOnPreparedListener(player -> {
            prepared = true;
            loading.setVisibility(View.GONE);
            player.setOnInfoListener((source, what, extra) -> {
                if (what == android.media.MediaPlayer.MEDIA_INFO_BUFFERING_START) loading.setVisibility(View.VISIBLE);
                else if (what == android.media.MediaPlayer.MEDIA_INFO_BUFFERING_END) loading.setVisibility(View.GONE);
                return false;
            });
            if (position > 0 && !live) video.seekTo(position);
            video.start();
            handler.postDelayed(() -> heading.setVisibility(View.GONE), 4000);
        });
        video.setOnErrorListener((player, what, extra) -> {
            loading.setVisibility(View.GONE);
            heading.setVisibility(View.VISIBLE);
            notice.setText("Não foi possível reproduzir este vídeo.\nO link pode estar fora do ar ou usar um formato que o player do aparelho não suporta.");
            notice.setVisibility(View.VISIBLE);
            return true;
        });
        video.setOnCompletionListener(player -> {
            save();
            controls.show(0);
        });
        immersive();
        video.requestFocus();
    }

    private void immersive() {
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
    }

    private void save() {
        if (video == null || !prepared || live || media <= 0) return;
        int duration = video.getDuration(), current = video.getCurrentPosition();
        if (duration <= 0) return;
        if (current > 0) position = current;
        LocalLibrary library = LocalLibrary.get(this);
        long at = position, total = duration;
        new Thread(() -> library.saveProgress(media, at, total), "PluckPlay progress").start();
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override protected void onResume() {
        super.onResume();
        immersive();
        handler.postDelayed(saver, 15_000);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putInt("position", position);
    }

    @Override protected void onPause() {
        handler.removeCallbacks(saver);
        if (video != null) {
            save();
            if (prepared && video.getCurrentPosition() > 0) position = video.getCurrentPosition();
            video.pause();
        }
        super.onPause();
    }

    @Override protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        if (video != null) video.stopPlayback();
        super.onDestroy();
    }
}
