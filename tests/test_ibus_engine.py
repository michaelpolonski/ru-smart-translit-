"""Tests for IBus InputController key state machine."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ru_smart_translit.core.config import AppConfig
from ru_smart_translit.core.hybrid_engine import HybridTransliterator
from ru_smart_translit.ibus_engine.engine import (
    KEY_BACKSPACE,
    KEY_DOWN,
    KEY_ESCAPE,
    KEY_RETURN,
    KEY_SPACE,
    MOD_CONTROL,
    MOD_SHIFT,
    DirectInputController,
    InputController,
)


class TestIBusInputController(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "ibus_test.sqlite3"
        self.cfg = AppConfig(ai_mode="off")
        self.engine = HybridTransliterator(config=self.cfg, db_path=self.db_path)
        self.ctrl = InputController(self.engine)

    def tearDown(self) -> None:
        self.engine.close()
        self.tmp.cleanup()

    def _type(self, text: str):
        action = None
        for ch in text:
            action = self.ctrl.process_key(ord(ch), 0)
            self.assertTrue(action.handled)
        return action

    def test_typing_and_space_commit(self) -> None:
        action = self._type("vkluchaet")
        self.assertEqual(action.preedit_text, "включает")
        self.assertTrue(action.show_lookup)

        commit = self.ctrl.process_key(KEY_SPACE, 0)
        self.assertEqual(commit.commit_text, "включает ")
        self.assertEqual(self.ctrl.buffer, "")

    def test_shift_enter_commits_raw_latin(self) -> None:
        self._type("vkluchaet")
        commit = self.ctrl.process_key(KEY_RETURN, MOD_SHIFT)
        self.assertEqual(commit.commit_text, "vkluchaet")

    def test_backspace_and_escape(self) -> None:
        self._type("dlaa")
        action = self.ctrl.process_key(KEY_BACKSPACE, 0)
        self.assertEqual(action.preedit_text, "для")

        esc = self.ctrl.process_key(KEY_ESCAPE, 0)
        self.assertEqual(esc.preedit_text, "")
        self.assertEqual(self.ctrl.buffer, "")

    def test_candidate_navigation_and_ai_injection(self) -> None:
        self._type("vkluchaet")
        down = self.ctrl.process_key(KEY_DOWN, 0)
        self.assertEqual(down.cursor_index, 1)

        # Simulate async AI candidate arriving
        injected = self.ctrl.inject_ai_candidate("vkluchaet", "включает!")
        self.assertIsNotNone(injected)
        self.assertEqual(injected.candidates[0].text, "включает!")
        self.assertEqual(injected.candidates[0].source, "ai")

    def test_ctrl_shortcut_passthrough_when_idle(self) -> None:
        action = self.ctrl.process_key(ord("c"), MOD_CONTROL)
        self.assertFalse(action.handled)


class TestDirectContinuousController(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "direct_test.sqlite3"
        self.cfg = AppConfig(ai_mode="off", direct_mode=True)
        self.engine = HybridTransliterator(config=self.cfg, db_path=self.db_path)
        self.direct = DirectInputController(self.engine)

    def tearDown(self) -> None:
        self.engine.close()
        self.tmp.cleanup()

    def _simulate(self, keys: str) -> str:
        screen = ""
        for ch in keys:
            act = self.direct.process_key(ord(ch), 0)
            if not act.handled:
                screen += ch
                continue
            if act.delete_count:
                screen = screen[:-act.delete_count]
            screen += act.commit_text
        return screen

    def test_continuous_live_sentence_and_refinements(self) -> None:
        result = self._simulate("Sozday prilojenie, kotoroe vkluchaet dla Fedora KDE ")
        self.assertEqual(result, "Создай приложение, которое включает для Fedora KDE ")

    def test_live_digraph_and_backspace(self) -> None:
        # s -> с, h -> replaces с with ш, k -> к, o -> о, l -> л, a -> а
        screen = self._simulate("shkola")
        self.assertEqual(screen, "школа")
        # Backspace removes 'a'
        act = self.direct.process_key(KEY_BACKSPACE, 0)
        if act.delete_count:
            screen = screen[:-act.delete_count]
        screen += act.commit_text
        self.assertEqual(screen, "школ")


if __name__ == "__main__":
    unittest.main()
