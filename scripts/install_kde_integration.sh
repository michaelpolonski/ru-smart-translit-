#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${PROJECT_DIR}/src"
PACKAGING_DIR="${PROJECT_DIR}/packaging"
LOCAL_BIN="${HOME}/.local/bin"
LOCAL_APPS="${HOME}/.local/share/applications"
LOCAL_ICONS="${HOME}/.local/share/icons/hicolor/scalable/apps"
LOCAL_THEMES="${HOME}/.themes/IBus-HighContrast/gtk-3.0"
AUTOSTART_DIR="${HOME}/.config/autostart"
USER_IBUS_DIR="${HOME}/.local/share/ibus/component"
SYSTEM_IBUS_XML="/usr/share/ibus/component/ru-smart-translit.xml"
IBUS_WAYLAND_DESKTOP="${LOCAL_APPS}/ru-smart-translit-ibus-wayland.desktop"

mkdir -p "${LOCAL_BIN}" "${LOCAL_APPS}" "${LOCAL_ICONS}" "${LOCAL_THEMES}" "${AUTOSTART_DIR}" "${USER_IBUS_DIR}"

echo "[1/7] Installing RU badge icon and high-contrast IBus switcher theme..."
cp "${PACKAGING_DIR}/icons/ru-smart-translit.svg" "${LOCAL_ICONS}/ru-smart-translit.svg"
cp "${PACKAGING_DIR}/themes/IBus-HighContrast/gtk-3.0/gtk.css" "${LOCAL_THEMES}/gtk.css"

echo "[2/7] Creating launchers in ${LOCAL_BIN} (using Fedora system /usr/bin/python3)..."
cat > "${LOCAL_BIN}/ru-smart-translit-engine" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${SRC_DIR}:\${PYTHONPATH:-}"
exec /usr/bin/python3 -m ru_smart_translit.ibus_engine.main "\$@"
EOF
chmod +x "${LOCAL_BIN}/ru-smart-translit-engine"

cat > "${LOCAL_BIN}/ru-smart-translit-gui" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${SRC_DIR}:\${PYTHONPATH:-}"
exec /usr/bin/python3 -m ru_smart_translit.gui.app "\$@"
EOF
chmod +x "${LOCAL_BIN}/ru-smart-translit-gui"

echo "[3/7] Generating IBus component XML..."
IBUS_XML="${USER_IBUS_DIR}/ru-smart-translit.xml"
cat > "${IBUS_XML}" <<EOF
<?xml version="1.0" encoding="utf-8"?>
<component>
    <name>org.freedesktop.IBus.RuSmartTranslit</name>
    <description>RuSmartTranslit Intelligent Russian Transliteration</description>
    <exec>${LOCAL_BIN}/ru-smart-translit-engine --ibus</exec>
    <version>0.1.0</version>
    <author>RuSmartTranslit</author>
    <license>MIT</license>
    <homepage>https://github.com/michaelpolonski/ru-smart-translit-</homepage>
    <textdomain>ru-smart-translit</textdomain>
    <engines>
        <engine>
            <name>ru-smart-translit</name>
            <language>ru</language>
            <license>MIT</license>
            <author>RuSmartTranslit</author>
            <icon>${LOCAL_ICONS}/ru-smart-translit.svg</icon>
            <layout>us</layout>
            <longname>Russian (Smart AI Translit)</longname>
            <description>Intelligent hybrid offline + fast local Ollama AI Russian transliteration</description>
            <rank>99</rank>
            <symbol>RU</symbol>
        </engine>
    </engines>
</component>
EOF

echo "[4/7] Installing KDE Application Launcher, Autostart, and Wayland IM desktop entries..."
cat > "${LOCAL_APPS}/ru-smart-translit.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RuSmartTranslit
GenericName=Интеллектуальная русская транслитерация
Comment=Гибридная (офлайн + локальный Ollama AI) русская транслитерация для всех приложений
Exec=${LOCAL_BIN}/ru-smart-translit-gui
Icon=${LOCAL_ICONS}/ru-smart-translit.svg
Terminal=false
Categories=Utility;Qt;KDE;
StartupNotify=false
EOF

cat > "${AUTOSTART_DIR}/ru-smart-translit.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RuSmartTranslit
GenericName=Интеллектуальная русская транслитерация
Comment=Гибридная (офлайн + локальный Ollama AI) русская транслитерация для всех приложений
Exec=${LOCAL_BIN}/ru-smart-translit-gui --tray
Icon=${LOCAL_ICONS}/ru-smart-translit.svg
Terminal=false
Categories=Utility;Qt;KDE;
StartupNotify=false
EOF

cat > "${IBUS_WAYLAND_DESKTOP}" <<EOF
[Desktop Entry]
Name=IBus Wayland (RuSmartTranslit)
Exec=env GTK_THEME=IBus-HighContrast /usr/libexec/ibus-ui-gtk3 --enable-wayland-im --exec-daemon --daemon-args "--xim --panel disable --cache=none"
Type=Application
X-KDE-Wayland-VirtualKeyboard=true
Icon=ibus
NoDisplay=true
EOF

