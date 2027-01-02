import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."

Rectangle {
    id: bar
    Layout.fillWidth: true
    implicitHeight: Math.max(64, summary.implicitHeight + 24)
    radius: Theme.r12
    color: Theme.accentSoft
    border.width: 1
    border.color: Theme.inputBorder
    property int revision: 0

    function ratingText() {
        let labels = []
        let levels = [1, 2, 4, 8, 16]
        let names = ["PG", "PG-13", "R", "X", "XXX"]
        for (let i = 0; i < levels.length; ++i)
            if (controller.hasLevel(levels[i])) labels.push(names[i])
        return labels.join(", ")
    }
    Connections {
        target: controller
        function onSettingsChanged() { bar.revision++ }
    }
    RowLayout {
        anchors.fill: parent
        anchors.margins: Theme.sp12
        spacing: Theme.sp12
        ColumnLayout {
            id: summary
            Layout.fillWidth: true
            spacing: 2
            Text {
                text: "Пол, ориентация и возрастной рейтинг"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Text {
                text: controller.gender + " · " + controller.orientation + " · " + ((bar.revision >= 0) ? bar.ratingText() : "")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
        }
        AppButton {
            text: "Настроить…"
            tooltipText: "Изменить пол, ориентацию и допустимые рейтинги для обеих загрузок."
            shortcutHint: "Ctrl + Shift + F"
            onClicked: dialog.open()
        }
    }

    function openFilters() { dialog.open() }
    function isOpen() { return dialog.opened }

    AppDialog {
        id: dialog
        objectName: "quickFiltersDialog"
        heading: "Фильтры изображений"
        subtitle: "Эти настройки применяются к одиночной и пакетной загрузке."
        width: Math.min(520, Overlay.overlay ? Overlay.overlay.width - 32 : 520)
        property bool edited: false
        onOpened: edited = false
        onClosed: {
            if (edited) controller.saveSettings()
        }
        contentItem: ColumnLayout {
            spacing: Theme.sp12
            Text {
                text: "Пол персонажей"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                color: Theme.textPrimary
            }
            AppComboBox {
                Layout.fillWidth: true
                tooltipText: "Выберите пол персонажей. Неопределённые промпты зависят от строгого режима."
                model: ["Любой", "Только девушки", "Только парни"]
                currentIndex: Math.max(0, model.indexOf(controller.gender))
                onActivated: { controller.gender = currentText; dialog.edited = true }
            }
            AppSwitch {
                text: "Строгое определение пола по промпту"
                tooltipText: "При строгом режиме промпты без подтверждения выбранного пола отбрасываются."
                checked: controller.strictGender
                enabled: controller.gender !== "Любой"
                onToggled: { controller.strictGender = checked; dialog.edited = true }
            }
            Text {
                text: "Ориентация картинки"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                color: Theme.textPrimary
            }
            AppComboBox {
                Layout.fillWidth: true
                tooltipText: "Отбор по соотношению ширины и высоты изображения."
                model: ["Любая", "Портрет", "Альбом", "Квадрат"]
                currentIndex: Math.max(0, model.indexOf(controller.orientation))
                onActivated: { controller.orientation = currentText; dialog.edited = true }
            }
            Text {
                text: "Возрастной рейтинг"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontBody
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Flow {
                id: levels
                Layout.fillWidth: true
                spacing: Theme.sp8
                property int revision: 0
                Connections {
                    target: controller
                    function onSettingsChanged() { levels.revision++ }
                }
                Repeater {
                    model: [{n: 1, t: "PG"}, {n: 2, t: "PG-13"}, {n: 4, t: "R"}, {n: 8, t: "X"}, {n: 16, t: "XXX"}]
                    AppCheckBox {
                        text: modelData.t
                        tooltipText: "Разрешить изображения с рейтингом " + modelData.t + "."
                        checked: (levels.revision >= 0) && controller.hasLevel(modelData.n)
                        onToggled: { controller.setLevel(modelData.n, checked); dialog.edited = true }
                    }
                }
            }
            AppSwitch {
                text: "Проверять ранее скачанные карусели"
                tooltipText: "Перед загрузкой проверяет старые посты через API. Отключите для быстрой загрузки новых изображений."
                checked: controller.verifyExistingPosts
                onToggled: { controller.verifyExistingPosts = checked; dialog.edited = true }
            }
            AppButton {
                Layout.alignment: Qt.AlignRight
                variant: "primary"
                text: "Готово"
                onClicked: dialog.close()
            }
        }
    }
}
