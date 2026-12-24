# Pyncraft for Android

Program a Bedrock world on the same tablet or phone, with no server and no computer. Early: it has been tried on very few devices.

The app carries FruitJuice's [Python page](https://github.com/jdeast/FruitJuice/tree/master/docs/python), Python itself (Pyodide) and pyncraft, so it works with no internet. Minecraft connects to it with `/connect localhost:14712`, and it answers this device only.

```
python android/get_web.py            # collect the page and Python, 17 MB, once and after changing pyncraft
cd android && ./gradlew assembleDebug        # needs a JDK 17 and the Android SDK
```

The APK is `app/build/outputs/apk/debug/app-debug.apk`.

- `Session`, `Blocks` and `Game` are `pyncraft/bedrock.py` in Java. Keep them in step: `tests/test_bedrock.py` runs the same tests against both.
- `Web` serves the page to the app's window and passes Python's commands on.
- `desktop/WebMain.java` is the app without its window, for trying the page in a browser on a computer.
