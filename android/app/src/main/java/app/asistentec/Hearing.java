package app.asistentec;

import com.k2fsa.sherpa.onnx.OfflineModelConfig;
import com.k2fsa.sherpa.onnx.OfflineNemoEncDecCtcModelConfig;
import com.k2fsa.sherpa.onnx.OfflineRecognizer;
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig;
import com.k2fsa.sherpa.onnx.OfflineStream;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** El oído propio: pasa voz a texto dentro del teléfono. Lo llama el motor (providers/local.py), de una en una. */
public class Hearing {
    private static OfflineRecognizer engine;
    private static String loaded = "";

    /** «folder» tiene model.int8.onnx y tokens.txt; «wav» es mono de 16 bits. */
    public static synchronized String transcribe(String folder, byte[] wav) {
        ByteBuffer in = ByteBuffer.wrap(wav).order(ByteOrder.LITTLE_ENDIAN);
        int rate = in.getInt(24), at = 12;
        while (in.getInt(at) != 0x61746164) at += 8 + in.getInt(at + 4); // hasta el trozo «data»
        float[] samples = new float[Math.min(in.getInt(at + 4), wav.length - at - 8) / 2];
        in.position(at + 8);
        for (int i = 0; i < samples.length; i++) samples[i] = in.getShort() / 32768f;

        if (!folder.equals(loaded)) {
            OfflineNemoEncDecCtcModelConfig nemo = new OfflineNemoEncDecCtcModelConfig();
            nemo.setModel(folder + "/model.int8.onnx");
            OfflineModelConfig model = new OfflineModelConfig();
            model.setNemo(nemo);
            model.setTokens(folder + "/tokens.txt");
            model.setNumThreads(Math.max(1, Math.min(4, Runtime.getRuntime().availableProcessors() / 2)));
            OfflineRecognizerConfig config = new OfflineRecognizerConfig();
            config.setModelConfig(model);
            engine = new OfflineRecognizer(null, config);
            loaded = folder;
        }
        OfflineStream stream = engine.createStream();
        try {
            stream.acceptWaveform(samples, rate);
            engine.decode(stream);
            return engine.getResult(stream).getText();
        } finally {
            stream.release();
        }
    }
}
