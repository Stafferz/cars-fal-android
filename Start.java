package local.cars.fal;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.system.Os;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.EditText;
import android.view.WindowManager;
import android.widget.TextView;
import java.io.*;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

public class Start extends Activity {
    private static final String GAME = "com.gameloft.android.ANMP.GloftCAHM";
    // Keep in sync with the first entries of cache.bin in build.py.
    private static final String[] UPDATED = {
        "files/swfs.bar", "files/Buildings_night.bar", "files/Roads_night.bar"
    };
    private static File base;
    private TextView title;
    private long last = -1, bytes;

    // Called in both the launcher process and the guest process.
    public static void init(Context context) {
        base = context.getFilesDir();
        context.getSharedPreferences("armbat.log", MODE_PRIVATE).edit().putInt("level", 5).commit();
    }

    public static File home() { return base; }

    // The old game toggles the IME while its GL surface still owns the
    // input connection. Wait until Android serves the actual editor.
    public static void bindKeyboard(Activity host) {
        View decor = host.getWindow().getDecorView();
        decor.getViewTreeObserver().addOnGlobalFocusChangeListener((oldView, view) -> {
            if (!(view instanceof EditText) ||
                    !view.getClass().getName().endsWith(".GLUtils.VirtualKeyboard")) return;
            EditText field = (EditText) view;
            field.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI
                    | EditorInfo.IME_FLAG_NO_FULLSCREEN | EditorInfo.IME_ACTION_DONE);
            field.postDelayed(() -> {
                if (!field.isAttachedToWindow() || !field.hasFocus()) return;
                InputMethodManager manager = host.getSystemService(InputMethodManager.class);
                manager.restartInput(field);
                manager.showSoftInput(field, InputMethodManager.SHOW_IMPLICIT);
                host.getWindow().getInsetsController().show(WindowInsets.Type.ime());
            }, 180);
        });
    }

    public static void cleanLogs() {
        for (String folder : new String[]{"armbat/logs", "logs"}) {
            File dir = new File(base, folder);
            File[] files = dir.listFiles();
            if (files == null) continue;
            for (File file : files) {
                if (file.getName().matches("current([.][0-9]+)?[.]log|[.]probe")) file.delete();
            }
        }
    }

    private void status(String message) {
        runOnUiThread(() -> title.setText(message));
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        title = new TextView(this);
        title.setTextColor(0xfffafafa);
        title.setBackgroundColor(0xff141820);
        title.setGravity(Gravity.CENTER);
        title.setTextSize(21);
        setContentView(title);
        status("Тачки  •  Запуск");
        new Thread(() -> {
            try {
                synchronized (Start.class) { prepare(); }
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    Intent i = new Intent().setClassName(this, "dev.armbat.GuestActivity");
                    i.putExtra("archive", new File(base, "cars.apk").getAbsolutePath());
                    i.putExtra("label", "Тачки");
                    i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(i);
                    finish();
                });
            } catch (Exception e) {
                status("Не удалось распаковать игру. Проверьте свободное место и перезапустите.\n" + e);
            }
        }, "CarsSetup").start();
    }

    private void save(InputStream in, File file, boolean report) throws IOException {
        file.getParentFile().mkdirs();
        File tmp = new File(file + ".part");
        try (OutputStream out = new FileOutputStream(tmp)) {
            byte[] buf = new byte[131072];
            int n;
            while ((n = in.read(buf)) != -1) {
                out.write(buf, 0, n);
                if (!report) continue;
                bytes += n;
                long percent = Math.min(100, bytes * 100 / 893606509);
                if (percent != last) {
                    last = percent;
                    status("Тачки   •   Установка игры     " + percent + " %");
                }
            }
        }
        if (!tmp.renameTo(file)) throw new IOException(file.toString());
    }

    private void prepare() throws Exception {
        getSharedPreferences("armbat.screen", MODE_PRIVATE).edit().putBoolean("widescreen", true).commit();
        File apk = new File(base, "cars.apk");
        File flag = new File(base, "data.ready");
        File layout = new File(base, "layout-wide4-final.ready");
        if (!apk.exists() || !layout.exists()) {
            try (InputStream in = getAssets().open("game.bin")) { save(in, apk, false); }
            apk.setReadOnly();
        }
        File sd = new File(base, "armbat");
        File dir = new File(sd, "android/data/" + GAME);
        dir.mkdirs();
        // Internal storage is case-sensitive. Native and Java paths must agree.
        File alias = new File(sd, "Android");
        if (!alias.exists()) Os.symlink("android", alias.getAbsolutePath());
        boolean installed = flag.exists() && new File(dir, "files/glitch.bar").isFile();
        for (String name : UPDATED) installed &= new File(dir, name).isFile();
        if (installed && layout.exists()) return;
        if (installed) status("Тачки  •  Обновление ресурсов");

        // Updating an installed game only reads the three affected archives.
        // Never replace a save or preferences, even after an interrupted setup.
        int expected = installed ? UPDATED.length : 104;
        try (ZipInputStream in = new ZipInputStream(
                new BufferedInputStream(getAssets().open("cache.bin"), 131072))) {
            ZipEntry entry;
            int count = 0;
            while (count < expected && (entry = in.getNextEntry()) != null) {
                boolean changed = count < UPDATED.length;
                if (changed && !entry.getName().equals(UPDATED[count]))
                    throw new IOException("Повреждён пакет обновления");
                File file = new File(dir, entry.getName());
                if (!file.getCanonicalPath().startsWith(dir.getCanonicalPath() + "/"))
                    throw new IOException("Недопустимый путь");
                if (changed || !file.exists()) save(in, file, !installed);
                else bytes += file.length();
                in.closeEntry();
                count++;
            }
            if (count != expected || (!installed && in.getNextEntry() != null))
                throw new IOException("Ошибка состава кэша");
            flag.createNewFile();
            layout.createNewFile();
            status("Тачки  •  Запуск");
        }
    }
}
