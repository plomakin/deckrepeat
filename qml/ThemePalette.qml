import QtQuick 2.12
import Qt.labs.settings 1.0

QtObject {
    id: palette

    property var settingsStore: Settings {
        category: "deckrepeat_ui"
        property string themeMode: "light"   // light | dark | amoled
        property bool fullScreen: true
        property bool autoPlayAudio: true
    }

    property string themeMode: settingsStore.themeMode
    property bool fullScreen: settingsStore.fullScreen
    property bool autoPlayAudio: settingsStore.autoPlayAudio

    function setThemeMode(m) { settingsStore.themeMode = m; }
    function setFullScreen(v) { settingsStore.fullScreen = !!v; }
    function setAutoPlayAudio(v) { settingsStore.autoPlayAudio = !!v; }

    readonly property bool isDark: themeMode === "dark" || themeMode === "amoled"

    readonly property color pageBg: themeMode === "amoled" ? "#000000"
                                  : themeMode === "dark"   ? "#11151E"
                                  : "#F7F8FA"

    readonly property color cardBg: themeMode === "amoled" ? "#0B0E14"
                                  : themeMode === "dark"   ? "#1A202C"
                                  : "#FFFFFF"

    readonly property color elevatedBg: themeMode === "amoled" ? "#141923"
                                      : themeMode === "dark"   ? "#242B3A"
                                      : "#ECEFF4"

    readonly property color textPrimary: themeMode === "amoled" ? "#F1F5F9"
                                       : themeMode === "dark"   ? "#E2E8F0"
                                       : "#111827"

    readonly property color textSecondary: themeMode === "amoled" ? "#94A3B8"
                                         : themeMode === "dark"   ? "#94A3B8"
                                         : "#6B7280"

    readonly property color borderSubtle: themeMode === "amoled" ? "#1E2533"
                                        : themeMode === "dark"   ? "#2D3748"
                                        : "#E5E7EB"

    readonly property color accent: isDark ? "#38BDF8" : "#2563EB"
    readonly property color successColor: isDark ? "#34D399" : "#059669"
    readonly property color warningColor: isDark ? "#FBBF24" : "#D97706"
    readonly property color dangerColor: isDark ? "#F87171" : "#DC2626"

    readonly property color newBadge: isDark ? "#38BDF8" : "#2563EB"
    readonly property color learnBadge: isDark ? "#FBBF24" : "#D97706"
    readonly property color reviewBadge: isDark ? "#34D399" : "#059669"

    readonly property color againColor: "#DC2626"
    readonly property color hardColor: "#D97706"
    readonly property color goodColor: "#059669"
    readonly property color easyColor: "#2563EB"

    function heatmapColor(level) {
        if (level <= 0) {
            return themeMode === "amoled" ? "#161B22"
                 : themeMode === "dark"   ? "#1F2937"
                 : "#E5E7EB";
        }
        if (level === 1) return isDark ? "#0E4429" : "#BBF7D0";
        if (level === 2) return isDark ? "#006D32" : "#4ADE80";
        if (level === 3) return isDark ? "#26A641" : "#16A34A";
        return isDark ? "#39D353" : "#15803D";
    }

    function lomiriThemeName() {
        return isDark ? "Lomiri.Components.Themes.SuruDark" : "Lomiri.Components.Themes.Ambiance";
    }
}
