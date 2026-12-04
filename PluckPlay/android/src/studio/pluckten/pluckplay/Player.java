package studio.pluckten.pluckplay;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.PorterDuff;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.media.MediaPlayer;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.VideoView;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

public final class Player extends Activity {
    static final String EXTRA_MEDIA = "media", EXTRA_TITLE = "title", EXTRA_URL = "url", EXTRA_AGENT = "agent",
        EXTRA_REFERRER = "referrer", EXTRA_LIVE = "live", EXTRA_POSITION = "position";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private VideoView video;
    private ProgressBar loading;
    private TextView notice, elapsedView, remainingView;
    private View hud;
    private SeekBar seekBar;
    private Button playPauseButton;
    private int position;
    private long media;
    private boolean live, prepared, scrubbing;

    private final Runnable hideHud = () -> {
        if (hud != null && prepared && video != null && video.isPlaying()) {
            hud.animate().alpha(0f).setDuration(240).withEndAction(() -> {
                if (hud != null && hud.getAlpha() == 0f) hud.setVisibility(View.GONE);
            }).start();
        }
    };

    private final Runnable ticker = new Runnable() {
        @Override public void run() {
            updateTimeline();
            handler.postDelayed(this, 500);
        }
    };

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
        loading.getIndeterminateDrawable().setColorFilter(0xFFB897FF, PorterDuff.Mode.SRC_IN);
        surface.addView(loading, new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER));

        notice = new TextView(this);
        notice.setTextColor(Color.WHITE);
        notice.setTextSize(16);
        notice.setGravity(Gravity.CENTER);
        notice.setPadding(dp(28), dp(18), dp(28), dp(18));
        notice.setBackground(pill(0xCC13111C, 0x30FFFFFF, dp(16)));
        notice.setVisibility(View.GONE);
        FrameLayout.LayoutParams noticeParams = new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER);
        noticeParams.setMargins(dp(24), 0, dp(24), 0);
        surface.addView(notice, noticeParams);

        hud = buildHud(name);
        surface.addView(hud, new FrameLayout.LayoutParams(-1, -1));

        surface.setOnClickListener(view -> toggleHud());
        setContentView(surface);

        if (url == null || url.isEmpty()) {
            video.setVideoURI(Uri.parse("android.resource://" + getPackageName() + "/" + R.raw.demo));
        } else {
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
                if (what == MediaPlayer.MEDIA_INFO_BUFFERING_START) loading.setVisibility(View.VISIBLE);
                else if (what == MediaPlayer.MEDIA_INFO_BUFFERING_END) loading.setVisibility(View.GONE);
                return false;
            });
            if (position > 0 && !live) video.seekTo(position);
            video.start();
            updatePlayButton();
            updateTimeline();
            scheduleHide();
        });

        video.setOnErrorListener((player, what, extra) -> {
            loading.setVisibility(View.GONE);
            showHud(false);
            notice.setText("Não foi possível reproduzir este vídeo.\nO link pode estar fora do ar ou usar um formato incompatível.");
            notice.setVisibility(View.VISIBLE);
            return true;
        });

        video.setOnCompletionListener(player -> {
            save();
            updatePlayButton();
            showHud(false);
        });

        immersive();
    }

    private View buildHud(String name) {
        FrameLayout overlay = new FrameLayout(this);

        LinearLayout topBar = new LinearLayout(this);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);
        topBar.setPadding(dp(20), dp(16), dp(20), dp(24));
        topBar.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{0xD909090B, 0x0009090B}));

        Button back = new Button(this);
        back.setText("←  Voltar");
        back.setAllCaps(false);
        back.setTextColor(Color.WHITE);
        back.setTextSize(14);
        back.setTypeface(Typeface.DEFAULT_BOLD);
        back.setPadding(dp(16), 0, dp(16), 0);
        back.setBackground(focusablePill(0x38FFFFFF, 0x60B897FF, 0x22FFFFFF, dp(99)));
        back.setOnClickListener(v -> finish());
        topBar.addView(back, new LinearLayout.LayoutParams(-2, dp(38)));

        TextView title = new TextView(this);
        title.setText(name == null || name.isEmpty() ? "Vídeo de demonstração" : name);
        title.setTextColor(Color.WHITE);
        title.setTextSize(18);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setSingleLine(true);
        title.setEllipsize(TextUtils.TruncateAt.END);
        title.setPadding(dp(16), 0, dp(12), 0);
        LinearLayout.LayoutParams titleParams = new LinearLayout.LayoutParams(0, -2, 1f);
        topBar.addView(title, titleParams);

        if (live) {
            TextView badge = new TextView(this);
            badge.setText("AO VIVO");
            badge.setTextColor(Color.WHITE);
            badge.setTextSize(11);
            badge.setTypeface(Typeface.DEFAULT_BOLD);
            badge.setPadding(dp(10), dp(4), dp(10), dp(4));
            badge.setBackground(pill(0xFF7C3AED, 0x40FFFFFF, dp(99)));
            topBar.addView(badge);
        }

        overlay.addView(topBar, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));

        FrameLayout bottomWrap = new FrameLayout(this);
        bottomWrap.setPadding(dp(20), dp(20), dp(20), dp(20));
        bottomWrap.setBackground(new GradientDrawable(GradientDrawable.Orientation.BOTTOM_TOP, new int[]{0xE009090B, 0x0009090B}));

        LinearLayout glass = new LinearLayout(this);
        glass.setOrientation(LinearLayout.VERTICAL);
        glass.setPadding(dp(20), dp(14), dp(20), dp(14));
        glass.setBackground(pill(0xCC14111D, 0x26FFFFFF, dp(18)));

        if (!live) {
            LinearLayout timeline = new LinearLayout(this);
            timeline.setOrientation(LinearLayout.HORIZONTAL);
            timeline.setGravity(Gravity.CENTER_VERTICAL);

            elapsedView = timeLabel("0:00");
            remainingView = timeLabel("-0:00");

            seekBar = new SeekBar(this);
            seekBar.setFocusable(true);
            seekBar.setFocusableInTouchMode(false);
            seekBar.setPadding(dp(8), dp(8), dp(8), dp(8));
            seekBar.setBackground(focusablePill(0x00000000, 0x33B897FF, 0x00000000, dp(10)));
            seekBar.getProgressDrawable().setColorFilter(0xFFB897FF, PorterDuff.Mode.SRC_IN);
            seekBar.getThumb().setColorFilter(Color.WHITE, PorterDuff.Mode.SRC_IN);
            seekBar.setOnFocusChangeListener((v, hasFocus) -> {
                seekBar.getThumb().setColorFilter(hasFocus ? 0xFFB897FF : Color.WHITE, PorterDuff.Mode.SRC_IN);
            });
            seekBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
                @Override public void onProgressChanged(SeekBar bar, int value, boolean fromUser) {
                    if (fromUser && prepared) updateLabels(value, video.getDuration());
                }
                @Override public void onStartTrackingTouch(SeekBar bar) {
                    scrubbing = true;
                    handler.removeCallbacks(hideHud);
                }
                @Override public void onStopTrackingTouch(SeekBar bar) {
                    scrubbing = false;
                    if (prepared) {
                        video.seekTo(bar.getProgress());
                        position = bar.getProgress();
                    }
                    scheduleHide();
                }
            });

            timeline.addView(elapsedView);
            LinearLayout.LayoutParams barParams = new LinearLayout.LayoutParams(0, -2, 1f);
            barParams.setMargins(dp(10), 0, dp(10), 0);
            timeline.addView(seekBar, barParams);
            timeline.addView(remainingView);
            glass.addView(timeline);
        }

        LinearLayout transport = new LinearLayout(this);
        transport.setOrientation(LinearLayout.HORIZONTAL);
        transport.setGravity(Gravity.CENTER);
        transport.setPadding(0, live ? 0 : dp(8), 0, 0);

        if (!live) {
            Button rew = transportButton("↺ 10s", false);
            rew.setOnClickListener(v -> { seekBy(-10_000); scheduleHide(); });
            transport.addView(rew, buttonMargin(dp(44), dp(14)));
        }

        playPauseButton = transportButton("❚❚", true);
        playPauseButton.setOnClickListener(v -> togglePlayPause());
        transport.addView(playPauseButton, buttonMargin(dp(52), dp(14)));

        if (!live) {
            Button fwd = transportButton("↻ 10s", false);
            fwd.setOnClickListener(v -> { seekBy(10_000); scheduleHide(); });
            transport.addView(fwd, buttonMargin(dp(44), 0));
        }

        glass.addView(transport);

        FrameLayout.LayoutParams glassParams = new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        bottomWrap.addView(glass, glassParams);
        overlay.addView(bottomWrap, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM));

        return overlay;
    }

    private TextView timeLabel(String initial) {
        TextView view = new TextView(this);
        view.setText(initial);
        view.setTextColor(0xFFD6D0E0);
        view.setTextSize(12);
        view.setTypeface(Typeface.MONOSPACE);
        return view;
    }

    private Button transportButton(String label, boolean primary) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextColor(primary ? 0xFF09090B : Color.WHITE);
        button.setTextSize(primary ? 17 : 13);
        button.setTypeface(Typeface.DEFAULT_BOLD);
        button.setPadding(dp(14), 0, dp(14), 0);
        button.setBackground(primary
            ? focusablePill(0xFFFFFFFF, 0xFFD9C7FF, 0x00000000, dp(99))
            : focusablePill(0x22FFFFFF, 0x55B897FF, 0x20FFFFFF, dp(99)));
        return button;
    }

    private LinearLayout.LayoutParams buttonMargin(int size, int rightDp) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, size);
        params.setMargins(0, 0, rightDp, 0);
        return params;
    }

    private static GradientDrawable pill(int fill, int stroke, int radiusPx) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(fill);
        drawable.setCornerRadius(radiusPx);
        if (stroke != 0) drawable.setStroke(2, stroke);
        return drawable;
    }

    private static StateListDrawable focusablePill(int normal, int focused, int stroke, int radiusPx) {
        StateListDrawable states = new StateListDrawable();
        states.addState(new int[]{android.R.attr.state_focused}, pill(focused, 0xFFFFFFFF, radiusPx));
        states.addState(new int[]{android.R.attr.state_pressed}, pill(focused, stroke, radiusPx));
        states.addState(new int[]{}, pill(normal, stroke, radiusPx));
        return states;
    }

    private void toggleHud() {
        if (hud == null) return;
        if (hud.getVisibility() == View.VISIBLE) {
            handler.removeCallbacks(hideHud);
            hud.animate().alpha(0f).setDuration(200).withEndAction(() -> hud.setVisibility(View.GONE)).start();
        } else {
            showHud(true);
        }
    }

    private void showHud(boolean autoHide) {
        if (hud == null) return;
        handler.removeCallbacks(hideHud);
        hud.animate().cancel();
        if (hud.getVisibility() != View.VISIBLE) {
            hud.setAlpha(0f);
            hud.setVisibility(View.VISIBLE);
        }
        hud.animate().alpha(1f).setDuration(180).start();
        if (autoHide) scheduleHide();
    }

    private void scheduleHide() {
        handler.removeCallbacks(hideHud);
        if (prepared && video != null && video.isPlaying()) handler.postDelayed(hideHud, 4000);
    }

    private void togglePlayPause() {
        if (!prepared || video == null) return;
        if (video.isPlaying()) {
            video.pause();
            save();
            showHud(false);
        } else {
            video.start();
            scheduleHide();
        }
        updatePlayButton();
    }

    private void seekBy(int deltaMs) {
        if (!prepared || live || video == null) return;
        int duration = video.getDuration();
        if (duration <= 0) return;
        int target = Math.max(0, Math.min(duration, video.getCurrentPosition() + deltaMs));
        video.seekTo(target);
        position = target;
        updateTimeline();
    }

    private void updatePlayButton() {
        if (playPauseButton != null && video != null) {
            playPauseButton.setText(video.isPlaying() ? "❚❚" : "▶");
        }
    }

    private void updateTimeline() {
        if (!prepared || live || scrubbing || video == null) return;
        int duration = video.getDuration();
        int current = video.getCurrentPosition();
        if (duration <= 0) return;
        if (current > 0) position = current;
        if (seekBar != null) {
            seekBar.setMax(duration);
            seekBar.setProgress(current);
        }
        updateLabels(current, duration);
    }

    private void updateLabels(int current, int duration) {
        if (elapsedView != null) elapsedView.setText(formatTime(current));
        if (remainingView != null) remainingView.setText("-" + formatTime(Math.max(0, duration - current)));
    }

    private static String formatTime(int ms) {
        int total = Math.max(0, ms / 1000);
        int hours = total / 3600, minutes = (total % 3600) / 60, seconds = total % 60;
        if (hours > 0) return String.format(Locale.ROOT, "%d:%02d:%02d", hours, minutes, seconds);
        return String.format(Locale.ROOT, "%d:%02d", minutes, seconds);
    }

    @Override public boolean dispatchKeyEvent(KeyEvent event) {
        if (event.getAction() == KeyEvent.ACTION_DOWN) {
            int code = event.getKeyCode();
            if (code == KeyEvent.KEYCODE_SPACE || code == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE) {
                togglePlayPause();
                return true;
            }
            if (code == KeyEvent.KEYCODE_MEDIA_PLAY && video != null && prepared && !video.isPlaying()) {
                togglePlayPause();
                return true;
            }
            if (code == KeyEvent.KEYCODE_MEDIA_PAUSE && video != null && prepared && video.isPlaying()) {
                togglePlayPause();
                return true;
            }
            if (code == KeyEvent.KEYCODE_MEDIA_REWIND) {
                showHud(true);
                seekBy(-10_000);
                return true;
            }
            if (code == KeyEvent.KEYCODE_MEDIA_FAST_FORWARD) {
                showHud(true);
                seekBy(10_000);
                return true;
            }
            if (hud != null && hud.getVisibility() != View.VISIBLE) {
                if (code == KeyEvent.KEYCODE_DPAD_LEFT && !live) {
                    showHud(true);
                    seekBy(-10_000);
                    return true;
                }
                if (code == KeyEvent.KEYCODE_DPAD_RIGHT && !live) {
                    showHud(true);
                    seekBy(10_000);
                    return true;
                }
                if (code == KeyEvent.KEYCODE_DPAD_CENTER || code == KeyEvent.KEYCODE_ENTER) {
                    togglePlayPause();
                    return true;
                }
                if (code != KeyEvent.KEYCODE_BACK) {
                    showHud(true);
                    if (playPauseButton != null) playPauseButton.requestFocus();
                    return true;
                }
            } else if (code != KeyEvent.KEYCODE_BACK) {
                if (!live && seekBar != null && seekBar.hasFocus()) {
                    if (code == KeyEvent.KEYCODE_DPAD_LEFT) {
                        seekBy(-15_000);
                        scheduleHide();
                        return true;
                    }
                    if (code == KeyEvent.KEYCODE_DPAD_RIGHT) {
                        seekBy(15_000);
                        scheduleHide();
                        return true;
                    }
                    if (code == KeyEvent.KEYCODE_DPAD_CENTER || code == KeyEvent.KEYCODE_ENTER) {
                        togglePlayPause();
                        return true;
                    }
                }
                scheduleHide();
            }
        }
        return super.dispatchKeyEvent(event);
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

    private boolean wasPlaying;

    @Override protected void onResume() {
        super.onResume();
        immersive();
        if (video != null && prepared && wasPlaying && !video.isPlaying()) {
            video.start();
            updatePlayButton();
        }
        handler.postDelayed(ticker, 500);
        handler.postDelayed(saver, 15_000);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putInt("position", position);
    }

    @Override protected void onPause() {
        handler.removeCallbacks(ticker);
        handler.removeCallbacks(saver);
        handler.removeCallbacks(hideHud);
        if (video != null) {
            wasPlaying = prepared && video.isPlaying();
            if (prepared && video.getCurrentPosition() > 0) position = video.getCurrentPosition();
            save();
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
