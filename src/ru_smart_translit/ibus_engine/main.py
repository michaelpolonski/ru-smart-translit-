"""Entry point for the RuSmartTranslit IBus engine daemon."""

from __future__ import annotations

import argparse
import logging
import os
import sys

from ru_smart_translit.core.config import AppConfig
from ru_smart_translit.core.hybrid_engine import HybridTransliterator
from ru_smart_translit.ibus_engine.engine import build_ibus_engine_class

ENGINE_NAME = "ru-smart-translit"
COMPONENT_NAME = "org.freedesktop.IBus.RuSmartTranslit"


def run_ibus_engine(exec_by_ibus: bool = True) -> None:
    import gi

    gi.require_version("IBus", "1.0")
    from gi.repository import GLib, GObject, IBus

    IBus.init()
    config = AppConfig.load()
    transliterator = HybridTransliterator(config=config)
    engine_cls = build_ibus_engine_class(transliterator)

    bus = IBus.Bus()
    if not bus.is_connected():
        logging.error("Cannot connect to IBus daemon. Is ibus-daemon running?")
        sys.exit(1)

    mainloop = GLib.MainLoop()
    bus.connect("disconnected", lambda _b: mainloop.quit())

    factory = IBus.Factory.new(bus.get_connection())
    factory.add_engine(ENGINE_NAME, GObject.type_from_name(engine_cls.__gtype_name__))

    if exec_by_ibus:
        bus.request_name(COMPONENT_NAME, 0)
    else:
        component = IBus.Component.new(
            COMPONENT_NAME,
            "RuSmartTranslit Intelligent Russian Transliteration",
            "0.1.0",
            "MIT",
            "RuSmartTranslit",
            "",
            "",
            "ru-smart-translit",
        )
        engine_desc = IBus.EngineDesc.new(
            ENGINE_NAME,
            "Russian (Smart AI Translit)",
            "Intelligent offline + local Ollama AI Russian transliteration",
            "ru",
            "MIT",
            "RuSmartTranslit",
            "preferences-desktop-keyboard",
            "us",
        )
        component.add_engine(engine_desc)
        bus.register_component(component)

    try:
        mainloop.run()
    finally:
        transliterator.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="RuSmartTranslit IBus Engine")
    parser.add_argument("--ibus", action="store_true", help="Executed by IBus daemon")
    args = parser.parse_args()
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    debug_enabled = bool(os.environ.get("RU_SMART_TRANSLIT_DEBUG"))
    if debug_enabled:
        try:
            handlers.append(logging.FileHandler("/tmp/ru-smart-translit-debug.log", mode="a", encoding="utf-8"))
        except OSError:
            pass
    logging.basicConfig(
        level=logging.DEBUG if debug_enabled else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )
    run_ibus_engine(exec_by_ibus=args.ibus)


if __name__ == "__main__":
    main()
