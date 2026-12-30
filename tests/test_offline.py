#!/usr/bin/env python3
"""Offline logic test for motion_blur.plugin.

The SDK and Android/Java modules are replaced by small stubs, so this test can
run on a desktop. It checks velocity smoothing, the fade-out ticker, quality
switching, settings changes, AGSL -> RenderEffect fallback and cleanup. It
cannot replace testing the actual render effect on an Android device.
"""

import importlib.util
import sys
import time
import types
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
NOW = [time.monotonic()]
SCHED = []
SEQ = [0]


class Handle:
    def __init__(self, item):
        self.item = item

    def cancel(self):
        if self.item in SCHED:
            SCHED.remove(self.item)


def schedule(fn, delay=0):
    SEQ[0] += 1
    item = [NOW[0] + delay / 1000.0, SEQ[0], fn, None]
    item[3] = Handle(item)
    SCHED.append(item)
    return item[3]


def advance(seconds):
    end = NOW[0] + seconds
    while True:
        ready = sorted(
            (x for x in SCHED if x[3].item in SCHED and x[0] <= end + 1e-9), key=lambda x: x[0]
        )
        if not ready:
            break
        item = ready[0]
        SCHED.remove(item)
        NOW[0] = max(NOW[0], item[0])
        item[2]()
    NOW[0] = end


def mod(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m


# ---------------------------------------------------------------- Android / Java stubs
mod("android")
mod("android.os")


class _Version:
    SDK_INT = 34


class Looper:
    @staticmethod
    def myLooper():
        return "main"

    @staticmethod
    def getMainLooper():
        return "main"


mod("android.os", Build=types.SimpleNamespace(VERSION=_Version), Looper=Looper)
mod("android.graphics")


class TileMode:
    CLAMP = "CLAMP"


class Shader:
    TileMode = TileMode


class RuntimeShader:
    fail = False

    def __init__(self, src):
        if RuntimeShader.fail:
            raise RuntimeError("shader compile failed")
        self.src = src
        self.uniforms = {}

    def setFloatUniform(self, name, *values):
        self.uniforms[name] = values


class RenderEffect:
    @staticmethod
    def createBlurEffect(rx, ry, mode):
        return ("blur", rx, ry)

    @staticmethod
    def createRuntimeShaderEffect(shader, name):
        return ("shader", shader, name)


mod("android.graphics", Shader=Shader, RuntimeShader=RuntimeShader, RenderEffect=RenderEffect)


class WeakHashMap:
    def __init__(self):
        self.d = {}

    def get(self, key):
        return self.d.get(key)

    def put(self, key, value):
        self.d[key] = value

    def clear(self):
        self.d.clear()

    def entrySet(self):
        outer = self

        class It:
            def __init__(self):
                self.items = list(outer.d.items())
                self.i = -1
                self.cur = None

            def hasNext(self):
                return self.i + 1 < len(self.items)

            def next(self):
                self.i += 1
                self.cur = self.items[self.i]
                return types.SimpleNamespace(
                    getKey=lambda: self.cur[0], getValue=lambda: self.cur[1]
                )

            def remove(self):
                outer.d.pop(self.cur[0], None)

        return types.SimpleNamespace(iterator=It)


mod("java", dynamic_proxy=lambda iface: type("ProxyBase", (), {}))
mod("java.lang", Runnable=object)
mod("java.util", WeakHashMap=WeakHashMap)


class AppEvent:
    START = "start"
    STOP = "stop"
    PAUSE = "pause"
    RESUME = "resume"


class Logger:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a):
        self.lines.append(("I", msg % a if a else msg))

    def warning(self, msg, *a):
        self.lines.append(("W", msg % a if a else msg))

    def exception(self, msg, *a):
        self.lines.append(("E", msg % a if a else msg))


class BasePlugin:
    def __init__(self):
        self.id = "motion_blur"
        self.version = "1.0.0"
        self._settings = {}
        self._hooks = []
        self.logger = Logger()

    def get_setting(self, key, default=None):
        return self._settings.get(key, default)

    def set_setting(self, key, value):
        self._settings[key] = value

    def hook_method(self, method, before=None, after=None):
        self._hooks.append((method, before, after))
        return object()


mod("base_plugin", AppEvent=AppEvent, BasePlugin=BasePlugin)
mod("android_utils", run_on_ui_thread=schedule)

# ---------------------------------------------------------------- Java reflection stubs

INT_TYPE = object()


class _FakeReflectMethod:
    def __init__(self, name):
        self.name = name
        self.accessible = False

    def setAccessible(self, flag):
        self.accessible = bool(flag)


class _FakeJavaClass:
    def __init__(self, name, declared, superclass=None):
        self.name = name
        self.declared = declared
        self.superclass = superclass

    def getDeclaredMethod(self, name, *param_types):
        method = self.declared.get((name, tuple(param_types)))
        if method is None:
            raise LookupError(name)
        return method

    def getSuperclass(self):
        return self.superclass

    def getName(self):
        return self.name


class _FakeClassProxy:
    def __init__(self, java_class):
        self._java_class = java_class

    def getClass(self):
        return self._java_class