echo "[5/7] Configuring IBus engines, Alt+Shift switching, and tray indicator..."
if command -v dconf >/dev/null 2>&1; then
    if grep -q "keyboard-il" "${HOME}/.config/fcitx5/profile" 2>/dev/null; then
        dconf write /desktop/ibus/general/preload-engines "['xkb:us::eng', 'ru-smart-translit', 'xkb:il::heb']"
        echo "  -> IBus preload-engines: ['xkb:us::eng', 'ru-smart-translit', 'xkb:il::heb']"
    else
        dconf write /desktop/ibus/general/preload-engines "['xkb:us::eng', 'ru-smart-translit']"
        echo "  -> IBus preload-engines: ['xkb:us::eng', 'ru-smart-translit']"
    fi
    dconf write /desktop/ibus/general/use-system-keyboard-layout false
    dconf write /desktop/ibus/general/hotkey/triggers "['<Alt>Shift_L', '<Shift>Alt_L', '<Alt>Shift_R', '<Shift>Alt_R', '<Super>space']"
    dconf write /desktop/ibus/general/hotkey/next-engine "['Alt+Shift_L', 'Shift+Alt_L']"
    dconf write /desktop/ibus/panel/show-icon-on-systray true
    dconf write /desktop/ibus/panel/show-im-name true
    dconf write /desktop/ibus/panel/xkb-icon-rgba "'#ffffff'"
    echo "  -> IBus Alt+Shift switching + bright tray indicator configured."
fi

echo "[6/7] Configuring KDE Plasma 6 Wayland Virtual Keyboard and XKB..."
if command -v kwriteconfig6 >/dev/null 2>&1; then
    if [ -f "${HOME}/.config/kwinrc" ] && [ ! -f "${HOME}/.config/kwinrc.bak-before-rustranslit" ]; then
        cp "${HOME}/.config/kwinrc" "${HOME}/.config/kwinrc.bak-before-rustranslit"
    fi
    if [ -f "${HOME}/.config/kxkbrc" ] && [ ! -f "${HOME}/.config/kxkbrc.bak-before-rustranslit" ]; then
        cp "${HOME}/.config/kxkbrc" "${HOME}/.config/kxkbrc.bak-before-rustranslit"
    fi
    kwriteconfig6 --file kxkbrc --group Layout --key Options ""
    kwriteconfig6 --file kxkbrc --group Layout --key Use false
    echo "  -> kxkbrc XKB Alt+Shift conflict disabled (backup saved)."
fi

echo "[7/7] Registering IBus component via user IBUS_COMPONENT_PATH (no sudo required)..."
ENV_DIR="${HOME}/.config/environment.d"
mkdir -p "${ENV_DIR}"
cat > "${ENV_DIR}/ru-smart-translit.conf" <<EOF
IBUS_COMPONENT_PATH=/usr/share/ibus/component:${USER_IBUS_DIR}
XMODIFIERS=@im=ibus
ELECTRON_OZONE_PLATFORM_HINT=auto
EOF
export IBUS_COMPONENT_PATH="/usr/share/ibus/component:${USER_IBUS_DIR}"
systemctl --user set-environment \
    "IBUS_COMPONENT_PATH=${IBUS_COMPONENT_PATH}" \
    "XMODIFIERS=@im=ibus" \
    "ELECTRON_OZONE_PLATFORM_HINT=auto" 2>/dev/null || true
dbus-update-activation-environment --systemd \
    "IBUS_COMPONENT_PATH=${IBUS_COMPONENT_PATH}" \
    "XMODIFIERS=@im=ibus" \
    "ELECTRON_OZONE_PLATFORM_HINT=auto" 2>/dev/null || true
ibus write-cache >/dev/null 2>&1 || true

if pgrep -x ibus-daemon >/dev/null 2>&1; then
    ibus-daemon -r -d --xim --panel disable >/dev/null 2>&1 || true
    echo "  -> Restarted running ibus-daemon with IBUS_COMPONENT_PATH."
fi

if command -v kwriteconfig6 >/dev/null 2>&1; then
    kwriteconfig6 --notify --file kwinrc --group Wayland --key InputMethod ""
    sleep 0.5
    kwriteconfig6 --notify --file kwinrc --group Wayland --key InputMethod "${IBUS_WAYLAND_DESKTOP}"
    echo "  -> Activated IBus Wayland (with IBus-HighContrast theme) in KWin."
fi

if [ -w "/usr/share/ibus/component" ]; then
    cp "${IBUS_XML}" "${SYSTEM_IBUS_XML}"
    ibus write-cache >/dev/null 2>&1 || true
    echo "  -> Also installed ${SYSTEM_IBUS_XML}."
fi

echo ""
echo "Done! RuSmartTranslit is installed and active for Fedora 45 KDE Plasma 6 (Wayland)."
echo "  - Switch layouts with Alt+Shift (or Super+Space) -> 'Russian (Smart AI Translit)'."
echo "  - Open control app & tray icon: ${LOCAL_BIN}/ru-smart-translit-gui"
