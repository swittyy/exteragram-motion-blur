# Motion Blur for exteraGram

A lightweight, velocity-driven motion-smear plugin for supported exteraGram list scrolling.

## What it does

- Automatically applies a directional motion smear while supported `RecyclerListView` instances scroll.
- Uses an AGSL `RuntimeShader` on Android 13+ for directional sampling and a sharper centre.
- Uses Android `RenderEffect` as a compatibility fallback on Android 12 / 12L.
- Smooths changes in movement direction and fades the effect after scrolling stops.
- Avoids overriding a render effect already installed by exteraGram.
- Stops its animation ticker while idle and uses weak view references.

**Scope note:** the current public integration point is `RecyclerView.onScrolled(int, int)`. Screen/page transitions, navigation animations, swipe-to-dismiss/page gestures, and arbitrary view-property animations are not hooked. The settings page identifies this limitation rather than pretending those categories are supported. Scrolling is the only currently supported animation category.

## Settings

- **Motion Blur:** master switch.
- **List scrolling:** independently enables/disables the supported category.
- **Blur intensity:** maximum smear length.
- **Motion sensitivity:** controls how quickly the selected intensity is reached.
- **Fade duration:** controls how quickly the smear disappears after movement stops.
- **Centre clarity:** keeps the centre of the list sharper than its edges.
- **Quality:** 9, 13, or 17 shader samples.
- **Reset settings:** restores recommended defaults.

Settings use the plugin SDK's persistent `get_setting` / `set_setting` store and update active effects immediately where possible.

## Compatibility builds

The build script creates separate plugin source packages with exact app-version metadata:

| Output | exteraGram | Minimum SDK |
|---|---:|---:|
| `builds/exteragram-13.1.1/motion_blur-exteragram-13.1.1.plugin` | 13.1.1 | 1.4.6.3 |
| `builds/exteragram-13.2.2/motion_blur-exteragram-13.2.2.plugin` | 13.2.2 | 1.4.6.5 |

The implementation feature-detects `hook_utils.get_method` and retains a legacy reflection fallback for the older SDK. The generated files are intentionally separate: their `__app_version__` and `__sdk_version__` metadata differ.

A `.plugin` is an installable Python source file, not a native compiled binary. Android's embedded Python runtime loads it directly; there is no ABI-specific native compilation step for this plugin.

## Requirements

- exteraGram 13.1.1 or 13.2.2 (use the matching generated file).
- Android 13+ for the directional AGSL renderer.
- Android 12 / 12L for the Gaussian directional fallback.
- Android 11 and older do not expose `RenderEffect`; the plugin disables the effect gracefully.

## Build and test

Requires Python 3.11.

```sh
./build.sh
```

This generates both compatibility packages, parses them as Python 3.11, runs the repository's static plugin checker against each, and runs offline logic tests with Android/Java stubs.

Offline tests cover velocity smoothing, horizontal/vertical/diagonal movement, fade-out, setting changes, reset, quality switching, shader fallback, Android 12 fallback, lifecycle cleanup, and the legacy SDK lookup path.

**Offline tests are not device tests.** The current repository environment does not provide a real exteraGram installation, Android device, or GPU. Before describing a release as device-verified, install each package on its matching exteraGram version and check rendering, FPS, scrolling, settings persistence, app pause/resume, and logs on physical hardware.

## Install

1. Enable the plugin engine in exteraGram Preferences → Plugins.
2. Send the matching `.plugin` file to Saved Messages or open it with a file manager.
3. Install it through exteraGram's plugin installer.
4. Enable **Motion Blur** in the plugin list and adjust its settings.

## Diagnostics

```sh
adb logcat -s plugin.motion_blur
```

## Known limitations

- Only list scrolling events delivered through `RecyclerView.onScrolled` are supported.
- Scroll animations performed without `onScrolled` callbacks cannot be detected.
- Android 12 / 12L uses a Gaussian blur fallback; the directional AGSL smear requires Android 13+.
- Applying a render effect to a list can require an additional GPU offscreen pass. Reduce quality or intensity on slower devices.
- Lists already using an app-owned `RenderEffect` are skipped to avoid conflicts.

## Version

Plugin version: **1.1.0**.