ON_SCROLLED_REFLECTED = _FakeReflectMethod("onScrolled")
ON_SCROLLED_REFLECTED_CLASS = _FakeJavaClass(
    "androidx.recyclerview.widget.RecyclerView",
    {("onScrolled", (INT_TYPE, INT_TYPE)): ON_SCROLLED_REFLECTED},
)
INTEGER_PROXY = types.SimpleNamespace(TYPE=INT_TYPE)
RECYCLER_VIEW_PROXY = _FakeClassProxy(ON_SCROLLED_REFLECTED_CLASS)


def _fake_find_class(name):
    if name == "androidx.recyclerview.widget.RecyclerView":
        return RECYCLER_VIEW_PROXY
    if name == "java.lang.Integer":
        return INTEGER_PROXY
    return None


mod("hook_utils", get_method=lambda *a: ("METHOD", a), find_class=_fake_find_class)
mod("ui")
mod("ui.settings")


@dataclass
class _Row:
    key: str = ""
    text: str = ""
    default: object = None
    subtext: str = ""
    icon: str = ""
    red: bool = False
    on_change: object = None
    items: list = field(default_factory=list)


for _name in ("Header", "Divider", "Selector", "Switch", "Text"):
    setattr(sys.modules["ui.settings"], _name, _Row)

mod("org")
mod("org.telegram")
mod("org.telegram.messenger")
mod("org.telegram.ui")
mod("org.telegram.ui.Components")


class AndroidUtilities:
    density = 3.0

    @staticmethod
    def runOnUIThread(runnable):
        schedule(runnable.run, 0)


mod("org.telegram.messenger", AndroidUtilities=AndroidUtilities)


class RecyclerListView:
    pass


mod("org.telegram.ui.Components", RecyclerListView=RecyclerListView)

# ---------------------------------------------------------------- plugin load
spec = importlib.util.spec_from_file_location("motion_blur", ROOT / "src" / "motion_blur.py")
plugin_module = importlib.util.module_from_spec(spec)
sys.modules["motion_blur"] = plugin_module
spec.loader.exec_module(plugin_module)
plugin_module.time = types.SimpleNamespace(monotonic=lambda: NOW[0])


class FakeView(RecyclerListView):
    def __init__(self, width=1080, height=2400):
        self.width = width
        self.height = height
        self.effect = None

    def getRenderEffect(self):
        return self.effect

    def setRenderEffect(self, effect):
        self.effect = effect

    def getWidth(self):
        return self.width

    def getHeight(self):
        return self.height

    def getClass(self):
        return types.SimpleNamespace(getName=lambda: "FakeView")


class FakeParam:
    def __init__(self, obj, *args):
        self.thisObject = obj
        self.args = list(args)


def scroll(view, plugin, dx, dy, frames=1, frame_seconds=0.008):
    for _ in range(frames):
        advance(frame_seconds)
        plugin._before_recycler_scrolled(FakeParam(view, dx, dy))


def shader_of(view):
    assert view.effect is not None and view.effect[0] == "shader", view.effect
    return view.effect[1]


def test_vertical_and_fade(plugin, view):
    scroll(view, plugin, 0, 60, frames=20)
    u = shader_of(view).uniforms
    assert u["uVector"][1] > 5.0 and abs(u["uVector"][0]) < 1e-6, u
    assert u["uSize"] == (1080.0, 2400.0) and u["uCenter"] == (0.36,), u
    advance(2.0)
    assert view.effect is None and not plugin._ticker_running and not plugin._states.d
    print("ok: vertical scroll -> AGSL vector -> fade-out -> cleared")


def test_horizontal_and_diagonal(plugin, view):
    scroll(view, plugin, 90, 0, frames=10)
    u = shader_of(view).uniforms
    assert u["uVector"][0] > 5.0 and abs(u["uVector"][1]) < 1e-6, u
    advance(2.0)
    scroll(view, plugin, 40, -50, frames=10)
    u = shader_of(view).uniforms
    assert u["uVector"][0] > 0 and u["uVector"][1] < 0, u
    advance(2.0)
    assert view.effect is None
    print("ok: horizontal and diagonal scroll follow the movement vector")


def test_quality_and_focus(plugin, view):
    plugin._settings[plugin_module.KEY_QUALITY] = 2
    plugin._on_settings_changed(2)
    scroll(view, plugin, 0, -70, frames=5)
    src = shader_of(view).src
    assert sum("acc +=" in line for line in src.splitlines()) == 17
    advance(2.0)

    plugin._settings[plugin_module.KEY_FOCUS] = 0
    plugin._on_settings_changed(0)
    scroll(view, plugin, 0, -70, frames=5)
    assert shader_of(view).uniforms["uCenter"] == (1.0,)
    advance(2.0)
    assert view.effect is None
    print("ok: quality rebuilds the shader, focus uniform updates")


