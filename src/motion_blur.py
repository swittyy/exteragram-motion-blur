"""Motion Blur for exteraGram.

Adds a directional, velocity-driven motion blur to scrolling Telegram lists.
On Android 13+ the blur is rendered by an AGSL RuntimeShader that smears the
list along the scroll vector, keeping the centre of the screen sharper than
the edges. Android 12 / 12L use RenderEffect's Gaussian blur as a fallback.
"""

import math
import time

from android.os import Build
from android_utils import run_on_ui_thread
from base_plugin import AppEvent, BasePlugin
from hook_utils import find_class
from java import dynamic_proxy
from java.lang import Runnable
from java.util import WeakHashMap
from org.telegram.messenger import AndroidUtilities
from org.telegram.ui.Components import RecyclerListView
from ui.settings import Divider, Header, Selector, Switch, Text

try:
    from hook_utils import get_method
except Exception:  # SDK < 1.4.6.5 (e.g. exteraGram 13.1.1)
    get_method = None

try:
    from android.graphics import RenderEffect
except Exception:  # Android < 12
    RenderEffect = None

try:
    from android.graphics import RuntimeShader
except Exception:  # Android < 13
    RuntimeShader = None

try:
    from android.graphics import Shader
except Exception:
    Shader = None

__id__ = "motion_blur"
__name__ = "Motion Blur"
__description__ = (
    "Красивое направленное размытие списка при прокрутке: AGSL-шейдер, "
    "плавное затухание, фокус в центре и выбор качества."
)
__author__ = "switty"
__version__ = "1.1.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=13.1.1"
__sdk_version__ = ">=1.4.6.2"
__category__ = ["appearance", "chats"]

KEY_ENABLED = "enabled"
KEY_SCROLL_ENABLED = "scroll_enabled"
KEY_INTENSITY = "intensity"
KEY_FOCUS = "focus"
KEY_QUALITY = "quality"
KEY_SENSITIVITY = "sensitivity"
KEY_DURATION = "duration"

INTENSITY_LABELS = ["Деликатная", "Сбалансированная", "Выразительная", "Экстремальная"]
# (max blur length in dp, speed at which it reaches the maximum in dp/s, response curve)
INTENSITY_TUNING = (
    (11.0, 4200.0, 0.95),
    (18.0, 5000.0, 0.90),
    (27.0, 5600.0, 0.86),
    (38.0, 6400.0, 0.82),
)

FOCUS_LABELS = ["Выключена", "Мягкая", "Сбалансированная", "Сильная"]
# How much of the blur remains in the centre of the list (1.0 = no extra sharpness).
FOCUS_VALUES = (1.0, 0.62, 0.36, 0.16)

QUALITY_LABELS = ["Плавность · 9 отсчётов", "Баланс · 13 отсчётов", "Качество · 17 отсчётов"]
QUALITY_TAPS = (9, 13, 17)

SENSITIVITY_LABELS = ["Низкая", "Обычная", "Высокая", "Очень высокая"]
SENSITIVITY_MULTIPLIERS = (1.25, 1.0, 0.82, 0.68)
DURATION_LABELS = ["Быстро · ~0,25 с", "Обычно · ~0,4 с", "Мягко · ~0,6 с", "Долго · ~0,9 с"]
RELEASE_TAU_VALUES = (0.055, 0.095, 0.14, 0.21)

TICK_MS = 16
IDLE_GRACE = 0.055        # seconds after the last scroll event before the blur starts to fade
ATTACK_TAU = 0.035        # seconds, how fast the blur follows the scroll speed
RELEASE_TAU = 0.095       # seconds, how softly it fades out
STOP_PX = 0.12            # below this vector length (px) the render effect is removed
GAUSS_FACTOR = 0.36       # Gaussian fallback radius relative to the AGSL smear length
MAX_EVENT_GAP = 0.050     # clamp for the time between two scroll callbacks
MIN_EVENT_GAP = 0.004


