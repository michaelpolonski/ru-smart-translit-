"""IBus Engine implementation and testable key-state controller for RuSmartTranslit."""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from ru_smart_translit.core.config import CONFIG_FILE, AppConfig
from ru_smart_translit.core.dictionary import Candidate
from ru_smart_translit.core.hybrid_engine import HybridTransliterator
from ru_smart_translit.core.translit_rules import rule_transliterate

logger = logging.getLogger("ru_smart_translit.ibus")

# Standard X11/IBus keyvals (duplicated as constants so InputController works without IBus)
KEY_BACKSPACE = 0xFF08
KEY_TAB = 0xFF09
KEY_RETURN = 0xFF0D
KEY_ESCAPE = 0xFF1B
KEY_SPACE = 0x0020
KEY_HOME = 0xFF50
KEY_LEFT = 0xFF51
KEY_UP = 0xFF52
KEY_RIGHT = 0xFF53
KEY_DOWN = 0xFF54
KEY_END = 0xFF57
KEY_KP_ENTER = 0xFF8D

EVDEV_KEY_BACKSPACE = 14
EVDEV_KEY_ENTER = 28

MOD_SHIFT = 1 << 0
MOD_CONTROL = 1 << 2
MOD_ALT = 1 << 3
MOD_SUPER = 1 << 26
MOD_RELEASE = 1 << 30

_COMMIT_PUNCT = set(".,!?;:()[]{}\"-/\\")


@dataclass
class KeyAction:
    """Result of processing a key event inside InputController."""

    handled: bool
    commit_text: str | None = None
    preedit_text: str = ""
    candidates: list[Candidate] = field(default_factory=list)
    cursor_index: int = 0
    show_lookup: bool = False
    request_ai_word: str | None = None


