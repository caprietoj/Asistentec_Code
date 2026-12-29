package app.asistentec;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.AlertDialog;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.speech.RecognitionListener;
import android.speech.RecognitionService;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.util.Log;
import android.webkit.JavascriptInterface;
import android.webkit.JsResult;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import androidx.activity.ComponentActivity;
import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.webkit.WebViewAssetLoader;

import com.chaquo.python.Python;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** La ventana de Asistentec: enseña la interfaz, enciende el motor y presta la voz, los avisos y los permisos del teléfono. */
public class MainActivity extends ComponentActivity {
    private static final String HOME = "https://appassets.androidplatform.net/assets/www/index.html";
    private static final String TAG = "Asistentec";
    private static final String[] CHARACTERS = {"robot", "dino", "fox", "panda", "penguin"};

    // El motor vive lo que viva el proceso, aunque la ventana se vuelva a crear.
    private static JSONObject engine;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Map<String, Integer> talking = new HashMap<>();
    private WebView web;
    private boolean opened;
    private SpeechRecognizer ear;
    private int hearing;
    private Runnable tired; // lo que pasa si el reconocedor se queda callado
    private boolean windowOpen;
    private ActivityResultLauncher<Intent> window;
    private TextToSpeech voice;
    private boolean voiceReady;
    private Runnable whenVoiceReady;
    private String character;
    private ActivityResultLauncher<String[]> asking;
    private java.util.function.Consumer<Boolean> afterAsking;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        asking = registerForActivityResult(new ActivityResultContracts.RequestMultiplePermissions(), result -> {
            java.util.function.Consumer<Boolean> next = afterAsking;
            afterAsking = null;
            if (next != null) next.accept(!result.containsValue(false));
        });

