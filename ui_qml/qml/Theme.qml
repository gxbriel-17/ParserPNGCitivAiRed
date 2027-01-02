pragma Singleton
import QtQuick

QtObject {
    id: root

    property bool darkMode: false
    property bool animationsEnabled: true

    readonly property int animFast: animationsEnabled ? 120 : 0
    readonly property int animNormal: animationsEnabled ? 180 : 0

    // Graphite navigation, neutral canvas and subtly raised work surfaces.
    readonly property color bg: darkMode ? "#191B20" : "#E5E7EA"
    readonly property color chromeBg: darkMode ? "#22252B" : "#EFF0F2"
    readonly property color surface: darkMode ? "#272A31" : "#F9FAFB"
    readonly property color surfaceSecondary: darkMode ? "#30343D" : "#ECEEF1"
    readonly property color surfaceHover: darkMode ? "#3A404B" : "#E0E3E8"
    readonly property color inputBg: darkMode ? "#22252C" : "#F0F2F4"

    readonly property color sidebarBg: darkMode ? "#191B20" : "#282C33"
    readonly property color sidebarBorder: darkMode ? "#353942" : "#383D46"
    readonly property color sidebarText: "#F2F3F5"
    readonly property color sidebarMuted: "#A9B1BF"
    readonly property color sidebarHover: "#343A44"
    readonly property color sidebarActiveBg: darkMode ? "#35435C" : "#39475F"
    readonly property color sidebarActiveText: "#FFFFFF"

    // Text & Borders
    readonly property color textPrimary: darkMode ? "#F1F3F6" : "#242830"
    readonly property color textSecondary: darkMode ? "#ADB5C3" : "#535C69"
    readonly property color border: darkMode ? "#393E48" : "#D0D4DA"
    readonly property color borderHover: darkMode ? "#4E5665" : "#AEB6C2"
    readonly property color inputBorder: darkMode ? "#454C59" : "#C4CAD2"
    readonly property color inputBorderHover: darkMode ? "#5D6677" : "#9BA4B3"
    readonly property color borderFocus: accent

    // Blue is reserved for primary actions and selected controls.
    readonly property color accent: darkMode ? "#5279D8" : "#365FB8"
    readonly property color accentHover: darkMode ? "#6088EA" : "#2C52A8"
    readonly property color accentPressed: darkMode ? "#4268C5" : "#23438E"
    readonly property color accentSoft: darkMode ? "#283650" : "#E3EAF8"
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
    readonly property string fontFamily: "Segoe UI"
    readonly property string monoFamily: "Consolas"
    readonly property int fontPageTitle: 26
    readonly property int fontSection: 18
    readonly property int fontCardTitle: 17
    readonly property int fontBody: 14
    readonly property int fontCaption: 13
}