class InputController:
    """Pure-Python key state machine for RuSmartTranslit (independent of GTK/IBus)."""

    def __init__(self, transliterator: HybridTransliterator) -> None:
        self.transliterator = transliterator
        self.buffer: str = ""
        self.candidates: list[Candidate] = []
        self.cursor_index: int = 0
        self._last_config_mtime: float = self._get_config_mtime()

    def _get_config_mtime(self) -> float:
        try:
            return os.path.getmtime(CONFIG_FILE)
        except OSError:
            return 0.0

    def maybe_reload_config(self) -> None:
        mtime = self._get_config_mtime()
        if mtime > self._last_config_mtime:
            self._last_config_mtime = mtime
            self.transliterator.reload_config(AppConfig.load())

    def reset(self) -> KeyAction:
        self.buffer = ""
        self.candidates = []
        self.cursor_index = 0
        return KeyAction(handled=True, preedit_text="", candidates=[], show_lookup=False)

    def inject_ai_candidate(self, latin_word: str, ai_word: str) -> KeyAction | None:
        """Called from background thread when local Ollama finishes refining an unknown word."""
        if not self.buffer or self.buffer != latin_word or not ai_word:
            return None
        filtered = [c for c in self.candidates if c.text != ai_word]
        self.candidates = [Candidate(ai_word, 4000.0, "ai")] + filtered
        self.candidates = self.candidates[: self.transliterator.config.max_candidates]
        self.cursor_index = 0
        return self._current_preedit_action()

    def process_key(self, keyval: int, state: int) -> KeyAction:
        """Process a key press and return the resulting UI/commit action."""
        # Ignore key releases
        if state & MOD_RELEASE:
            return KeyAction(handled=False)

        self.maybe_reload_config()

        if not self.transliterator.config.enabled:
            if self.buffer:
                return self.reset()
            return KeyAction(handled=False)

        has_ctrl = bool(state & MOD_CONTROL)
        has_alt = bool(state & MOD_ALT)
        has_super = bool(state & MOD_SUPER)
        has_shift = bool(state & MOD_SHIFT)

        # Ctrl+Enter while composing -> synchronous local Ollama AI refinement + commit
        if has_ctrl and keyval in (KEY_RETURN, KEY_KP_ENTER) and self.buffer:
            res = self.transliterator.transliterate_text(self.buffer, use_ai_phrase=True)
            chosen = res.text
            self.transliterator.record_selection(self.buffer, chosen)
            self.buffer = ""
            self.candidates = []
            self.cursor_index = 0
            return KeyAction(handled=True, commit_text=chosen, preedit_text="", show_lookup=False)

        # Pass through other shortcuts (Ctrl+C, Alt+Tab, Super+Space, etc.)
        if has_ctrl or has_alt or has_super:
            return KeyAction(handled=False)

        # Printable ASCII Latin letters and apostrophe -> append to preedit buffer
        if self._is_word_key(keyval):
            ch = chr(keyval)
            self.buffer += ch
            return self._recompute_candidates()

        # If nothing is in buffer, pass all other keys straight to the app
        if not self.buffer:
            return KeyAction(handled=False)

        # Backspace -> shrink buffer
        if keyval == KEY_BACKSPACE:
            self.buffer = self.buffer[:-1]
            if not self.buffer:
                return self.reset()
            return self._recompute_candidates()

        # Escape -> cancel preedit
        if keyval == KEY_ESCAPE:
            return self.reset()

        # Navigation in candidate list
        if keyval in (KEY_DOWN, KEY_TAB):
            if self.candidates:
                self.cursor_index = (self.cursor_index + 1) % len(self.candidates)
            return self._current_preedit_action()

        if keyval == KEY_UP:
            if self.candidates:
                self.cursor_index = (self.cursor_index - 1) % len(self.candidates)
            return self._current_preedit_action()

        # Number keys 1..9 -> select candidate directly
        if ord("1") <= keyval <= ord("9"):
            idx = keyval - ord("1")
            if idx < len(self.candidates):
                return self._commit_index(idx)
            return self._current_preedit_action()

        # Shift+Return -> commit raw Latin without transliteration
        if has_shift and keyval in (KEY_RETURN, KEY_KP_ENTER):
            raw = self.buffer
            self.transliterator.record_selection(raw, raw)
            self.buffer = ""
            self.candidates = []
            self.cursor_index = 0
            return KeyAction(handled=True, commit_text=raw, preedit_text="", show_lookup=False)

        # Return -> commit currently selected candidate
        if keyval in (KEY_RETURN, KEY_KP_ENTER):
            return self._commit_index(self.cursor_index)

        # Space -> commit selected candidate + space
        if keyval == KEY_SPACE:
            return self._commit_index(self.cursor_index, suffix=" ")

        # Punctuation -> commit selected candidate + punctuation char
        if 0x20 < keyval < 0x7F and chr(keyval) in _COMMIT_PUNCT:
            return self._commit_index(self.cursor_index, suffix=chr(keyval))

        return KeyAction(handled=False)

    def _is_word_key(self, keyval: int) -> bool:
        if ord("a") <= keyval <= ord("z") or ord("A") <= keyval <= ord("Z"):
            return True
        if keyval == ord("'") and self.buffer:
            return True
        return False

    def _recompute_candidates(self) -> KeyAction:
        # Instant offline lookup (< 5ms) so typing never blocks
        res = self.transliterator.transliterate_word(self.buffer, allow_ai=False)
        self.candidates = res.candidates
        self.cursor_index = 0

        # Trigger async local AI rescue if offline dictionary wasn't confident
        request_ai = None
        if (
            self.transliterator.config.ai_mode == "auto"
            and len(self.buffer) >= 3
            and self.candidates
            and self.candidates[0].source == "rule"
        ):
            request_ai = self.buffer

        action = self._current_preedit_action()
        action.request_ai_word = request_ai
        return action

    def _current_preedit_action(self) -> KeyAction:
        preedit = (
            self.candidates[self.cursor_index].text
            if self.candidates and 0 <= self.cursor_index < len(self.candidates)
            else self.buffer
        )
        return KeyAction(
            handled=True,
            preedit_text=preedit,
            candidates=list(self.candidates),
            cursor_index=self.cursor_index,
            show_lookup=len(self.candidates) > 1,
        )

    def _commit_index(self, idx: int, suffix: str = "") -> KeyAction:
        chosen = (
            self.candidates[idx].text
            if self.candidates and 0 <= idx < len(self.candidates)
            else self.buffer
        )
        latin = self.buffer
        if latin and chosen:
            self.transliterator.record_selection(latin, chosen)
        self.buffer = ""
        self.candidates = []
        self.cursor_index = 0
        return KeyAction(
            handled=True,
            commit_text=chosen + suffix,
            preedit_text="",
            candidates=[],
            cursor_index=0,
            show_lookup=False,
        )


@dataclass
class DirectAction:
    """Result of processing a key in Direct Continuous Online Commit mode."""

    handled: bool
    delete_count: int = 0
    commit_text: str = ""
    forward_enter: bool = False


def _diff_replace(old_text: str, new_text: str) -> tuple[int, str]:
    """Return minimal (backspaces_needed, suffix_to_commit) to transform old_text -> new_text."""
    lcp = 0
    limit = min(len(old_text), len(new_text))
    while lcp < limit and old_text[lcp] == new_text[lcp]:
        lcp += 1
    return len(old_text) - lcp, new_text[lcp:]


