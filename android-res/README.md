# Android launcher icon preparation

The approved master artwork is `../assets/app-icon.svg`.

## Generate launcher PNGs

From the repository root:

```bash
python -m pip install cairosvg pillow
python tools/generate_android_icons.py
```

The script creates standard legacy launcher PNGs at mdpi, hdpi, xhdpi, xxhdpi,
and xxxhdpi in `android-res/mipmap-*/`.

When an Android Gradle application module is added, copy the generated
`mipmap-*` directories into `app/src/main/res/` and set both
`android:icon="@mipmap/ic_launcher"` and
`android:roundIcon="@mipmap/ic_launcher_round"` in the application manifest.

## Scope

This repository currently has no Android Gradle module or manifest, so these are
prepared icon-generation assets, not an APK integration or Android build. An
adaptive-icon foreground/background pair should be authored and tested against
Android launcher masks as part of the Android client implementation.
