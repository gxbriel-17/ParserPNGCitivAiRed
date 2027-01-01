pragma Singleton
import QtQuick

QtObject {
    id: root

    property bool darkMode: false
    property bool animationsEnabled: true

    readonly property int animFast: animationsEnabled ? 120 : 0
    readonly property int animNormal: animationsEnabled ? 180 : 0

    // Designer layered palette: distinct cool-gray canvas, crisp cards, recessed input wells
    readonly property color bg: darkMode ? "#0D1017" : "#DFE4EE"
    readonly property color chromeBg: darkMode ? "#131722" : "#F3F5FA"
    readonly property color surface: darkMode ? "#171C28" : "#FFFFFF"
    readonly property color surfaceSecondary: darkMode ? "#22293A" : "#EAEEF6"
    readonly property color surfaceHover: darkMode ? "#2B344A" : "#DCE2EE"

    // Deep midnight-indigo sidebar
    readonly property color sidebarBg: darkMode ? "#111520" : "#171B2E"
    readonly property color sidebarBorder: darkMode ? "#22293D" : "#252B45"
    readonly property color sidebarText: "#F1F5F9"
    readonly property color sidebarMuted: "#8E99B3"
    readonly property color sidebarHover: "#222842"
    readonly property color sidebarActiveBg: darkMode ? "#282E4F" : "#2D335B"
    readonly property color sidebarActiveText: "#FFFFFF"

    // Text & Borders
    readonly property color textPrimary: darkMode ? "#F1F5F9" : "#151926"
    readonly property color textSecondary: darkMode ? "#98A4BA" : "#556078"
    readonly property color border: darkMode ? "#2B3448" : "#C8D1E2"
    readonly property color inputBorder: darkMode ? "#36425C" : "#BFC9DC"
    readonly property color borderFocus: accent

    // Brand & Semantic Accents (Indigo-Violet)
    readonly property color accent: darkMode ? "#7C8CFF" : "#5046E5"
    readonly property color accentHover: darkMode ? "#93A0FF" : "#4238CA"
    readonly property color accentPressed: darkMode ? "#6676F0" : "#372FB0"
    readonly property color accentSoft: darkMode ? "#23284A" : "#ECEBFF"
    readonly property color success: darkMode ? "#34D399" : "#0D9488"
    readonly property color successSoft: darkMode ? "#163129" : "#E3F6F3"
    readonly property color warning: darkMode ? "#FBBF24" : "#D97706"
    readonly property color warningSoft: darkMode ? "#362B16" : "#FEF3DC"
    readonly property color danger: darkMode ? "#F87171" : "#DC2626"
    readonly property color dangerSoft: darkMode ? "#3B1E22" : "#FDE8E8"

    // Spacing scale: 4 / 8 / 12 / 16 / 24 / 32
    readonly property int sp4: 4
    readonly property int sp8: 8
    readonly property int sp12: 12
    readonly property int sp16: 16
    readonly property int sp24: 24
    readonly property int sp32: 32

    // Radii: 8 / 12 / 16 / 20
    readonly property int r8: 8
    readonly property int r12: 12
    readonly property int r16: 16
    readonly property int r20: 20

    // Control sizing
    readonly property int btnHeight: 38
    readonly property int btnHeightLg: 42
    readonly property int inputHeight: 38

    // Typography
    readonly property string fontFamily: "Segoe UI Variable, Segoe UI, Inter, sans-serif"
    readonly property string monoFamily: "Cascadia Mono, Consolas, monospace"
    readonly property int fontPageTitle: 26
    readonly property int fontSection: 18
    readonly property int fontCardTitle: 15
    readonly property int fontBody: 14
    readonly property int fontCaption: 12
}