        window = registerForActivityResult(new ActivityResultContracts.StartActivityForResult(), result -> {
            windowOpen = false;
            ArrayList<String> found = result.getData() == null ? null : result.getData().getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            boolean good = result.getResultCode() == RESULT_OK && found != null && !found.isEmpty();
            if (good) remember(WINDOW);
            int code = result.getResultCode();
            heard(hearing, good ? found.get(0) : "", good || code == RESULT_CANCELED ? "" : code == RecognizerIntent.RESULT_NO_MATCH || code == RESULT_OK ? "silence" : code == RecognizerIntent.RESULT_NETWORK_ERROR ? "network" : "deaf");
        });

        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(16, 26, 61));
        android.widget.FrameLayout frame = new android.widget.FrameLayout(this);
        frame.setBackgroundColor(Color.rgb(16, 26, 61));
        frame.addView(web);
        setContentView(frame);
        // Desde el principio y en todas las versiones, la app ocupa la pantalla entera y se aparta sola de las barras.
        androidx.core.view.WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        // Con el teclado abierto o una muesca, la interfaz se queda en la parte libre.
        ViewCompat.setOnApplyWindowInsetsListener(frame, (view, insets) -> {
            Insets free = insets.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout() | WindowInsetsCompat.Type.ime());
            view.setPadding(free.left, free.top, free.right, free.bottom);
            view.post(this::open);
            return WindowInsetsCompat.CONSUMED;
        });
        main.postDelayed(this::open, 1500); // por si algún teléfono no avisa del hueco libre

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        WebViewAssetLoader files = new WebViewAssetLoader.Builder().addPathHandler("/assets/", new WebViewAssetLoader.AssetsPathHandler(this)).build();
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return files.shouldInterceptRequest(request.getUrl());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                openLink(request.getUrl().toString());
                return true; // la ventana nunca sale de la app
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onJsConfirm(WebView view, String url, String message, JsResult result) {
                new AlertDialog.Builder(MainActivity.this).setMessage(message)
                    .setPositiveButton("Sí", (d, w) -> result.confirm())
                    .setNegativeButton("No", (d, w) -> result.cancel())
                    .setOnCancelListener(d -> result.cancel()).show();
                return true;
            }

            @Override
            public void onPermissionRequest(PermissionRequest request) {
                List<String> needed = new ArrayList<>();
                for (String what : request.getResources()) {
                    if (what.equals(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) needed.add(Manifest.permission.RECORD_AUDIO);
                    else if (what.equals(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) needed.add(Manifest.permission.CAMERA);
                    else {
                        request.deny();
                        return;
                    }
                }
                withPermission(needed, yes -> {
                    if (yes) request.grant(request.getResources());
                    else request.deny();
                });
            }
        });
        web.addJavascriptInterface(new Phone(), "Phone");

        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                web.evaluateJavascript("!!window.phoneBack && window.phoneBack()", handled -> {
                    if (!"true".equals(handled)) moveTaskToBack(true);
                });
            }
        });
    }

    /** Carga la interfaz una sola vez, cuando ya se sabe cuánto sitio hay: así nace con su tamaño bueno. */
    private void open() {
        if (opened || isDestroyed()) return;
        opened = true;
        web.loadUrl(HOME);
    }

    private void withPermission(List<String> needed, java.util.function.Consumer<Boolean> next) {
        needed.removeIf(p -> checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED);
        if (needed.isEmpty()) next.accept(true);
        else if (afterAsking != null) next.accept(false); // ya hay una pregunta en pantalla
        else {
            afterAsking = next;
            asking.launch(needed.toArray(new String[0]));
        }
    }

    private void openLink(String url) {
        if (!url.startsWith("https://") || url.startsWith("https://appassets.androidplatform.net")) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (android.content.ActivityNotFoundException e) {
            Log.w(TAG, "No hay navegador");
        }
    }

    private void openSettings() {
        startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", getPackageName(), null)));
    }

    private void reply(int id, Object value) {
        String text = value == null ? "null" : value instanceof String ? JSONObject.quote((String) value) : value.toString();
        main.post(() -> web.evaluateJavascript("window.phoneReply(" + id + "," + text + ")", null));
    }

    private static JSONObject json(Object... pairs) {
        try {
            JSONObject o = new JSONObject();
            for (int i = 0; i < pairs.length; i += 2) o.put((String) pairs[i], pairs[i + 1]);
            return o;
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    // --- Lo que puede pedir la interfaz. Llega en un hilo aparte. ---

    private class Phone {
        @JavascriptInterface
        public void call(int id, String name, String args) {
            try {
                JSONArray a = new JSONArray(args);
                switch (name) {
                    case "backend": startEngine(id); break;
                    case "openLink": { String url = a.getString(0); main.post(() -> openLink(url)); reply(id, null); break; }
                    case "settings": character = a.getJSONObject(0).getString("character"); reply(id, null); break;
                    case "schedule": schedule(a.getJSONArray(0)); reply(id, null); break;
                    case "hear": { String language = a.getString(0); boolean follow = a.getBoolean(1); main.post(() -> hear(id, language, follow)); break; }
                    case "unhear": main.post(MainActivity.this::unhear); reply(id, null); break;
                    case "say": { String text = a.getString(0), language = a.getString(1); main.post(() -> say(id, text, language)); break; }
                    case "unsay": main.post(() -> { if (voice != null) voice.stop(); }); reply(id, null); break;
                    case "hold": { String why = a.getString(0); boolean on = a.getBoolean(1); main.post(() -> Awake.hold(MainActivity.this, why, on)); reply(id, null); break; }
                    case "openSettings": main.post(MainActivity.this::openSettings); reply(id, null); break;
                    default: reply(id, null);
                }
            } catch (JSONException e) {
                Log.e(TAG, "Petición no válida: " + name, e);
                reply(id, null);
            }
        }
    }

    private void startEngine(int id) {
        new Thread(() -> {
            synchronized (MainActivity.class) {
                if (engine == null) {
                    try {
                        byte[] raw = new byte[32];
                        new SecureRandom().nextBytes(raw);
                        StringBuilder token = new StringBuilder();
                        for (byte b : raw) token.append(String.format("%02x", b));
                        File data = new File(getFilesDir(), "asistentec"), documents = new File(getFilesDir(), "Asistentec-archivos");
                        int port = Python.getInstance().getModule("asistentec_android").callAttr("start", token.toString(), data.getPath(), documents.getPath()).toInt();
                        engine = json("port", port, "token", token.toString());
                    } catch (RuntimeException e) {
                        Log.e(TAG, "El motor no arrancó", e);
                        reply(id, json("error", "El motor interno no pudo arrancar en este teléfono."));
                        return;
                    }
                }
                reply(id, engine);
            }
        }).start();
    }

    private void schedule(JSONArray list) throws JSONException {
        Reminders.schedule(this, list.toString());
        if (list.length() > 0 && Build.VERSION.SDK_INT >= 33) {
            main.post(() -> withPermission(new ArrayList<>(List.of(Manifest.permission.POST_NOTIFICATIONS)), yes -> { }));
        }
    }

    // --- Voz del teléfono ---

    private static Locale locale(String language) {
        return language.equals("es") ? new Locale("es", Locale.getDefault().getLanguage().equals("es") ? Locale.getDefault().getCountry() : "ES")
                : language.equals("hi") ? new Locale("hi", "IN") : Locale.US;
    }

    // Cada teléfono trae sus reconocedores de voz y no todos funcionan: se prueban por orden y se recuerda el que contesta.
    private static final String USUAL = "", INSIDE = "device", WINDOW = "window", GOOGLE = "com.google.android.googlequicksearchbox";
    private static final Set<String> mute = new HashSet<>(); // los que solo dan silencio
    private static int silences;

    private List<String> ears() {
        List<String> all = new ArrayList<>(List.of(USUAL));
        for (ResolveInfo found : getPackageManager().queryIntentServices(new Intent(RecognitionService.SERVICE_INTERFACE), 0)) {
            String name = new ComponentName(found.serviceInfo.packageName, found.serviceInfo.name).flattenToString();
            if (name.startsWith(GOOGLE)) all.add(1, name);
            else all.add(name);
        }
        if (Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(this)) all.add(INSIDE);
        if (new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).resolveActivity(getPackageManager()) != null) all.add(WINDOW);
        String known = getSharedPreferences("oido", MODE_PRIVATE).getString("bueno", null);
        if (known != null && all.remove(known)) all.add(0, known);
        all.removeAll(mute);
        return all;
    }

    private void remember(String which) {
        mute.clear();
        silences = 0;
        getSharedPreferences("oido", MODE_PRIVATE).edit().putString("bueno", which).apply();
    }

    private void hear(int id, String language, boolean follow) {
        unhear();
        hearing = id;
        withPermission(new ArrayList<>(List.of(Manifest.permission.RECORD_AUDIO)), yes -> {
            if (hearing != id) return;
            if (yes) listen(id, language, follow, ears(), 0, false);
            else heard(id, "", "permission");
        });
    }

    /** Prueba el primero de la lista y, si falla, el siguiente. «variant» es la forma de nombrar el idioma. */
    private void listen(int id, String language, boolean follow, List<String> left, int variant, boolean offline) {
        if (hearing != id) return;
        closeEar();
        if (left.isEmpty()) {
            heard(id, "", offline ? "network" : "deaf");
            return;
        }
        String which = left.get(0);
        List<String> rest = left.subList(1, left.size());
        Intent order = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        // «es-CO» no existe en todos los reconocedores; «es-ES» casi siempre. Lo último es el idioma del propio teléfono.
        String tag = variant == 0 ? locale(language).toLanguageTag() : variant == 1 ? Map.of("es", "es-ES", "hi", "hi-IN").getOrDefault(language, "en-US") : "";
        if (!tag.isEmpty()) order.putExtra(RecognizerIntent.EXTRA_LANGUAGE, tag);
        if (which.equals(WINDOW)) {
            if (follow) { // no se abre una ventana sin que la persona la pida
                heard(id, "", "");
                return;
            }
            try {
                windowOpen = true;
                window.launch(order);
            } catch (android.content.ActivityNotFoundException e) {
                windowOpen = false;
                listen(id, language, follow, rest, 0, offline);
            }
            return;
        }
        RecognitionListener listener = new RecognitionListener() {
            private boolean over, ready, voice;

            private boolean end() {
                if (over || hearing != id) return false;
                over = true;
                return true;
            }

            private void next(String why, boolean noNetwork) {
                if (!end()) return;
                Log.w(TAG, "El reconocedor «" + which + "» no sirve: " + why);
                main.post(() -> listen(id, language, follow, rest, 0, offline || noNetwork));
            }

            private void silence() {
                if (!end()) return;
                if (!follow && !voice && ++silences >= 2) { // dos veces seguidas sin notar ni un ruido: la próxima, otro
                    silences = 0;
                    mute.add(which);
                }
                heard(id, "", "silence");
            }

            private void patience(int ms, Runnable then) {
                if (tired != null) main.removeCallbacks(tired);
                tired = then;
                main.postDelayed(then, ms);
            }

            RecognitionListener start() {
                patience(3500, () -> next("no contesta", false));
                return this;
            }

            @Override public void onReadyForSpeech(Bundle b) {
                ready = true;
                patience(40000, this::silence);
            }
            @Override public void onBeginningOfSpeech() { voice = true; }
            @Override public void onResults(Bundle results) {
                ArrayList<String> found = results == null ? null : results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                if (found == null || found.isEmpty() || found.get(0).isBlank()) {
                    silence();
                    return;
                }
                if (!end()) return;
                remember(which);
                heard(id, found.get(0), "");
            }
            @Override public void onError(int error) {
                if (error == 12 || error == 13) { // ese idioma, con ese nombre, no lo tiene
                    boolean same = Locale.getDefault().getLanguage().equals(language);
                    if (variant < (same ? 2 : 1)) {
                        if (end()) main.post(() -> listen(id, language, follow, left, variant + 1, offline));
                    } else next("no tiene el idioma", false);
                } else if (ready && (error == SpeechRecognizer.ERROR_NO_MATCH || error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT)) silence();
                else next("error " + error, error == SpeechRecognizer.ERROR_NETWORK || error == SpeechRecognizer.ERROR_NETWORK_TIMEOUT);
            }
            @Override public void onRmsChanged(float db) {
                if (hearing == id) web.evaluateJavascript("window.phoneLevel(" + Math.max(0, Math.min(1, (db + 2) / 12)) + ")", null);
            }
            @Override public void onBufferReceived(byte[] b) { }
            @Override public void onEndOfSpeech() { }
            @Override public void onPartialResults(Bundle b) { }
            @Override public void onEvent(int type, Bundle b) { }
        }.start();
        try {
            ear = which.equals(USUAL) ? SpeechRecognizer.createSpeechRecognizer(this)
                    : which.equals(INSIDE) && Build.VERSION.SDK_INT >= 31 ? SpeechRecognizer.createOnDeviceSpeechRecognizer(this)
                    : SpeechRecognizer.createSpeechRecognizer(this, ComponentName.unflattenFromString(which));
            ear.setRecognitionListener(listener);
            ear.startListening(order);
        } catch (RuntimeException e) { // algunos fabricantes lo tienen roto
            listener.onError(SpeechRecognizer.ERROR_CLIENT);
        }
    }

    private void closeEar() {
        if (tired != null) main.removeCallbacks(tired);
        tired = null;
        if (ear != null) ear.destroy();
        ear = null;
    }

    private void heard(int id, String text, String error) {
        if (id == 0 || hearing != id) return;
        hearing = 0;
        closeEar();
        web.evaluateJavascript("window.phoneLevel(0)", null);
        reply(id, json("text", text, "error", error));
    }

    private void unhear() {
        if (hearing != 0) heard(hearing, "", "");
    }

    private void say(int id, String text, String language) {
        Runnable speak = () -> {
            if (!voiceReady || voice.setLanguage(locale(language)) < TextToSpeech.LANG_AVAILABLE) {
                reply(id, false);
                return;
            }
            String key = String.valueOf(id);
            talking.put(key, id);
            int limit = TextToSpeech.getMaxSpeechInputLength() - 1;
            if (voice.speak(text.length() > limit ? text.substring(0, limit) : text, TextToSpeech.QUEUE_FLUSH, null, key) != TextToSpeech.SUCCESS) said(key, false);
        };
        if (voice != null) {
            if (whenVoiceReady != null) reply(id, false);
            else speak.run();
            return;
        }
        whenVoiceReady = speak;
        voice = new TextToSpeech(this, status -> main.post(() -> {
            voiceReady = status == TextToSpeech.SUCCESS;
            whenVoiceReady = null;
            speak.run();
        }));
        voice.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String key) { }
            @Override public void onDone(String key) { main.post(() -> said(key, true)); }
            @Override public void onError(String key) { main.post(() -> said(key, false)); }
            @Override public void onStop(String key, boolean interrupted) { main.post(() -> said(key, true)); }
        });
    }

    private void said(String key, boolean ok) {
        Integer id = talking.remove(key);
        if (id != null) reply(id, ok);
    }

    // --- El icono del inicio es el personaje elegido ---

    private void dress() {
        if (character == null || !List.of(CHARACTERS).contains(character)) return;
        PackageManager manager = getPackageManager();
        // Primero se enciende el nuevo, para que la app nunca se quede sin icono.
        List<String> order = new ArrayList<>(List.of(CHARACTERS));
        order.remove(character);
        order.add(0, character);
        for (String who : order) {
            ComponentName alias = new ComponentName(this, "app.asistentec.icon." + who);
            int wanted = who.equals(character) ? PackageManager.COMPONENT_ENABLED_STATE_ENABLED : PackageManager.COMPONENT_ENABLED_STATE_DISABLED;
            int now = manager.getComponentEnabledSetting(alias);
            boolean same = now == wanted || (now == PackageManager.COMPONENT_ENABLED_STATE_DEFAULT && who.equals("robot") == who.equals(character));
            if (!same) manager.setComponentEnabledSetting(alias, wanted, PackageManager.DONT_KILL_APP);
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (!windowOpen) unhear(); // con la app fuera de la vista no se escucha a nadie
        dress(); // al salir: cambiar el icono con la app delante la cerraría en algunos teléfonos
    }

    @Override
    protected void onDestroy() {
        closeEar();
        if (voice != null) voice.shutdown();
        web.destroy();
        super.onDestroy();
    }
}
