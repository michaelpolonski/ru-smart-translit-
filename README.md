# RuSmartTranslit

**Интеллектуальная гибридная русская транслитерация для всех приложений на Fedora 45 KDE Plasma 6 (Wayland)**  
*Intelligent hybrid (instant offline phonetic + fast local Ollama AI) Russian transliteration IBus engine & KDE Plasma 6 app.*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform: Fedora 45 KDE Wayland](https://img.shields.io/badge/Fedora_45-KDE_Plasma_6_Wayland-2563eb.svg)](https://fedoraproject.org/spins/kde/)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](https://www.python.org/)

Печатайте латиницей в любом приложении (Firefox, Chrome, Konsole, Telegram, VS Code, Kate, LibreOffice) — **RuSmartTranslit** в реальном времени превращает транслит в грамотный русский язык, автоматически расставляя `ь`, `ъ`, `ё`, сохраняя регистр и не трогая английские термины (`Fedora`, `KDE`, `Git`, `Python`, URL, пути).

> `Sozday prilojenie, kotoroe vkluchaet intellektualnuyu transliteraciyu na russkom yazyke dla vseh prilojeniy dlya Fedora KDE 45`  
> → **Создай приложение, которое включает интеллектуальную транслитерацию на русском языке для всех приложений для Fedora KDE 45**

---

## Возможности

- **Уровень 1 — Мгновенное офлайн-ядро (< 5 мс на слово)**:
  - **Непрерывный онлайн-ввод (`direct_mode`, по умолчанию)**: каждая буква сразу печатается в поле ввода без зависаний preedit и всплывающих окон в любых приложениях (включая Electron / Hermes / XWayland / Wayland), диграфы (`sh` → `ш`, `ch` → `ч`, `ya` → `я`) склеиваются на лету, а на границе слова автоматически применяется словарь и исключения.
  - Алгоритм фонетического скелета + SQLite-словарь на **48 000+ русских словоформ**.
  - Автоподстановка `ь`/`ъ` (`semya` → `семья`, `podezd` → `подъезд`, `intellektualnuyu` → `интеллектуальную`), корректное ранжирование омофонов (`Eto` → `Это`), поддержка популярных стилей (`prilojenie` → `приложение`, `vkluchaet` → `включает`, `dla` → `для`, `chaj` → `чай`).
  - Адаптивное обучение: часто выбираемые варианты поднимаются на первое место.
- **Уровень 2 — Быстрый локальный AI (Ollama на GPU)**:
  - Подключается к локальному [Ollama](https://ollama.com/) (`qwen2.5:1.5b` / `qwen2.5:3b` или любая установленная модель) с прогревом в VRAM (`keep_alive: "30m"`) и единым `num_ctx: 1024`.
  - Коррекция с черновиком (`latin | draft ->`) и защитой корня слова от галлюцинаций.
  - Работает асинхронно без задержки печати, а также по запросу (`Ctrl+Enter`).
- **Нативная интеграция с Fedora 45 KDE Plasma 6 (Wayland)**:
  - Работает через системный **IBus** (`ibus-wayland`) без `sudo` благодаря пользовательскому `IBUS_COMPONENT_PATH` (`~/.config/environment.d/ru-smart-translit.conf`).
  - Переключение раскладок по **`Alt+Shift`** (и резервному **`Super+Space`**) с сохранением ваших раскладок (например, `US`, `RU Smart AI`, `Hebrew`).
  - Собственная синяя иконка **`RU`** в системном трее и выделенная высококонтрастная GTK3-тема **`IBus-HighContrast`** для всплывающего окна выбора раскладки (не затрагивает остальные приложения).
  - Графическое приложение на **PyQt6** с живым Playground, управлением Ollama, личным словарём и списком EN-исключений.

---

## Архитектура

```mermaid
flowchart LR
    Key["Клавиатура (любое приложение)"] --> KWin["KWin Wayland / IBus"]
    KWin --> Engine["IBus Engine (ru-smart-translit)"]

    subgraph Core["Гибридное ядро"]
        L1["Офлайн-движок (< 5 мс)\nФонетический скелет + SQLite 48k слов\n+ Авто ь/ъ + Личный словарь"]
        L2["Локальный AI (Ollama / GPU)\nЧерновая коррекция редких слов\nи фраз с защитой корня"]
    end

    Engine --> L1
    L1 -->|"Preedit + кандидаты"| KWin
    Engine -->|"Неизвестное слово / Ctrl+Enter"| L2
    L2 -->|"Уточнённый вариант"| Engine
    GUI["PyQt6 GUI + Трей KDE"] <-->|"config.json + SQLite"| Engine
```

---

## Быстрая установка на Fedora 45 KDE Plasma 6

### Предварительные требования
На Fedora 45 KDE обычно уже установлены (при необходимости поставьте через `dnf`):
```bash
sudo dnf install ibus ibus-wayland python3-ibus python3-pyqt6 python3-httpx python3-rapidfuzz
```
Для локального AI установите [Ollama](https://ollama.com/) и загрузите быструю модель (~1 ГБ VRAM):
```bash
ollama pull qwen2.5:1.5b
```

### Установка и активация (без `sudo`)
```bash
git clone https://github.com/michaelpolonski/ru-smart-translit-.git
cd ru-smart-translit-

# 1. Собрать частотный словарь (~48 000 русских слов)
/usr/bin/python3 scripts/build_dictionary.py

# 2. Установить интеграцию с KDE Plasma 6, IBus, Alt+Shift, иконку RU и контрастную тему
bash scripts/install_kde_integration.sh

# 3. Запустить приложение управления и иконку в системном трее
~/.local/bin/ru-smart-translit-gui
```

> **Совет по системному трею KDE:** встроенный виджет KDE *Keyboard Layout* показывает только XKB-раскладки, а не движки IBus. Скройте его в *ПКМ по трею → Настроить системный лоток → Элементы → Keyboard Layout → Disabled* и оставьте включённым индикатор **IBus** (показывает `en` / синий значок `RU` / `he`).

---

## Горячие клавиши

| Комбинация | Действие |
|---|---|
| `Alt + Shift` / `Super + Space` | Переключение раскладки (`US` / `Russian (Smart AI Translit)` / другие) |
| `Space` / `Enter` / знаки препинания | Подтвердить лучший русский вариант |
| `1..5` или `↑` / `↓` / `Tab` | Выбрать другой вариант из списка кандидатов |
| `Shift + Enter` | Вставить исходное слово на латинице (без транслитерации) |
| `Ctrl + Enter` | Исправить текущее слово/фразу через локальный Ollama AI |
| `Esc` | Отменить текущий ввод (preedit) |

---

## Структура проекта

```text
ru-smart-translit/
├── packaging/
│   ├── icons/ru-smart-translit.svg                      # Иконка RU для трея IBus и меню KDE
│   └── themes/IBus-HighContrast/gtk-3.0/gtk.css         # Высококонтрастная тема окна переключения IBus
├── scripts/
│   ├── build_dictionary.py                              # Сборка SQLite-словаря (~48k русских слов)
│   └── install_kde_integration.sh                       # Полная настройка Fedora 45 KDE Wayland + IBus
├── src/ru_smart_translit/
│   ├── core/
│   │   ├── builtin_vocab.py                             # Встроенный базовый словарь
│   │   ├── config.py                                    # Конфигурация (~/.config/ru-smart-translit/config.json)
│   │   ├── dictionary.py                                # SQLite-словарь с фонетическим индексом и обучением
│   │   ├── hybrid_engine.py                             # Объединённый офлайн + AI движок
│   │   ├── local_ai.py                                  # Keep-alive клиент локального Ollama
│   │   └── translit_rules.py                            # Фонетический скелет, правила и эвристики
│   ├── gui/app.py                                       # PyQt6 GUI + системный трей KDE
│   └── ibus_engine/
│       ├── engine.py                                    # IBus.Engine + машина состояний ввода
│       └── main.py                                      # Точка входа IBus-демона
├── tests/                                               # Автоматические тесты (unittest)
├── pyproject.toml
├── LICENSE
└── README.md
```

---

## Разработка и тестирование

```bash
PYTHONPATH=src /usr/bin/python3 -m unittest discover -s tests -v
```

## Лицензия

[MIT](LICENSE)