def _build_shader(taps):
    """Builds an AGSL shader with a compile-time unrolled, weighted sample kernel."""
    taps = max(5, int(taps) | 1)
    half = (taps - 1) / 2.0
    weights = []
    total = 0.0
    for i in range(taps):
        t = (i - half) / half
        w = 1.0 - 0.55 * abs(t)
        weights.append(w)
        total += w

    lines = [
        "uniform shader content;",
        "uniform float2 uVector;",
        "uniform float2 uSize;",
        "uniform float uCenter;",
        "",
        "half4 main(float2 coord) {",
        "    if (length(uVector) < 0.05) {",
        "        return content.eval(coord);",
        "    }",
        "    float2 safeSize = float2(max(uSize.x, 1.0), max(uSize.y, 1.0));",
        "    float2 p = (coord / safeSize) * 2.0 - 1.0;",
        "    float edge = smoothstep(0.12, 0.95, length(p));",
        "    float scale = mix(uCenter, 1.0, edge);",
        "    float2 hi = safeSize - float2(1.0, 1.0);",
        "    half4 acc = half4(0.0);",
    ]
    for i in range(taps):
        t = (i - half) / half
        w = weights[i] / total
        lines.append(
            "    acc += content.eval(clamp(coord + uVector * (scale * %.5f), float2(0.0, 0.0), hi)) * half(%.6f);"
            % (t * 0.5, w)
        )
    lines += [
        "    return acc;",
        "}",
    ]
    return "\n".join(lines)


def _find_on_scrolled_method():
    """Finds RecyclerView.onScrolled(int, int) on both old and new plugin SDKs."""
    if get_method is not None:
        try:
            method = get_method("androidx.recyclerview.widget.RecyclerView", "onScrolled", "int", "int")
            if method is not None:
                return method
        except Exception:
            pass

    # hook_utils.get_method appeared only in SDK 1.4.6.5. On older SDKs
    # (exteraGram 13.1.1 ships 1.4.6.3) resolve the method via java.lang.Class,
    # walking up from RecyclerView in case a subclass declares it first.
    try:
        target = find_class("androidx.recyclerview.widget.RecyclerView")
        integer = find_class("java.lang.Integer")
        if target is None or integer is None:
            return None
        int_class = integer.TYPE
        # Chaquopy class proxies expose the represented java.lang.Class as class_.
        # getClass() here would return the proxy wrapper's runtime class instead.
        current = target.class_
        while current is not None:
            try:
                method = current.getDeclaredMethod("onScrolled", int_class, int_class)
                method.setAccessible(True)
                return method
            except Exception:
                current = current.getSuperclass()
    except Exception:
        return None
    return None


class _ScrollState:
    __slots__ = ("cx", "cy", "tx", "ty", "last_event", "last_tick", "shader", "effect", "quality")

    def __init__(self):
        self.cx = 0.0
        self.cy = 0.0
        self.tx = 0.0
        self.ty = 0.0
        self.last_event = 0.0
        self.last_tick = 0.0
        self.shader = None
        self.effect = None
        self.quality = -1


class _CleanupTask(dynamic_proxy(Runnable)):
    """Raw Runnable used only during unload, when SDK-bound callbacks are already stopped."""

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        fn = self._fn
        self._fn = None
        if fn is not None:
            try:
                fn()
            except Exception:
                pass


