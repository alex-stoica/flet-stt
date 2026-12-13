package dev.alexstoica.flet_stt;

import android.annotation.TargetApi;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.speech.RecognitionSupport;
import android.speech.RecognitionSupportCallback;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import io.flutter.embedding.engine.plugins.FlutterPlugin;
import io.flutter.plugin.common.MethodChannel;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

public final class OfflineSpeechPlugin implements FlutterPlugin {
    private final Set<Probe> pending = new HashSet<>();
    private MethodChannel channel;

    @Override public void onAttachedToEngine(FlutterPluginBinding binding) {
        Context context = binding.getApplicationContext();
        channel = new MethodChannel(binding.getBinaryMessenger(), "flet_stt/offline");
        channel.setMethodCallHandler((call, reply) -> {
            boolean download = call.method.equals("download");
            if (!download && !call.method.equals("status")) {
                reply.notImplemented();
                return;
            }
            if (Build.VERSION.SDK_INT < 31 || !SpeechRecognizer.isOnDeviceRecognitionAvailable(context)) {
                reply.success("unavailable");
            } else if (Build.VERSION.SDK_INT < 33) {
                reply.success(download ? "unsupported" : "unknown");
            } else {
                String id = call.arguments();
                Locale locale = id == null || id.isEmpty() ? Locale.getDefault()
                    : Locale.forLanguageTag(id.replace('_', '-'));
                new Probe(reply).start(context, locale.toLanguageTag(), download);
            }
        });
    }

    @Override public void onDetachedFromEngine(FlutterPluginBinding binding) {
        channel.setMethodCallHandler(null);
        for (Probe probe : new HashSet<>(pending)) probe.finish("unknown");
    }

    @TargetApi(33)
    private final class Probe {
        private final MethodChannel.Result reply;
        private SpeechRecognizer recognizer;
        private final Handler handler = new Handler(Looper.getMainLooper());
        private final Runnable timeout = () -> finish("unknown");

        Probe(MethodChannel.Result reply) { this.reply = reply; }

        void finish(String status) {
            if (!pending.remove(this)) return;
            handler.removeCallbacks(timeout);
            if (recognizer != null) recognizer.destroy();
            reply.success(status);
        }

        boolean matches(List<String> languages, String tag) {
            for (String id : languages) {
                String candidate = id.replace('_', '-');
                if (candidate.equalsIgnoreCase(tag) ||
                    (!tag.contains("-") && candidate.toLowerCase(Locale.ROOT).startsWith(tag + "-")))
                    return true;
            }
            return false;
        }

        void start(Context context, String tag, boolean download) {
            pending.add(this);
            handler.postDelayed(timeout, 5000);
            Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, tag)
                .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true);
            try {
                recognizer = SpeechRecognizer.createOnDeviceSpeechRecognizer(context);
                recognizer.checkRecognitionSupport(intent, context.getMainExecutor(), new RecognitionSupportCallback() {
                    @Override public void onSupportResult(RecognitionSupport info) {
                        if (!pending.contains(Probe.this)) return;
                        if (matches(info.getInstalledOnDeviceLanguages(), tag)) finish("installed");
                        else if (matches(info.getPendingOnDeviceLanguages(), tag)) finish("pending");
                        else if (matches(info.getSupportedOnDeviceLanguages(), tag)) {
                            if (download) request(intent);
                            else finish("downloadable");
                        } else finish("unavailable");
                    }

                    @Override public void onError(int code) {
                        if (download && code == SpeechRecognizer.ERROR_CANNOT_CHECK_SUPPORT) request(intent);
                        else finish("unknown");
                    }
                });
            } catch (RuntimeException error) {
                finish("unknown");
            }
        }

        void request(Intent intent) {
            if (!pending.contains(this)) return;
            try {
                recognizer.triggerModelDownload(intent);
                handler.post(() -> finish("requested"));
            } catch (RuntimeException error) {
                finish("unknown");
            }
        }
    }
}