def test_sensitivity_duration_and_reset(plugin, view):
    plugin._settings[plugin_module.KEY_SENSITIVITY] = 3
    plugin._settings[plugin_module.KEY_DURATION] = 3
    plugin._on_settings_changed(3)
    cfg = plugin._cfg
    expected_speed = plugin_module.INTENSITY_TUNING[1][1] * plugin_module.SENSITIVITY_MULTIPLIERS[3]
    assert abs(cfg["max_speed_dp"] - expected_speed) < 1e-6, cfg
    assert cfg["release_tau"] == plugin_module.RELEASE_TAU_VALUES[3], cfg

    plugin._settings[plugin_module.KEY_SCROLL_ENABLED] = False
    plugin._on_settings_changed(False)
    advance(0.05)
    scroll(view, plugin, 0, -70, frames=5)
    assert view.effect is None

    plugin._reset_settings()
    assert plugin._settings[plugin_module.KEY_ENABLED] is True
    assert plugin._settings[plugin_module.KEY_SCROLL_ENABLED] is True
    assert plugin._settings[plugin_module.KEY_SENSITIVITY] == 1
    assert plugin._settings[plugin_module.KEY_DURATION] == 1
    assert plugin._cfg["release_tau"] == plugin_module.RELEASE_TAU_VALUES[1]
    print("ok: sensitivity, fade duration, category toggle and reset")


def test_disable_and_unload(plugin, view):
    scroll(view, plugin, 0, -70, frames=5)
    assert view.effect is not None
    plugin._settings[plugin_module.KEY_ENABLED] = False
    plugin._on_settings_changed(False)
    advance(0.05)
    assert view.effect is None

    plugin._settings[plugin_module.KEY_ENABLED] = True
    plugin._on_settings_changed(True)
    scroll(view, plugin, 0, -70, frames=5)
    assert view.effect is not None
    plugin.on_plugin_unload()
    assert view.effect is None
    print("ok: disabling and unloading always clear the effect")


def test_shader_fallback(plugin, view):
    RuntimeShader.fail = True
    scroll(view, plugin, 0, -70, frames=5)
    assert not plugin._shader_mode and view.effect[0] == "blur", view.effect
    assert view.effect[1] >= 0.05 and view.effect[2] > 3.0, view.effect
    advance(2.0)
    assert view.effect is None
    RuntimeShader.fail = False
    print("ok: AGSL failure falls back to RenderEffect blur")


def test_gaussian_path(view):
    plugin = plugin_module.MotionBlurPlugin()
    plugin.on_plugin_load()
    plugin._shader_mode = False  # what Android 12 / 12L gets
    scroll(view, plugin, 0, -70, frames=5)
    assert view.effect is not None and view.effect[0] == "blur", view.effect
    advance(2.0)
    assert view.effect is None
    plugin.on_plugin_unload()
    print("ok: Android 12 RenderEffect blur path")


def test_pause(plugin, view):
    scroll(view, plugin, 0, -70, frames=5)
    assert view.effect is not None
    plugin.on_app_event(AppEvent.PAUSE)
    advance(0.05)
    assert view.effect is None and not plugin._ticker_running
    print("ok: app pause clears the effect")


def test_legacy_sdk_method_lookup():
    old_get_method = plugin_module.get_method
    plugin_module.get_method = None  # what exteraGram 13.1.1 (SDK 1.4.6.3) has
    try:
        method = plugin_module._find_on_scrolled_method()
        assert method is ON_SCROLLED_REFLECTED and method.accessible, method
        legacy = plugin_module.MotionBlurPlugin()
        legacy.on_plugin_load()
        assert legacy._hooks and legacy._hooks[0][0] is ON_SCROLLED_REFLECTED, legacy._hooks
        legacy.on_plugin_unload()
    finally:
        plugin_module.get_method = old_get_method
    print("ok: legacy SDK without hook_utils.get_method resolves onScrolled")


def main():
    plugin = plugin_module.MotionBlurPlugin()
    plugin.on_plugin_load()
    assert plugin._render_supported and plugin._shader_mode
    assert len(plugin._hooks) == 1 and plugin._hooks[0][0][0] == "METHOD"
    assert len(plugin.create_settings()) >= 6
    print("ok: metadata, load, hook registration, settings rows")

    view = FakeView()
    test_vertical_and_fade(plugin, view)
    test_horizontal_and_diagonal(plugin, view)
    test_quality_and_focus(plugin, view)
    test_sensitivity_duration_and_reset(plugin, view)
    test_disable_and_unload(plugin, view)

    plugin2 = plugin_module.MotionBlurPlugin()
    plugin2.on_plugin_load()
    test_shader_fallback(plugin2, view)
    plugin2.on_plugin_unload()

    test_gaussian_path(view)

    plugin3 = plugin_module.MotionBlurPlugin()
    plugin3.on_plugin_load()
    test_pause(plugin3, view)
    plugin3.on_plugin_unload()

    test_legacy_sdk_method_lookup()

    errors = [line for line in plugin.logger.lines + plugin2.logger.lines if line[0] == "E"]
    assert all("AGSL shader failed" in line[1] for line in errors), errors
    print("ALL OFFLINE TESTS PASSED")


if __name__ == "__main__":
    main()
