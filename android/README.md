# Pyncraft for Android

Program a Bedrock world on the same tablet or phone, with no server and no computer. Early: it has been tried on very few devices.

The app carries FruitJuice's Python and Scratch pages, Python itself (Pyodide) and pyncraft, so it works with no internet. (Scratch's sprite library and tutorials do need it.) Minecraft connects to it with `/connect localhost:14712`, and it answers this device only.

```
python android/get_web.py            # collect the page and Python, 41 MB, once and after changing pyncraft
cd android && ./gradlew assembleDebug        # needs a JDK 17 and the Android SDK
```

Installed apps keep the pages, Python, pyncraft and the names of Minecraft's blocks up to date by themselves. `.github/workflows/app.yml` publishes them to GitHub Pages after a push here, and within several hours after a push to FruitJuice (`gh workflow run app.yml --ref main` does it now); an app fetches them while it is open and uses them the next time it starts (`Updates`). Only changes to the Java need a new APK.

The APK is `app/build/outputs/apk/debug/app-debug.apk`, signed with this computer's test key.

The one people install comes from https://jdeast.github.io/pyncraft/ (`site/`). To release one: raise `versionCode` and `versionName`, run `get_web.py`, `./gradlew assembleRelease` where the signing key is, publish it under an `app-v*` tag (not `v*`, which releases the Python library) with `gh release create --latest=false`, and change the link in `site/index.html`.

- `Session`, `Blocks` and `Game` are `pyncraft/bedrock.py` in Java. Keep them in step: `tests/test_bedrock.py` runs the same tests against both.
- `Floating` is the button and the panel over Minecraft, which would disconnect if it left the screen. `Page` is the page itself: it belongs to `BridgeService`, and moves between the app's window (`MainActivity`) and the panel.
- `Web` serves the pages to the app's window and passes Python's commands on. Scratch uses the websocket on port 14711, as on the web.
- `web/` is what Scratch needs besides: room beside Minecraft, Run and Stop, saving, and keeping the project.
- `desktop/WebMain.java` is the app without its window, for trying the page in a browser on a computer.