class DirectInputController:
    """Zero-preedit continuous online transliteration controller.

    Commits transliterated characters immediately on every keystroke so typing works
    smoothly in every Wayland, XWayland, Electron (Hermes, VS Code), and terminal app
    without preedit freezes or popup focus stealing. At word boundaries, applies full
    intelligent dictionary/exception refinement via minimal backspace+commit diff.
    """

    def __init__(self, transliterator: HybridTransliterator) -> None:
        self.transliterator = transliterator
        self.buffer: str = ""
        self.committed: str = ""
        self._last_config_mtime: float = self._get_config_mtime()

    def _get_config_mtime(self) -> float:
        try:
            return os.path.getmtime(CONFIG_FILE)
        except OSError:
            return 0.0

    def maybe_reload_config(self) -> None:
        mtime = self._get_config_mtime()
        if mtime > self._last_config_mtime:
            self._last_config_mtime = mtime
            self.transliterator.reload_config(AppConfig.load())

    def reset(self) -> None:
        self.buffer = ""
        self.committed = ""

    def process_key(self, keyval: int, state: int) -> DirectAction:
        if state & MOD_RELEASE:
            return DirectAction(handled=False)

        self.maybe_reload_config()
        if not self.transliterator.config.enabled:
            self.reset()
            return DirectAction(handled=False)

        has_ctrl = bool(state & MOD_CONTROL)
        has_alt = bool(state & MOD_ALT)
        has_super = bool(state & MOD_SUPER)
        has_shift = bool(state & MOD_SHIFT)

        # Ctrl+Enter while composing -> local Ollama AI refinement of current word
        if has_ctrl and keyval in (KEY_RETURN, KEY_KP_ENTER) and self.buffer:
            res = self.transliterator.transliterate_word(self.buffer, allow_ai=True)
            chosen = res.text
            self.transliterator.record_selection(self.buffer, chosen)
            dels, add = _diff_replace(self.committed, chosen)
            self.reset()
            return DirectAction(handled=True, delete_count=dels, commit_text=add)

        if has_ctrl or has_alt or has_super:
            self.reset()
            return DirectAction(handled=False)

        # Latin letter or internal apostrophe -> live immediate transliteration
        if self._is_word_key(keyval):
            self.buffer += chr(keyval)
            # Use smooth rule_transliterate mid-word so characters stream continuously without flicker
            new_text = rule_transliterate(self.buffer, style=self.transliterator.config.translit_style)
            dels, add = _diff_replace(self.committed, new_text)
            self.committed = new_text
            return DirectAction(handled=True, delete_count=dels, commit_text=add)

        if not self.buffer:
            return DirectAction(handled=False)

        # BackSpace inside active word
        if keyval == KEY_BACKSPACE:
            self.buffer = self.buffer[:-1]
            if not self.buffer:
                dels = len(self.committed)
                self.committed = ""
                if dels == 1:
                    return DirectAction(handled=False)
                return DirectAction(handled=True, delete_count=dels)
            new_text = rule_transliterate(self.buffer, style=self.transliterator.config.translit_style)
            dels, add = _diff_replace(self.committed, new_text)
            self.committed = new_text
            return DirectAction(handled=True, delete_count=dels, commit_text=add)

        # Shift+Enter -> revert current word to raw Latin
        if has_shift and keyval in (KEY_RETURN, KEY_KP_ENTER):
            raw = self.buffer
            self.transliterator.record_selection(raw, raw)
            dels, add = _diff_replace(self.committed, raw)
            self.reset()
            return DirectAction(handled=True, delete_count=dels, commit_text=add)

        # Space -> finalize with intelligent dictionary/exception lookup + space
        if keyval == KEY_SPACE:
            return self._finalize_word(suffix=" ")

        # Commit punctuation -> finalize word + punctuation
        if 0x20 < keyval < 0x7F and chr(keyval) in _COMMIT_PUNCT:
            return self._finalize_word(suffix=chr(keyval))

        # Enter -> finalize word cleanly and let Enter go through to the app
        if keyval in (KEY_RETURN, KEY_KP_ENTER):
            act = self._finalize_word(suffix="")
            if act.delete_count == 0 and not act.commit_text:
                return DirectAction(handled=False)
            act.forward_enter = True
            return act

        # Cursor movement / Escape / Tab -> stop tracking active word, let key pass through
        if keyval in (KEY_LEFT, KEY_RIGHT, KEY_UP, KEY_DOWN, KEY_HOME, KEY_END, KEY_ESCAPE, KEY_TAB):
            self.reset()
            return DirectAction(handled=False)

        # Any other key (e.g. digits) -> finalize word first or reset
        self.reset()
        return DirectAction(handled=False)

    def _is_word_key(self, keyval: int) -> bool:
        if ord("a") <= keyval <= ord("z") or ord("A") <= keyval <= ord("Z"):
            return True
        if keyval == ord("'") and self.buffer:
            return True
        return False

    def _finalize_word(self, suffix: str) -> DirectAction:
        res = self.transliterator.transliterate_word(self.buffer, allow_ai=False)
        chosen = res.text
        dels, add = _diff_replace(self.committed, chosen)
        self.reset()
        return DirectAction(handled=True, delete_count=dels, commit_text=add + suffix)