class MotionBlurPlugin(BasePlugin):
    def __init__(self):
        super().__init__()
        self._states = None
        self._cfg = None
        self._ticker_running = False
        self._tick_handle = None
        self._render_supported = False
        self._shader_mode = False
        self._shader_fallback_logged = False
        self._effect_error_logged = False

    # ------------------------------------------------------------------ lifecycle

    def on_plugin_load(self):
        # Loading may happen again without a full process restart: clear leftovers first.
        if self._states is not None:
            self._stop_ticker()
            self._clear_from_any_thread()
        else:
            self._states = WeakHashMap()
        self._cfg = self._read_config()
        self._ticker_running = False
        self._tick_handle = None
        self._shader_fallback_logged = False
        self._effect_error_logged = False

        sdk = int(Build.VERSION.SDK_INT)
        self._render_supported = sdk >= 31 and RenderEffect is not None and Shader is not None
        self._shader_mode = r_ok = sdk >= 33 and RuntimeShader is not None and self._render_supported
        if not self._render_supported:
            self.logger.warning("Android 12+ is required (SDK %s); motion blur is disabled", sdk)
            return

        method = _find_on_scrolled_method()
        if method is None:
            self.logger.warning("RecyclerView.onScrolled was not found; motion blur is disabled")
            return
        self.hook_method(method, before=self._before_recycler_scrolled)
        self.logger.info(
            "loaded v%s on SDK %s, engine=%s",
            self.version,
            sdk,
            "AGSL" if r_ok else "RenderEffect blur",
        )

    def on_plugin_unload(self):
        self._shader_mode = False
        self._render_supported = False
        self._stop_ticker()
        self._clear_from_any_thread()

    def on_app_event(self, event_type):
        if event_type == AppEvent.PAUSE or event_type == AppEvent.STOP:
            self._stop_ticker()
            try:
                run_on_ui_thread(self._clear_all)
            except Exception:
                self._clear_from_any_thread()

    # ------------------------------------------------------------------ settings

    def create_settings(self):
        rows = [Header(text="Motion Blur")]
        if not self._render_supported:
            rows.append(
                Text(
                    text="Нужен Android 12 или новее",
                    subtext="На этой версии системы нет RenderEffect, поэтому эффект отключён.",
                    icon="msg_error",
                    red=True,
                )
            )
        else:
            engine = "AGSL RuntimeShader" if self._shader_mode else "RenderEffect blur"
            rows.append(
                Text(
                    text="Движок: %s" % engine,
                    subtext="Размытие применяется автоматически во время поддерживаемого движения.",
                    icon="msg_info",
                )
            )
        rows += [
            Switch(
                key=KEY_ENABLED,
                text="Motion Blur",
                default=True,
                icon="msg_settings",
                on_change=self._on_settings_changed,
            ),
            Header(text="Категории анимаций"),
            Switch(
                key=KEY_SCROLL_ENABLED,
                text="Прокрутка списков",
                default=True,
                subtext="Чаты, сообщения и другие RecyclerListView.",
                icon="msg_list",
                on_change=self._on_settings_changed,
            ),
            Text(
                text="Переходы экранов и навигационные жесты",
                subtext="Пока не поддерживаются: в доступном SDK нет стабильного общего события движения для этих компонентов.",
                icon="msg_info",
            ),
            Header(text="Внешний вид"),
            Selector(
                key=KEY_INTENSITY,
                text="Сила размытия",
                default=1,
                items=INTENSITY_LABELS,
                subtext="Максимальная длина направленного шлейфа.",
                icon="msg_list",
                on_change=self._on_settings_changed,
            ),
            Selector(
                key=KEY_SENSITIVITY,
                text="Чувствительность к движению",
                default=1,
                items=SENSITIVITY_LABELS,
                subtext="Насколько быстро эффект достигает выбранной силы.",
                icon="msg_settings",
                on_change=self._on_settings_changed,
            ),
            Selector(
                key=KEY_DURATION,
                text="Затухание",
                default=1,
                items=DURATION_LABELS,
                subtext="Как долго шлейф плавно исчезает после остановки.",
                icon="msg_settings",
                on_change=self._on_settings_changed,
            ),
            Selector(
                key=KEY_FOCUS,
                text="Чёткость в центре",
                default=2,
                items=FOCUS_LABELS,
                subtext="Центр списка остаётся чётче краёв.",
                icon="msg_photo",
                on_change=self._on_settings_changed,
            ),
            Selector(
                key=KEY_QUALITY,
                text="Качество сглаживания",
                default=1,
                items=QUALITY_LABELS,
                subtext="Больше отсчётов — мягче шлейф, но выше нагрузка на GPU.",
                icon="msg_list",
                on_change=self._on_settings_changed,
            ),
            Divider(
                text="Android 12–12L: направленный Gaussian fallback. Android 13+: AGSL motion smear."
            ),
            Text(
                text="Сбросить настройки",
                subtext="Вернуть все параметры к рекомендуемым значениям.",
                icon="msg_settings",
                on_click=self._reset_settings,
            ),
        ]
        return rows

    def _on_settings_changed(self, _value):
        self._cfg = self._read_config()
        if not self._cfg["enabled"] or not self._cfg["scroll_enabled"]:
            try:
                run_on_ui_thread(self._disable_on_ui)
            except Exception:
                self.logger.exception("Could not schedule motion blur cleanup")

    def _reset_settings(self, _view=None):
        defaults = (
            (KEY_ENABLED, True),
            (KEY_SCROLL_ENABLED, True),
            (KEY_INTENSITY, 1),
            (KEY_SENSITIVITY, 1),
            (KEY_DURATION, 1),
            (KEY_FOCUS, 2),
            (KEY_QUALITY, 1),
        )
        for key, value in defaults:
            self.set_setting(key, value)
        self._on_settings_changed(None)

    def _disable_on_ui(self):
        self._stop_ticker()
        self._clear_all()

    def _read_config(self):
        try:
            enabled = bool(self.get_setting(KEY_ENABLED, True))
        except Exception:
            enabled = True
        try:
            scroll_enabled = bool(self.get_setting(KEY_SCROLL_ENABLED, True))
        except Exception:
            scroll_enabled = True
        intensity = self._clamped_choice(KEY_INTENSITY, 1, len(INTENSITY_TUNING))
        focus = self._clamped_choice(KEY_FOCUS, 2, len(FOCUS_VALUES))
        quality = self._clamped_choice(KEY_QUALITY, 1, len(QUALITY_TAPS))
        sensitivity = self._clamped_choice(KEY_SENSITIVITY, 1, len(SENSITIVITY_MULTIPLIERS))
        duration = self._clamped_choice(KEY_DURATION, 1, len(RELEASE_TAU_VALUES))
        max_len_dp, max_speed_dp, curve = INTENSITY_TUNING[intensity]
        max_speed_dp *= SENSITIVITY_MULTIPLIERS[sensitivity]
        return {
            "enabled": enabled,
            "scroll_enabled": scroll_enabled,
            "intensity": intensity,
            "focus": focus,
            "quality": quality,
            "sensitivity": sensitivity,
            "duration": duration,
            "taps": QUALITY_TAPS[quality],
            "center": FOCUS_VALUES[focus],
            "max_len_dp": max_len_dp,
            "max_speed_dp": max_speed_dp,
            "curve": curve,
            "release_tau": RELEASE_TAU_VALUES[duration],
        }

    def _clamped_choice(self, key, default, count):
        try:
            value = int(self.get_setting(key, default))
        except (TypeError, ValueError):
            value = default
        if value < 0:
            return 0
        if value >= count:
            return count - 1
        return value

    # ------------------------------------------------------------------ scrolling

    def _before_recycler_scrolled(self, param):
        try:
            cfg = self._cfg
            if cfg is None or not cfg["enabled"] or not cfg["scroll_enabled"]:
                return
            view = param.thisObject
            if not isinstance(view, RecyclerListView):
                return
            args = param.args
            if args is None or len(args) < 2:
                return
            dx = args[0]
            dy = args[1]
            if dx == 0 and dy == 0:
                return
            self._on_scrolled(view, dx, dy, cfg)
        except Exception:
            if not self._effect_error_logged:
                self._effect_error_logged = True
                self.logger.exception("Motion blur scroll handler failed")

    def _on_scrolled(self, view, dx, dy, cfg):
        now = time.monotonic()
        state = self._states.get(view)
        if state is None:
            # Never fight an effect installed by exteraGram itself.
            if view.getRenderEffect() is not None:
                return
            state = _ScrollState()
            self._states.put(view, state)

        prev = state.last_event
        dt = now - prev if prev > 0.0 else 0.016
        if dt < MIN_EVENT_GAP:
            dt = MIN_EVENT_GAP
        elif dt > MAX_EVENT_GAP:
            dt = MAX_EVENT_GAP

        density = float(AndroidUtilities.density)
        if density <= 0.0:
            density = 1.0

        speed_px = math.hypot(dx, dy) / dt
        speed_dp = speed_px / density
        raw = speed_dp / cfg["max_speed_dp"]
        if raw <= 0.0:
            return
        if raw > 1.0:
            raw = 1.0
        length_px = cfg["max_len_dp"] * density * (raw ** cfg["curve"])
        if length_px < 0.2:
            length_px = 0.0
        scale = length_px / speed_px if speed_px > 0.0 else 0.0

        state.tx = dx / dt * scale
        state.ty = dy / dt * scale
        state.last_event = now

        k = 1.0 - math.exp(-dt / ATTACK_TAU)
        state.cx += (state.tx - state.cx) * k
        state.cy += (state.ty - state.cy) * k
        state.last_tick = now

        self._apply_effect(view, state, state.cx, state.cy, cfg, density)
        self._ensure_ticker()

    # ------------------------------------------------------------------ ticker

    def _ensure_ticker(self):
        if self._ticker_running:
            return
        self._ticker_running = True
        self._tick_handle = run_on_ui_thread(self._tick, TICK_MS)

    def _stop_ticker(self):
        self._ticker_running = False
        handle = self._tick_handle
        self._tick_handle = None
        if handle is not None:
            try:
                handle.cancel()
            except Exception:
                pass

    def _tick(self):
        self._tick_handle = None
        if not self._ticker_running:
            return
        try:
            cfg = self._cfg
            now = time.monotonic()
            density = float(AndroidUtilities.density)
            if density <= 0.0:
                density = 1.0
            alive = False
            entries = self._states.entrySet().iterator()
            while entries.hasNext():
                entry = entries.next()
                view = entry.getKey()
                state = entry.getValue()
                if now - state.last_event < IDLE_GRACE:
                    alive = True
                    continue

                dt = now - state.last_tick
                if dt < MIN_EVENT_GAP:
                    dt = MIN_EVENT_GAP
                elif dt > MAX_EVENT_GAP:
                    dt = MAX_EVENT_GAP
                k = 1.0 - math.exp(-dt / cfg["release_tau"])
                state.cx -= state.cx * k
                state.cy -= state.cy * k
                state.tx = 0.0
                state.ty = 0.0
                state.last_tick = now

                if math.hypot(state.cx, state.cy) < STOP_PX:
                    self._clear_view(view)
                    entries.remove()
                else:
                    self._apply_effect(view, state, state.cx, state.cy, cfg, density)
                    alive = True

            if alive:
                self._tick_handle = run_on_ui_thread(self._tick, TICK_MS)
            else:
                self._ticker_running = False
        except Exception:
            self._ticker_running = False
            if not self._effect_error_logged:
                self._effect_error_logged = True
                self.logger.exception("Motion blur fade ticker failed")
            self._clear_from_any_thread()

    # ------------------------------------------------------------------ rendering

    def _apply_effect(self, view, state, vx, vy, cfg, density):
        if self._shader_mode:
            try:
                quality = cfg["quality"]
                if state.shader is None or state.quality != quality:
                    shader = RuntimeShader(_build_shader(cfg["taps"]))
                    effect = RenderEffect.createRuntimeShaderEffect(shader, "content")
                    state.shader = shader
                    state.effect = effect
                    state.quality = quality
                state.shader.setFloatUniform("uVector", float(vx), float(vy))
                state.shader.setFloatUniform(
                    "uSize", float(max(1, view.getWidth())), float(max(1, view.getHeight()))
                )
                state.shader.setFloatUniform("uCenter", float(cfg["center"]))
                view.setRenderEffect(state.effect)
                return
            except Exception:
                # A broken shader on a particular GPU must not break scrolling:
                # switch every view to the Gaussian RenderEffect fallback.
                self._shader_mode = False
                state.shader = None
                state.effect = None
                state.quality = -1
                if not self._shader_fallback_logged:
                    self._shader_fallback_logged = True
                    self.logger.exception("AGSL shader failed, using RenderEffect blur fallback")

        try:
            radius_x = abs(vx) * GAUSS_FACTOR
            radius_y = abs(vy) * GAUSS_FACTOR
            if radius_x < 0.05:
                radius_x = 0.05
            if radius_y < 0.05:
                radius_y = 0.05
            effect = RenderEffect.createBlurEffect(
                float(radius_x), float(radius_y), Shader.TileMode.CLAMP
            )
            view.setRenderEffect(effect)
        except Exception:
            if not self._effect_error_logged:
                self._effect_error_logged = True
                self.logger.exception("Could not apply RenderEffect to %s", view.getClass().getName())

    # ------------------------------------------------------------------ cleanup

    def _clear_view(self, view):
        try:
            view.setRenderEffect(None)
        except Exception:
            pass

    def _clear_all(self):
        states = self._states
        if states is None:
            return
        try:
            entries = states.entrySet().iterator()
            while entries.hasNext():
                entry = entries.next()
                self._clear_view(entry.getKey())
            states.clear()
        except Exception:
            self.logger.exception("Motion blur cleanup failed")

    def _clear_from_any_thread(self):
        try:
            from android.os import Looper

            if Looper.myLooper() == Looper.getMainLooper():
                self._clear_all()
            else:
                AndroidUtilities.runOnUIThread(_CleanupTask(self._clear_all))
        except Exception:
            try:
                self._clear_all()
            except Exception:
                pass
