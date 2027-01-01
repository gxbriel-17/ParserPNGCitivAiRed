pragma Singleton
import QtQuick

QtObject {
    id: root

    property bool darkMode: false
    property bool animationsEnabled: true

    readonly property int animFast: animationsEnabled ? 120 : 0
    readonly property int animNormal: animationsEnabled ? 180 : 0

    // Layered surfaces (clear contrast between sidebar, canvas, chrome, cards, and inputs)
    readonly property color bg: darkMode ? "#0F1218" : "#E8ECF3"
    readonly property color chromeBg: darkMode ? "#151923" : "#F4F6FA"
    readonly property color surface: darkMode ? "#1C212E" : "#FFFFFF"
    readonly property color surfaceSecondary: darkMode ? "#252C3D" : "#EFF2F8"
    readonly property color surfaceHover: darkMode ? "#2E374C" : "#E2E7F2"

    // Dedicated Sidebar palette (deep navy-slate anchor in both themes)
    readonly property color sidebarBg: darkMode ? "#131722" : "#1B2336"
    readonly property color sidebarBorder: darkMode ? "#262E42" : "#27314A"
    readonly property color sidebarText: "#F1F5F9"
    readonly property color sidebarMuted: "#94A3B8"
    readonly property color sidebarHover: "#25304A"
    readonly property color sidebarActiveBg: darkMode ? "#27355C" : "#2E4374"
    readonly property color sidebarActiveText: "#FFFFFF"

    // Text & Borders
    readonly property color textPrimary: darkMode ? "#F1F5F9" : "#141926"
    readonly property color textSecondary: darkMode ? "#9AA5B8" : "#525E75"
    readonly property color border: darkMode ? "#2D3548" : "#CFD7E6"
    readonly property color borderFocus: accent

    // Brand & Semantic Accents
    readonly property color accent: darkMode ? "#6E8BFF" : "#3B5BDB"
    readonly property color accentHover: darkMode ? "#849DFF" : "#2F4CC4"
    readonly property color accentPressed: darkMode ? "#5875F2" : "#263FA8"
    readonly property color accentSoft: darkMode ? "#242E4D" : "#E8EEFF"
    readonly property color success: darkMode ? "#34D399" : "#0D9488"
    readonly property color successSoft: darkMode ? "#17332A" : "#E6F7F5"
    readonly property color warning: darkMode ? "#FBBF24" : "#D97706"
    readonly property color warningSoft: darkMode ? "#362B16" : "#FEF5E7"
    readonly property color danger: darkMode ? "#F87171" : "#DC2626"
    readonly property color dangerSoft: darkMode ? "#3B1E22" : "#FDECEC"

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
