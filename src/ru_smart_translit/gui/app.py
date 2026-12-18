"""RuSmartTranslit PyQt6 GUI + KDE Plasma 6 System Tray application."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ru_smart_translit.core.config import AppConfig
from ru_smart_translit.core.hybrid_engine import HybridTransliterator
from ru_smart_translit.core.local_ai import OllamaStatus

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def make_badge_icon(label: str, bg_hex: str) -> QIcon:
    """Create a crisp system tray / window badge icon."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(bg_hex))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)
    painter.setPen(QColor("#ffffff"))
    font = QFont("Sans", 22 if len(label) <= 2 else 16, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, label)
    painter.end()
    return QIcon(pixmap)


class OllamaWorker(QThread):
    status_ready = pyqtSignal(object)
    warmup_ready = pyqtSignal(bool, float)
    phrase_ready = pyqtSignal(str, float, bool)
    pull_finished = pyqtSignal(bool, str)

    def __init__(self, transliterator: HybridTransliterator, task: str, payload: str = "") -> None:
        super().__init__()
        self.transliterator = transliterator
        self.task = task
        self.payload = payload

    def run(self) -> None:
        if self.task == "status":
            status = self.transliterator.ai.check_status()
            self.status_ready.emit(status)
        elif self.task == "warmup":
            ok, ms = self.transliterator.ai.warmup()
            self.warmup_ready.emit(ok, ms)
        elif self.task == "phrase":
            res = self.transliterator.transliterate_text(self.payload, use_ai_phrase=True)
            self.phrase_ready.emit(res.text, res.latency_ms, res.used_ai)
        elif self.task == "pull":
            ollama_bin = shutil.which("ollama") or "/usr/local/bin/ollama"
            try:
                proc = subprocess.run(
                    [ollama_bin, "pull", self.payload],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                ok = proc.returncode == 0
                msg = proc.stdout.strip() or proc.stderr.strip() or ("Готово" if ok else "Ошибка")
                self.pull_finished.emit(ok, msg)
            except Exception as exc:
                self.pull_finished.emit(False, str(exc))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("RuSmartTranslit — Интеллектуальная транслитерация для Fedora KDE 45")
        self.resize(780, 580)
        self.setWindowIcon(make_badge_icon("RU", "#2563eb"))

        self.config = AppConfig.load()
        self.engine = HybridTransliterator(config=self.config)
        self._workers: list[QThread] = []
        self._ibus_proc: subprocess.Popen | None = None

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self._build_playground_tab()
        self._build_ai_tab()
        self._build_dictionary_tab()
        self._build_integration_tab()
        self._build_tray()

        self._ensure_ibus_engine_registered()
        self._refresh_ollama_status()
        self._refresh_user_dict()
        self._update_tray_visuals()

    # ------------------------------------------------------------------
    # Tab 1: Playground & Quick Control
    # ------------------------------------------------------------------
    def _build_playground_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        top_box = QGroupBox("Состояние системы")
        top_layout = QVBoxLayout(top_box)

        row = QHBoxLayout()
        self.chk_enabled = QCheckBox("Включить интеллектуальную транслитерацию во всех приложениях")
        self.chk_enabled.setChecked(self.config.enabled)
        self.chk_enabled.toggled.connect(self._on_toggle_enabled)
        row.addWidget(self.chk_enabled)
        top_layout.addLayout(row)

        self.chk_direct = QCheckBox("Непрерывный онлайн-ввод без задержек (рекомендуется для Electron / Hermes)")
        self.chk_direct.setChecked(self.config.direct_mode)
        self.chk_direct.toggled.connect(self._on_toggle_direct)
        top_layout.addWidget(self.chk_direct)

        self.lbl_status = QLabel("Словарь: загрузка... | Локальный AI (Ollama): проверка...")
        top_layout.addWidget(self.lbl_status)
        layout.addWidget(top_box)

        test_box = QGroupBox("Живой тест транслитерации (Playground)")
        test_layout = QVBoxLayout(test_box)

        self.txt_input = QPlainTextEdit()
        self.txt_input.setPlaceholderText(
            "Введите текст транслитом, например:\n"
            "Sozday prilojenie, kotoroe vkluchaet intellektualnuyu transliteraciyu dla Fedora KDE 45"
        )
        self.txt_input.setMaximumHeight(110)
        self.txt_input.textChanged.connect(self._on_playground_changed)
        test_layout.addWidget(QLabel("Ввод латиницей:"))
        test_layout.addWidget(self.txt_input)

        self.txt_output = QPlainTextEdit()
        self.txt_output.setReadOnly(True)
        self.txt_output.setMaximumHeight(110)
        test_layout.addWidget(QLabel("Результат (мгновенный офлайн / локальный AI):"))
        test_layout.addWidget(self.txt_output)

        btn_row = QHBoxLayout()
        self.btn_ai_refine = QPushButton("Улучшить фразу через локальный AI (Ollama)")
        self.btn_ai_refine.clicked.connect(self._on_ai_refine_playground)
        self.btn_sample = QPushButton("Вставить пример")
        self.btn_sample.clicked.connect(self._insert_sample_text)
        self.lbl_latency = QLabel("Задержка: —")
        btn_row.addWidget(self.btn_ai_refine)
        btn_row.addWidget(self.btn_sample)
        btn_row.addStretch()
        btn_row.addWidget(self.lbl_latency)
        test_layout.addLayout(btn_row)

        layout.addWidget(test_box)
        self.tabs.addTab(page, "Главная и тест")

    # ------------------------------------------------------------------
    # Tab 2: Fast Local Ollama AI
    # ------------------------------------------------------------------
    def _build_ai_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        form_box = QGroupBox("Настройки локального AI (Ollama / GPU)")
        form = QFormLayout(form_box)

        self.cmb_ai_mode = QComboBox()
        self.cmb_ai_mode.addItem("Авто-гибрид (офлайн <5 мс + AI для сложных слов)", "auto")
        self.cmb_ai_mode.addItem("По горячей клавише Ctrl+Enter", "hotkey")
        self.cmb_ai_mode.addItem("Выключен (только офлайн-словарь)", "off")
        idx = self.cmb_ai_mode.findData(self.config.ai_mode)
        if idx >= 0:
            self.cmb_ai_mode.setCurrentIndex(idx)
        form.addRow("Режим AI:", self.cmb_ai_mode)

        self.edt_ollama_url = QLineEdit(self.config.ollama_url)
        form.addRow("Адрес Ollama:", self.edt_ollama_url)

        self.cmb_model = QComboBox()
        self.cmb_model.setEditable(True)
        self.cmb_model.setCurrentText(self.config.ollama_model)
        form.addRow("Модель Ollama:", self.cmb_model)

        self.cmb_style = QComboBox()
        self.cmb_style.addItem("Умный фонетический (рекомендуется)", "smart")
        self.cmb_style.addItem("ГОСТ / строгий", "gost")
        s_idx = self.cmb_style.findData(self.config.translit_style)
        if s_idx >= 0:
            self.cmb_style.setCurrentIndex(s_idx)
        form.addRow("Стиль транслита:", self.cmb_style)

        layout.addWidget(form_box)

        actions_row = QHBoxLayout()
        btn_save_ai = QPushButton("Сохранить настройки")
        btn_save_ai.clicked.connect(self._save_ai_settings)
        btn_refresh = QPushButton("Проверить Ollama")
        btn_refresh.clicked.connect(self._refresh_ollama_status)
        btn_warmup = QPushButton("Прогреть модель в VRAM")
        btn_warmup.clicked.connect(self._warmup_ollama)
        btn_pull = QPushButton("Скачать qwen2.5:1.5b (~1 ГБ)")
        btn_pull.clicked.connect(lambda: self._pull_model("qwen2.5:1.5b"))

        actions_row.addWidget(btn_save_ai)
        actions_row.addWidget(btn_refresh)
        actions_row.addWidget(btn_warmup)
        actions_row.addWidget(btn_pull)
        layout.addLayout(actions_row)

        self.lbl_ollama_info = QLabel("Статус Ollama: проверка...")
        self.lbl_ollama_info.setWordWrap(True)
        layout.addWidget(self.lbl_ollama_info)
        layout.addStretch()

        self.tabs.addTab(page, "Локальный AI")

    # ------------------------------------------------------------------
    # Tab 3: Dictionary & English Exceptions
    # ------------------------------------------------------------------
    def _build_dictionary_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        pair_box = QGroupBox("Личный словарь (обучается автоматически при выборе кандидатов)")
        pair_layout = QVBoxLayout(pair_box)

        add_row = QHBoxLayout()
        self.edt_lat = QLineEdit()
        self.edt_lat.setPlaceholderText("Латиница (напр. prilojenie)")
        self.edt_cyr = QLineEdit()
        self.edt_cyr.setPlaceholderText("Результат (напр. приложение)")
        btn_add_pair = QPushButton("Добавить")
        btn_add_pair.clicked.connect(self._add_user_pair)
        add_row.addWidget(self.edt_lat)
        add_row.addWidget(self.edt_cyr)
        add_row.addWidget(btn_add_pair)
        pair_layout.addLayout(add_row)

        self.lst_user_words = QListWidget()
        pair_layout.addWidget(self.lst_user_words)

        btn_del_pair = QPushButton("Удалить выбранную запись")
        btn_del_pair.clicked.connect(self._delete_selected_pair)
        pair_layout.addWidget(btn_del_pair)
        layout.addWidget(pair_box)

        exc_box = QGroupBox("Слова-исключения (всегда оставлять на латинице, через запятую)")
        exc_layout = QVBoxLayout(exc_box)
        self.txt_exceptions = QPlainTextEdit(", ".join(self.config.english_exceptions))
        self.txt_exceptions.setMaximumHeight(90)
        btn_save_exc = QPushButton("Сохранить список исключений")
        btn_save_exc.clicked.connect(self._save_exceptions)
        exc_layout.addWidget(self.txt_exceptions)
        exc_layout.addWidget(btn_save_exc)
        layout.addWidget(exc_box)

        self.tabs.addTab(page, "Словарь и исключения")

    # ------------------------------------------------------------------
    # Tab 4: Fedora 45 KDE Integration
    # ------------------------------------------------------------------
    def _build_integration_tab(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        info = QLabel(
            "<b>Интеграция с Fedora 45 KDE Plasma 6 (Wayland):</b><br><br>"
            "1. Приложение регистрирует системный движок <code>ru-smart-translit</code> в <b>IBus</b>.<br>"
            "2. На Wayland KWin подключает IBus через <i>Параметры системы → Клавиатура → Виртуальная клавиатура → IBus Wayland</i>.<br>"
            "3. После включения переключайте раскладку через <code>Alt+Shift</code> (или <code>Super+Space</code>) на <b>Russian (Smart AI Translit)</b>.<br><br>"
            "<b>Горячие клавиши при печати в любом приложении:</b><br>"
            "• <code>Space / Enter</code> — вставить лучший русский вариант<br>"
            "• <code>1..5</code> или <code>↑ / ↓ / Tab</code> — выбрать другой вариант из списка<br>"
            "• <code>Shift + Enter</code> — оставить исходное слово на латинице<br>"
            "• <code>Ctrl + Enter</code> — мгновенно исправить слово/фразу через локальный Ollama AI"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        btn_row = QHBoxLayout()
        btn_install = QPushButton("Настроить интеграцию с Fedora KDE 45")
        btn_install.clicked.connect(self._run_kde_integration)
        btn_expand = QPushButton("Расширить словарь русского языка")
        btn_expand.clicked.connect(self._run_dict_builder)
        btn_row.addWidget(btn_install)
        btn_row.addWidget(btn_expand)
        layout.addLayout(btn_row)

        self.txt_install_log = QPlainTextEdit()
        self.txt_install_log.setReadOnly(True)
        layout.addWidget(self.txt_install_log)

        self.tabs.addTab(page, "Интеграция KDE 45")

    # ------------------------------------------------------------------
    # System Tray
    # ------------------------------------------------------------------
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self)
        menu = QMenu()

        act_show = QAction("Открыть RuSmartTranslit", self)
        act_show.triggered.connect(self._show_window)
        menu.addAction(act_show)

        self.act_toggle = QAction("Транслитерация включена", self)
        self.act_toggle.setCheckable(True)
        self.act_toggle.setChecked(self.config.enabled)
        self.act_toggle.triggered.connect(self._on_toggle_enabled)
        menu.addAction(self.act_toggle)

        menu.addSeparator()
        act_quit = QAction("Выход", self)
        act_quit.triggered.connect(QApplication.instance().quit)
        menu.addAction(act_quit)

        self.tray.setIcon(make_badge_icon("RU", "#2563eb"))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _update_tray_visuals(self) -> None:
        if not self.config.enabled:
            icon = make_badge_icon("EN", "#64748b")
            tip = "RuSmartTranslit: Выключено (EN)"
        elif self.config.ai_mode != "off":
            icon = make_badge_icon("AI", "#2563eb")
            tip = f"RuSmartTranslit: RU + Локальный AI ({self.config.ollama_model})"
        else:
            icon = make_badge_icon("RU", "#16a34a")
            tip = "RuSmartTranslit: RU (Офлайн)"
        self.tray.setIcon(icon)
        self.tray.setToolTip(tip)
        self.setWindowIcon(icon)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible():
                self.hide()
            else:
                self._show_window()

    def _show_window(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.tray.isVisible():
            self.hide()
            event.ignore()
        else:
            self.engine.close()
            event.accept()

    # ------------------------------------------------------------------
    # Slots & Handlers
    # ------------------------------------------------------------------
    def _on_toggle_direct(self, checked: bool) -> None:
        self.config.direct_mode = checked
        self.config.save()

    def _on_toggle_enabled(self, checked: bool) -> None:
        self.config.enabled = checked
        self.config.save()
        self.chk_enabled.blockSignals(True)
        self.chk_enabled.setChecked(checked)
        self.chk_enabled.blockSignals(False)
        self.act_toggle.blockSignals(True)
        self.act_toggle.setChecked(checked)
        self.act_toggle.blockSignals(False)
        self._update_tray_visuals()

    def _insert_sample_text(self) -> None:
        self.txt_input.setPlainText(
            "Sozday prilojenie, kotoroe vkluchaet intellektualnuyu transliteraciyu "
            "NA RUSSKOM YAZYKE DLA VSEH PRILOJENIY dlya Fedora KDE 45"
        )

    def _on_playground_changed(self) -> None:
        raw = self.txt_input.toPlainText()
        res = self.engine.transliterate_text(raw, use_ai_phrase=False)
        self.txt_output.setPlainText(res.text)
        self.lbl_latency.setText(f"Офлайн: {res.latency_ms:.2f} мс")

    def _on_ai_refine_playground(self) -> None:
        raw = self.txt_input.toPlainText().strip()
        if not raw:
            return
        self.btn_ai_refine.setEnabled(False)
        self.lbl_latency.setText("Запрос к локальному Ollama...")
        worker = OllamaWorker(self.engine, "phrase", raw)
        worker.phrase_ready.connect(self._on_ai_phrase_done)
        self._start_worker(worker)

    def _on_ai_phrase_done(self, text: str, latency_ms: float, used_ai: bool) -> None:
        self.btn_ai_refine.setEnabled(True)
        self.txt_output.setPlainText(text)
        tag = f"Локальный AI ({self.config.ollama_model})" if used_ai else "Офлайн fallback"
        self.lbl_latency.setText(f"{tag}: {latency_ms:.1f} мс")

    def _save_ai_settings(self) -> None:
        self.config.ai_mode = self.cmb_ai_mode.currentData()
        self.config.ollama_url = self.edt_ollama_url.text().strip() or "http://127.0.0.1:11434"
        self.config.ollama_model = self.cmb_model.currentText().strip() or "qwen2.5:1.5b"
        self.config.translit_style = self.cmb_style.currentData()
        self.config.save()
        self.engine.reload_config(self.config)
        self._update_tray_visuals()
        self._on_playground_changed()
        QMessageBox.information(self, "Сохранено", "Настройки сохранены и применены мгновенно.")

    def _refresh_ollama_status(self) -> None:
        worker = OllamaWorker(self.engine, "status")
        worker.status_ready.connect(self._on_ollama_status)
        self._start_worker(worker)

    def _on_ollama_status(self, status: OllamaStatus) -> None:
        words_n = self.engine.dictionary.word_count()
        if status.available:
            current = self.cmb_model.currentText()
            self.cmb_model.clear()
            for m in status.models:
                self.cmb_model.addItem(m)
            if current:
                self.cmb_model.setCurrentText(current)
            models_str = ", ".join(status.models) if status.models else "нет скачанных моделей"
            self.lbl_status.setText(
                f"Словарь: {words_n} слов | Ollama: активен ({status.latency_ms:.0f} мс) | Модель: {self.config.ollama_model}"
            )
            self.lbl_ollama_info.setText(f"Ollama запущен. Установленные модели: {models_str}")
        else:
            self.lbl_status.setText(
                f"Словарь: {words_n} слов | Ollama: не запущен (работает мгновенный офлайн-режим)"
            )
            self.lbl_ollama_info.setText(
                f"Не удалось подключиться к {self.config.ollama_url}. "
                "Запустите `ollama serve` или `systemctl --user start ollama`."
            )

    def _warmup_ollama(self) -> None:
        self.lbl_ollama_info.setText(f"Прогрев модели {self.config.ollama_model} в VRAM...")
        worker = OllamaWorker(self.engine, "warmup")
        worker.warmup_ready.connect(
            lambda ok, ms: self.lbl_ollama_info.setText(
                f"Модель {self.config.ollama_model} загружена в VRAM за {ms:.0f} мс!"
                if ok
                else "Не удалось прогреть модель. Проверьте, запущен ли Ollama и скачана ли модель."
            )
        )
        self._start_worker(worker)

    def _pull_model(self, model_name: str) -> None:
        self.lbl_ollama_info.setText(f"Загрузка {model_name} через Ollama... Подождите.")
        worker = OllamaWorker(self.engine, "pull", model_name)
        worker.pull_finished.connect(self._on_pull_done)
        self._start_worker(worker)

    def _on_pull_done(self, ok: bool, msg: str) -> None:
        if ok:
            self.lbl_ollama_info.setText("Модель успешно загружена! Обновляю список...")
            self._refresh_ollama_status()
        else:
            self.lbl_ollama_info.setText(f"Ошибка загрузки: {msg}")

    def _refresh_user_dict(self) -> None:
        self.lst_user_words.clear()
        for lat, tgt, cnt in self.engine.dictionary.list_user_words():
            self.lst_user_words.addItem(f"{lat}  →  {tgt}  (×{cnt})")

    def _add_user_pair(self) -> None:
        lat = self.edt_lat.text().strip()
        cyr = self.edt_cyr.text().strip()
        if not lat or not cyr:
            return
        self.engine.dictionary.learn(lat, cyr)
        self.edt_lat.clear()
        self.edt_cyr.clear()
        self._refresh_user_dict()
        self._on_playground_changed()

    def _delete_selected_pair(self) -> None:
        item = self.lst_user_words.currentItem()
        if not item:
            return
        parts = item.text().split("  →  ")
        if len(parts) >= 2:
            lat = parts[0].strip()
            tgt = parts[1].rsplit("  (×", 1)[0].strip()
            self.engine.dictionary.delete_user_word(lat, tgt)
            self._refresh_user_dict()

    def _save_exceptions(self) -> None:
        raw = self.txt_exceptions.toPlainText()
        words = [w.strip().lower() for w in raw.replace("\n", ",").split(",") if w.strip()]
        self.config.english_exceptions = sorted(set(words))
        self.config.save()
        self.engine.reload_config(self.config)
        self._on_playground_changed()
        QMessageBox.information(self, "Сохранено", f"Сохранено {len(self.config.english_exceptions)} исключений.")

    def _run_kde_integration(self) -> None:
        script = PROJECT_ROOT / "scripts" / "install_kde_integration.sh"
        if not script.exists():
            self.txt_install_log.setPlainText(f"Скрипт не найден: {script}")
            return
        proc = subprocess.run(["bash", str(script)], capture_output=True, text=True, check=False)
        self.txt_install_log.setPlainText((proc.stdout or "") + "\n" + (proc.stderr or ""))

    def _run_dict_builder(self) -> None:
        script = PROJECT_ROOT / "scripts" / "build_dictionary.py"
        if not script.exists():
            self.txt_install_log.setPlainText(f"Скрипт не найден: {script}")
            return
        proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
        self.txt_install_log.setPlainText((proc.stdout or "") + "\n" + (proc.stderr or ""))
        self._refresh_ollama_status()

    def _ensure_ibus_engine_registered(self) -> None:
        """If IBus daemon is active and engine is not running, start and register it dynamically."""
        try:
            pg = subprocess.run(
                ["pgrep", "-f", "ru_smart_translit.ibus_engine.main"],
                capture_output=True,
                check=False,
            )
            if pg.returncode == 0:
                return
            ibus_chk = subprocess.run(
                ["pgrep", "-x", "ibus-daemon"],
                capture_output=True,
                check=False,
            )
            if ibus_chk.returncode == 0:
                self._ibus_proc = subprocess.Popen(
                    [sys.executable, "-m", "ru_smart_translit.ibus_engine.main"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except Exception:
            pass

    def _cleanup_on_quit(self) -> None:
        if self._ibus_proc is not None and self._ibus_proc.poll() is None:
            self._ibus_proc.terminate()
        self.engine.close()

    def _start_worker(self, worker: QThread) -> None:
        self._workers.append(worker)
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        worker.start()


def main() -> None:
    start_in_tray = any(arg in ("--tray", "--minimized") for arg in sys.argv[1:])
    app = QApplication(sys.argv)
    app.setApplicationName("RuSmartTranslit")
    app.setQuitOnLastWindowClosed(False)
    win = MainWindow()
    app.aboutToQuit.connect(win._cleanup_on_quit)
    if not start_in_tray:
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