def build_ibus_engine_class(transliterator: HybridTransliterator):
    """Dynamically bind RuSmartTranslitIBusEngine to GI IBus.Engine."""
    import gi

    gi.require_version("IBus", "1.0")
    from gi.repository import GLib, IBus

    class RuSmartTranslitIBusEngine(IBus.Engine):
        __gtype_name__ = "RuSmartTranslitIBusEngine"

        def __init__(self) -> None:
            super().__init__()
            self._controller = InputController(transliterator)
            self._direct = DirectInputController(transliterator)
            self._lookup_table = IBus.LookupTable.new(5, 0, True, True)
            self._lookup_table.set_orientation(IBus.Orientation.VERTICAL)
            self._ai_seq = 0
            self._ai_timer_id = 0
            self._supports_preedit = True
            self._preedit_active = False
            self._last_commit_ts = 0.0

        def do_set_capabilities(self, caps: int) -> None:
            # XWayland XIM clients (e.g. Electron --ozone-platform=x11 via ibus-x11)
            # report only PREEDIT_TEXT|FOCUS (0x9) and corrupt inline preedit updates.
            # For those clients, use auxiliary_text + clean commit_text instead.
            is_basic_xim = caps == (IBus.Capabilite.PREEDIT_TEXT | IBus.Capabilite.FOCUS)
            self._supports_preedit = bool(caps & IBus.Capabilite.PREEDIT_TEXT) and not is_basic_xim
            logger.debug(
                "set_capabilities caps=%#x xim=%s preedit=%s direct=%s",
                caps,
                is_basic_xim,
                self._supports_preedit,
                transliterator.config.direct_mode,
            )

        def do_process_key_event(self, keyval: int, keycode: int, state: int) -> bool:
            if transliterator.config.direct_mode:
                action = self._direct.process_key(keyval, state)
                logger.debug(
                    "direct key=%#x state=%#x handled=%s del=%d commit=%r buf=%r",
                    keyval,
                    state,
                    action.handled,
                    action.delete_count,
                    action.commit_text,
                    self._direct.buffer,
                )
                if not action.handled:
                    return False
                self._apply_direct_action(action)
                return True

            action = self._controller.process_key(keyval, state)
            logger.debug(
                "key keyval=%#x state=%#x handled=%s buf=%r preedit=%r commit=%r",
                keyval,
                state,
                action.handled,
                self._controller.buffer,
                action.preedit_text,
                action.commit_text,
            )
            if not action.handled:
                return False
            self._cancel_ai_timer()
            self._apply_action(action)
            if action.request_ai_word:
                draft = action.candidates[0].text if action.candidates else ""
                self._schedule_ai_rescue(action.request_ai_word, draft)
            return True

        def _apply_direct_action(self, action: DirectAction) -> None:
            self._last_commit_ts = time.monotonic()
            if action.delete_count > 0:
                for _ in range(action.delete_count):
                    self.forward_key_event(IBus.KEY_BackSpace, EVDEV_KEY_BACKSPACE, 0)
                    self.forward_key_event(
                        IBus.KEY_BackSpace,
                        EVDEV_KEY_BACKSPACE,
                        IBus.ModifierType.RELEASE_MASK,
                    )
                if action.commit_text or action.forward_enter:
                    # Short delay so Electron/X11 processes BackSpaces before commit_text
                    time.sleep(0.015)
            if action.commit_text:
                self.commit_text(IBus.Text.new_from_string(action.commit_text))
            if action.forward_enter:
                time.sleep(0.012)
                self.forward_key_event(IBus.KEY_Return, EVDEV_KEY_ENTER, 0)
                self.forward_key_event(
                    IBus.KEY_Return,
                    EVDEV_KEY_ENTER,
                    IBus.ModifierType.RELEASE_MASK,
                )

        def do_focus_out(self) -> None:
            self.do_focus_out_id("")

        def do_focus_out_id(self, object_path: str) -> None:
            logger.debug("focus_out_id path=%r buf=%r", object_path, self._controller.buffer)
            self._direct.reset()
            if self._controller.buffer or self._preedit_active:
                self._controller.reset()
                self._clear_preedit()
                self.hide_auxiliary_text()
                self.hide_lookup_table()

        def do_reset(self) -> None:
            since_commit = time.monotonic() - self._last_commit_ts
            logger.debug(
                "reset buf=%r direct_buf=%r preedit_active=%s since_commit=%.3fs",
                self._controller.buffer,
                self._direct.buffer,
                self._preedit_active,
                since_commit,
            )
            # Electron/Chromium apps often fire an async reset() right after commit_text().
            # Ignore that echo reset if the user has already started typing.
            if since_commit < 0.15 and (self._controller.buffer or self._direct.buffer):
                return
            self._direct.reset()
            if self._controller.buffer or self._preedit_active:
                self._cancel_ai_timer()
                self._controller.reset()
                self._clear_preedit()
                self.hide_auxiliary_text()
                self.hide_lookup_table()
            super().do_reset()

        def do_candidate_clicked(self, index: int, button: int, state: int) -> None:
            action = self._controller._commit_index(index)
            self._apply_action(action)

        def _clear_preedit(self) -> None:
            if not self._preedit_active:
                return
            self._preedit_active = False
            self.update_preedit_text_with_mode(
                IBus.Text.new_from_string(""),
                0,
                False,
                IBus.PreeditFocusMode.COMMIT,
            )

        def _apply_action(self, action: KeyAction) -> None:
            if action.commit_text is not None:
                self._last_commit_ts = time.monotonic()
                self._clear_preedit()
                self.hide_auxiliary_text()
                self.hide_lookup_table()
                self.commit_text(IBus.Text.new_from_string(action.commit_text))
                return

            if action.preedit_text:
                text = IBus.Text.new_from_string(action.preedit_text)
                if self._supports_preedit:
                    attrs = IBus.AttrList()
                    attrs.append(
                        IBus.attr_underline_new(
                            IBus.AttrUnderline.SINGLE,
                            0,
                            len(action.preedit_text),
                        )
                    )
                    text.set_attributes(attrs)
                    self._preedit_active = True
                    self.update_preedit_text_with_mode(
                        text,
                        len(action.preedit_text),
                        True,
                        IBus.PreeditFocusMode.COMMIT,
                    )
                else:
                    self.update_auxiliary_text(text, True)
            else:
                self._clear_preedit()
                self.hide_auxiliary_text()

            if action.show_lookup and action.candidates:
                self._lookup_table.clear()
                for cand in action.candidates:
                    label = f"{cand.text}  [AI]" if cand.source == "ai" else cand.text
                    self._lookup_table.append_candidate(IBus.Text.new_from_string(label))
                self._lookup_table.set_cursor_pos(action.cursor_index)
                self.update_lookup_table(self._lookup_table, True)
            else:
                self.hide_lookup_table()

        def _cancel_ai_timer(self) -> None:
            self._ai_seq += 1
            if self._ai_timer_id:
                GLib.source_remove(self._ai_timer_id)
                self._ai_timer_id = 0

        def _schedule_ai_rescue(self, latin_word: str, draft: str = "", delay_ms: int = 350) -> None:
            """Debounce local Ollama rescue so rapid typing never spams GPU inference mid-word."""
            seq = self._ai_seq

            def _fire() -> bool:
                self._ai_timer_id = 0
                if seq != self._ai_seq or self._controller.buffer != latin_word:
                    return False
                self._spawn_ai_rescue(latin_word, draft, seq)
                return False

            self._ai_timer_id = GLib.timeout_add(delay_ms, _fire)

        def _spawn_ai_rescue(self, latin_word: str, draft: str = "", seq: int | None = None) -> None:
            if seq is None:
                self._ai_seq += 1
                seq = self._ai_seq

            def _worker() -> None:
                ai_word = transliterator.ai.refine_word(
                    latin_word,
                    draft=draft,
                    timeout_ms=transliterator.config.ai_word_timeout_ms,
                )
                if (
                    not ai_word
                    or seq != self._ai_seq
                    or not transliterator._is_valid_ai_refinement(latin_word, draft, ai_word)
                ):
                    return

                def _on_main() -> bool:
                    if seq != self._ai_seq:
                        return False
                    updated = self._controller.inject_ai_candidate(latin_word, ai_word)
                    if updated is not None:
                        self._apply_action(updated)
                    return False

                GLib.idle_add(_on_main)

            threading.Thread(target=_worker, daemon=True).start()

    return RuSmartTranslitIBusEngine
