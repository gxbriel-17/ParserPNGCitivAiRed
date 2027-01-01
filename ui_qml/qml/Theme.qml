pragma Singleton
import QtQuick

QtObject {
    id: root

    property bool darkMode: false
    property bool animationsEnabled: true

    readonly property int animFast: animationsEnabled ? 120 : 0
    readonly property int animNormal: animationsEnabled ? 180 : 0

    // Colors — Light & Dark palettes (Section 11)
    readonly property color bg: darkMode ? "#14161B" : "#F5F6F8"
    readonly property color surface: darkMode ? "#1D2027" : "#FFFFFF"
    readonly property color surfaceSecondary: darkMode ? "#252A33" : "#F0F2F5"
    readonly property color surfaceHover: darkMode ? "#2C323D" : "#E8EBF0"
    readonly property color textPrimary: darkMode ? "#F3F4F6" : "#1C1D22"
    readonly property color textSecondary: darkMode ? "#A0A7B4" : "#777E8B"
    readonly property color border: darkMode ? "#303641" : "#E5E7EB"
    readonly property color borderFocus: accent
    readonly property color accent: darkMode ? "#819BFF" : "#5578E8"
    readonly property color accentHover: darkMode ? "#95ABFF" : "#4467D8"
    readonly property color accentPressed: darkMode ? "#6C88F0" : "#3858C4"
    readonly property color accentSoft: darkMode ? "#232B45" : "#EEF2FD"
    readonly property color success: darkMode ? "#34D399" : "#10B981"
    readonly property color successSoft: darkMode ? "#17332A" : "#ECFDF5"
    readonly property color warning: darkMode ? "#FBBF24" : "#D97706"
    readonly property color warningSoft: darkMode ? "#362B16" : "#FFFBEB"
    readonly property color danger: darkMode ? "#F87171" : "#DC2626"
    readonly property color dangerSoft: darkMode ? "#3B1E22" : "#FEF2F2"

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
