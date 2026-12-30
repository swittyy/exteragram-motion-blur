# Motion Blur 1.1.0

## Features
- Automatic directional motion smear while supported exteraGram lists scroll.
- AGSL RuntimeShader rendering on Android 13+.
- RenderEffect fallback on Android 12 / 12L.
- Configurable intensity, motion sensitivity, fade duration, centre clarity and shader quality.
- Persistent settings, immediate updates, master/category switches and reset-to-default.
- Idle ticker shutdown and weak view tracking.

## Compatibility assets
- motion_blur-exteragram-13.1.1.plugin: exteraGram 13.1.1, SDK 1.4.6.3+.
- motion_blur-exteragram-13.2.2.plugin: exteraGram 13.2.2, SDK 1.4.6.5+.

Install only the asset matching the installed exteraGram version. A .plugin is an installable Python source package, not a native ABI binary.

## Installation
1. Enable the plugin engine in exteraGram Preferences → Plugins.
2. Open the matching .plugin asset from Saved Messages or a file manager.
3. Confirm installation in exteraGram, then enable Motion Blur in the plugin list.

## Limitations
- Only RecyclerView list scrolling is currently supported. Screen transitions, navigation animations, and generic swipe gestures are not hooked because the public SDK surface does not expose a stable common motion callback for them.
- Android 12 / 12L uses a Gaussian fallback; the directional AGSL renderer requires Android 13+.
- CI and offline stub tests do not replace physical-device testing. No claim of device verification is made by this release.
