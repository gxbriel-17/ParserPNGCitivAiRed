import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import ".."
import "../components"

ColumnLayout {
    id: page
    objectName: "downloadPage"
    property bool advancedOpen: false
    property bool tagMode: false
    property bool showTagIds: false
    property var tagMatches: []
    property bool showApiKey: false
    signal openFilters()
    signal openBatch()
    function showQuickFilters() { quickFilters.openFilters() }
    function quickFiltersOpen() { return quickFilters.isOpen() }

    readonly property bool canStartCurrent: !controller.running && (tagMode ? controller.globalTags.trim().length > 0 : controller.urlValid)
    function startCurrentDownload() {
        if (!canStartCurrent) return
        if (tagMode) controller.startGlobalTagSearch()
        else controller.startDownload()
    }

    function focusUrlField() {
        page.tagMode = false
        urlField.forceActiveFocus()
        urlField.selectAll()
    }

    spacing: Theme.sp12

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.sp8
        Text {
            text: "Источник загрузки"
            color: Theme.textSecondary
            font.family: Theme.fontFamily
        }
        AppButton {
            text: "По ссылке на модель"
            variant: page.tagMode ? "secondary" : "primary"
            onClicked: page.tagMode = false
        }
        AppButton {
            text: "По тегам · все галереи"
            variant: page.tagMode ? "primary" : "secondary"
            onClicked: page.tagMode = true
        }
        Item { Layout.fillWidth: true }
    }

    ScrollView {
        id: scroller
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: scroller.availableWidth
            spacing: Theme.sp16

        // Page title and wrapping actions
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.sp8
            Text {
                text: page.tagMode ? "Загрузка по тегам" : "Загрузка галереи модели"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontPageTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            Text {
                Layout.fillWidth: true
                text: page.tagMode ? "Скачивание из всех галерей Civitai по выбранным тегам." : "Скачивание изображений из галереи модели или конкретной версии."
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontCaption
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }
            Flow {
                visible: !page.tagMode
                Layout.fillWidth: true
                spacing: Theme.sp8
                AppButton {
                    text: "Проверить фильтры"
                    tooltipText: "Проверить выборку без скачивания. Результат не гарантирует состав всей галереи."
                    enabled: !controller.running && controller.urlValid
                    onClicked: controller.previewFilters()
                }
                AppComboBox {
                    model: ["25", "50", "100"]
                    currentIndex: Math.max(0, model.indexOf(String(controller.previewSampleSize)))
                    onActivated: controller.previewSampleSize = Number(currentText)
                    tooltipText: "Размер выборки для проверки фильтров"
                }
                AppButton {
                    text: "Обновить коллекцию"
                    tooltipText: "Скачать недостающие изображения модели."
                    enabled: !controller.running && controller.urlValid
                    onClicked: controller.startCollectionUpdate()
                }
                AppButton {
                    text: "Проверить коллекцию"
                    tooltipText: "Проверить папку без изменения файлов."
                    enabled: !controller.running
                    onClicked: controller.startCollectionAudit()
                }
                AppButton {
                    text: "Восстановить карусели"
                    enabled: !controller.running
                    onClicked: controller.startCarouselRepair()
                }
            }
        }

        AppCard {
            visible: page.tagMode
            Layout.fillWidth: true
            SectionHeader {
                title: "Теги изображений"
                subtitle: "Найдите тег, добавьте его к выбранным и запустите скачивание из всех галерей."
            }
            RowLayout {
                Layout.fillWidth: true
                AppTextField {
                    id: tagNameField
                    Layout.fillWidth: true
                    placeholderText: "Названия или ID, например #anime #portrait"
                    onTextEdited: page.tagMatches = controller.findImageTags(text)
                    onAccepted: addTextTags()
                    function addTextTags() {
                        let error = controller.addImageTagText(text)
                        if (error.length) tagError.text = error
                        else {
                            tagError.text = ""
                            clear()
                            page.tagMatches = []
                        }
                    }
                }
                AppButton {
                    text: "Добавить точные"
                    enabled: tagNameField.text.trim().length > 0
                    onClicked: tagNameField.addTextTags()
                }
                AppButton {
                    text: controller.tagCatalogBusy ? "Обновление…" : "Расширить справочник"
                    enabled: !controller.tagCatalogBusy
                    tooltipText: "Добавить теги из следующих страниц публичной галереи"
                    onClicked: controller.refreshImageTags()
                }
            }
            Text {
                id: tagError
                visible: text.length > 0
                color: Theme.danger
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Connections {
                target: controller
                function onTagCatalogChanged() {
                    page.tagMatches = controller.findImageTags(tagNameField.text)
                }
            }
            Text {
                Layout.fillWidth: true
                visible: tagNameField.text.length > 0 && page.tagMatches.length === 0
                text: "В локальном справочнике совпадений нет. Можно расширить справочник или ввести ID."
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }
            Repeater {
                model: page.tagMatches
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: modelData.name + "  ·  #" + modelData.id
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    AppButton {
                        text: "Добавить тег"
                        onClicked: controller.addImageTag(modelData.id)
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                text: controller.tagCatalogStatus + " · Неполный локальный справочник."
                color: Theme.textSecondary
                font.pixelSize: Theme.fontCaption
                wrapMode: Text.Wrap
            }
            Text {
                text: "Выбранные теги"
                color: Theme.textPrimary
                font.weight: Font.DemiBold
            }
            Flow {
                Layout.fillWidth: true
                spacing: Theme.sp8
                Repeater {
                    model: controller.selectedImageTags
                    delegate: AppButton {
                        required property var modelData
                        text: modelData.name + "  ·  #" + modelData.id + "  ×"
                        tooltipText: "Удалить тег"
                        onClicked: controller.removeImageTag(modelData.id)
                    }
                }
                Text {
                    visible: controller.selectedImageTags.length === 0
                    text: "Пока ничего не выбрано"
                    color: Theme.textSecondary
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: "Условие"
                    color: Theme.textSecondary
                }
                AppComboBox {
                    model: ["Все теги одновременно", "Любой из тегов"]
                    currentIndex: controller.globalTagMode === "or" ? 1 : 0
                    onActivated: controller.globalTagMode = currentIndex === 1 ? "or" : "and"
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    variant: "ghost"
                    text: page.showTagIds ? "Скрыть ввод ID" : "Ввести ID вручную"
                    onClicked: page.showTagIds = !page.showTagIds
                }
            }
            AppTextField {
                Layout.fillWidth: true
                visible: page.showTagIds
                placeholderText: "ID тегов через пробел или запятую"
                text: controller.globalTags
                onTextEdited: controller.globalTags = text
            }
            RowLayout {
                Layout.fillWidth: true
                AppTextField {
                    id: queryName
                    Layout.fillWidth: true
                    placeholderText: "Имя для сохранения запроса"
                }
                AppButton {
                    text: "Сохранить запрос"
                    enabled: queryName.text.trim().length > 0 && controller.selectedImageTags.length > 0
                    onClicked: controller.saveTagQuery(queryName.text)
                }
            }
            RowLayout {
                Layout.fillWidth: true
                AppComboBox {
                    id: savedQuery
                    Layout.fillWidth: true
                    model: controller.tagQueryNames
                }
                AppButton {
                    text: "Применить"
                    enabled: savedQuery.currentIndex >= 0
                    onClicked: controller.applyTagQuery(savedQuery.currentText)
                }
                AppButton {
                    text: "Удалить"
                    enabled: savedQuery.currentIndex >= 0
                    onClicked: controller.removeTagQuery(savedQuery.currentText)
                }
            }
            Text {
                Layout.fillWidth: true
                text: "Результаты сохраняются в Tag_Search. Фильтры и папка сохранения общие."
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }
        }

        // Source card
        AppCard {
            Layout.fillWidth: true

            SectionHeader {
                title: page.tagMode ? "Папка и доступ" : "Источник"
                subtitle: page.tagMode ? "Параметры сохранения для глобального поиска." : "Поддерживаются ссылки civitai.com и civitai.red на модель или конкретную версию."
            }

            RowLayout {
                visible: !page.tagMode
                Layout.fillWidth: true
                spacing: Theme.sp8
                AppTextField {
                    id: urlField
                    Layout.fillWidth: true
                    placeholderText: "https://civitai.com/models/123456/model-name"
                    text: controller.url
                    invalid: text.length > 0 && !controller.urlValid
                    onTextEdited: controller.url = text
                }
                AppButton {
                    text: "Вставить"
                    onClicked: controller.pasteUrlFromClipboard()
                }
            }

            // Validation & detected target pill
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.sp8
                visible: !page.tagMode && controller.url.length > 0

                Rectangle {
                    radius: Theme.r8
                    color: controller.urlValid ? Theme.successSoft : Theme.dangerSoft
                    border.width: 1
                    border.color: controller.urlValid ? Theme.success : Theme.danger
                    implicitWidth: statusPillTxt.implicitWidth + Theme.sp16
                    implicitHeight: 26
                    Text {
                        id: statusPillTxt
                        anchors.centerIn: parent
                        text: controller.urlValid
                              ? ("ID модели: " + controller.detectedModelId + (controller.detectedVersionId ? "  ·  Версия: " + controller.detectedVersionId : "  ·  Все версии"))
                              : "Некорректная ссылка Civitai"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontCaption
                        font.weight: Font.Medium
                        color: controller.urlValid ? Theme.success : Theme.danger
                    }
                }

                Text {
                    visible: controller.urlValid && controller.modelTitle.length > 0
                    text: controller.modelTitle
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontBody
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: scroller.availableWidth >= 840 ? 2 : 1
                columnSpacing: Theme.sp16
                rowSpacing: Theme.sp8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp8
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Папка сохранения"
                        text: controller.outputDir
                        onTextEdited: controller.outputDir = text
                    }
                    AppButton {
                        text: "Обзор…"
                        onClicked: controller.browseOutputFolder()
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp8
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Ключ API (необязательно)"
                        echoMode: page.showApiKey ? TextInput.Normal : TextInput.Password
                        text: controller.apiKey
                        onTextEdited: controller.apiKey = text
                    }
                    AppButton {
                        text: page.showApiKey ? "Скрыть" : "Показать"
                        onClicked: page.showApiKey = !page.showApiKey
                    }
                }
            }
            StorageInfo { folder: controller.outputDir }
        }

        // Download parameters card
        AppCard {
            Layout.fillWidth: true

            SectionHeader {
                title: "Параметры загрузки"
            }

            GridLayout {
                Layout.fillWidth: true
                columns: scroller.availableWidth >= 880 ? 4 : (scroller.availableWidth >= 560 ? 2 : 1)
                columnSpacing: Theme.sp12
                rowSpacing: Theme.sp12

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Качество"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        tooltipText: "Оригинал сохраняет исходное качество. SD загружается быстрее."
                        model: ["Оригинал (HD)", "Быстрее (SD)"]
                        currentIndex: Math.max(0, model.indexOf(controller.quality))
                        onActivated: controller.quality = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Количество (0 — все)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppTextField {
                        Layout.fillWidth: true
                        tooltipText: "Количество новых основных изображений. Докачка выбранных каруселей идёт сверх лимита. 0 — без ограничения."
                        text: controller.imageLimit
                        validator: IntValidator { bottom: 0; top: 100000 }
                        onTextEdited: controller.imageLimit = text
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Сортировка"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        readonly property var values: ["Most Reactions", "Most Comments", "Most Collected", "Newest", "Oldest", "Random"]
                        model: ["По реакциям", "По комментариям", "По коллекциям", "Сначала новые", "Сначала старые", "Случайно"]
                        currentIndex: Math.max(0, values.indexOf(controller.sort))
                        onActivated: controller.sort = values[currentIndex]
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Период"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        readonly property var values: ["AllTime", "Year", "Month", "Week", "Day"]
                        model: ["За всё время", "За год", "За месяц", "За неделю", "За день"]
                        currentIndex: Math.max(0, values.indexOf(controller.period))
                        onActivated: controller.period = values[currentIndex]
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    visible: !page.tagMode
                    Text { text: "Версии модели"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Общая галерея", "Равномерно по версиям", "Сначала новые версии"]
                        currentIndex: Math.max(0, model.indexOf(controller.versionDistribution))
                        onActivated: controller.versionDistribution = currentText
                    }
                }

                AppCheckBox {
                    text: "Адаптивные потоки CDN"
                    checked: controller.adaptiveWorkers
                    onToggled: controller.adaptiveWorkers = checked
                    tooltipText: "Указанное число потоков становится верхним пределом."
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Потоки (1–16)"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        tooltipText: "Число одновременных загрузок. При ошибках сети уменьшите значение."
                        model: ["1", "2", "3", "4", "5", "6", "8", "10", "12", "16"]
                        currentIndex: Math.max(0, model.indexOf(String(controller.workers)))
                        onActivated: controller.workers = parseInt(currentText)
                    }
                }

                Item { Layout.fillWidth: true; visible: scroller.availableWidth >= 880 }
                Item { Layout.fillWidth: true; visible: scroller.availableWidth >= 880 }
            }

            // Collapsible Advanced Section
            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Theme.border
            }

            RowLayout {
                Layout.fillWidth: true
                AppButton {
                    variant: "ghost"
                    text: (page.advancedOpen ? "▾ " : "▸ ") + "Дополнительные параметры"
                    onClicked: page.advancedOpen = !page.advancedOpen
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    variant: "ghost"
                    text: "Настроить фильтры →"
                    onClicked: page.openFilters()
                }
            }

            ColumnLayout {
                id: advBox
                Layout.fillWidth: true
                spacing: Theme.sp8
                visible: page.advancedOpen

                GridLayout {
                    Layout.fillWidth: true
                    columns: scroller.availableWidth >= 780 ? 3 : 1
                    columnSpacing: Theme.sp12
                    rowSpacing: Theme.sp8

                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Base model (опционально)"
                        text: controller.baseModels
                        onTextEdited: controller.baseModels = text
                    }
                    AppTextField {
                        Layout.fillWidth: true
                        placeholderText: "Автор (username)"
                        text: controller.username
                        onTextEdited: controller.username = text
                    }
                    AppTextField {
                        Layout.fillWidth: true
                        visible: !page.tagMode
                        placeholderText: "Фильтр тегов модели · ID через запятую"
                        text: controller.tagIds
                        onTextEdited: controller.tagIds = text
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: Theme.sp16
                    AppCheckBox {
                        text: "Скачать заново"
                        checked: controller.redownload
                        onToggled: controller.redownload = checked
                    }
                    AppCheckBox {
                        text: "Начать с первой страницы"
                        checked: controller.restartScan
                        onToggled: controller.restartScan = checked
                    }
                    AppCheckBox {
                        text: "Проверять ранее скачанные посты"
                        tooltipText: "Проверяет старые карусели через API. Может занять несколько минут на модель."
                        checked: controller.verifyExistingPosts
                        onToggled: controller.verifyExistingPosts = checked
                    }
                    AppCheckBox {
                        text: "Сохранять .txt метаданные"
                        checked: controller.saveMeta
                        onToggled: controller.saveMeta = checked
                    }
                    AppCheckBox {
                        text: "Создавать ZIP после загрузки"
                        checked: controller.createZip
                        onToggled: controller.createZip = checked
                    }
                }
            }
        }

        // Quick Content Filters card (Gender, Orientation, Age Rating) directly on DownloadPage
        AppCard {
            Layout.fillWidth: true

            RowLayout {
                Layout.fillWidth: true
                SectionHeader {
                    title: "Пол, ориентация и возрастной рейтинг"
                    subtitle: "Применяются сразу при загрузке и синхронизированы с разделом «Фильтры»."
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    variant: "ghost"
                    text: "Все фильтры →"
                    onClicked: page.openFilters()
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: scroller.availableWidth >= 880 ? 3 : 1
                columnSpacing: Theme.sp12
                rowSpacing: Theme.sp8

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Пол персонажей"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Любой", "Только девушки", "Только парни"]
                        currentIndex: Math.max(0, model.indexOf(controller.gender))
                        onActivated: controller.gender = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Ориентация картинок"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    AppComboBox {
                        Layout.fillWidth: true
                        model: ["Любая", "Портрет", "Альбом", "Квадрат"]
                        currentIndex: Math.max(0, model.indexOf(controller.orientation))
                        onActivated: controller.orientation = currentText
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.sp4
                    Text { text: "Чёрные списки"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontCaption; color: Theme.textSecondary }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.sp12
                        AppCheckBox {
                            text: "ЧС промптов"
                            checked: controller.skipPromptBlacklist
                            onToggled: controller.skipPromptBlacklist = checked
                        }
                        AppCheckBox {
                            text: "ЧС авторов"
                            checked: controller.skipAuthorBlacklist
                            onToggled: controller.skipAuthorBlacklist = checked
                        }
                    }
                }
            }

            Flow {
                id: quickLevelsFlow
                Layout.fillWidth: true
                spacing: Theme.sp8
                property int refreshTick: 0
                Connections {
                    target: controller
                    function onSettingsChanged() { quickLevelsFlow.refreshTick++ }
                }
                Repeater {
                    model: [
                        { lvl: 1, label: "PG" },
                        { lvl: 2, label: "PG-13" },
                        { lvl: 4, label: "R" },
                        { lvl: 8, label: "X" },
                        { lvl: 16, label: "XXX" }
                    ]
                    delegate: Rectangle {
                        property bool active: (quickLevelsFlow.refreshTick >= 0) && controller.hasLevel(modelData.lvl)
                        radius: Theme.r12
                        color: active ? Theme.accentSoft : Theme.surfaceSecondary
                        border.width: 1
                        border.color: active ? Theme.accent : Theme.inputBorder
                        implicitWidth: qPillRow.implicitWidth + Theme.sp16
                        implicitHeight: 34
                        Behavior on color { ColorAnimation { duration: Theme.animFast } }
                        RowLayout {
                            id: qPillRow
                            anchors.centerIn: parent
                            spacing: 6
                            Rectangle {
                                width: 15
                                height: 15
                                radius: 5
                                color: active ? Theme.accent : Theme.surface
                                border.width: 1
                                border.color: active ? Theme.accent : Theme.inputBorder
                                Text {
                                    anchors.centerIn: parent
                                    text: "✓"
                                    visible: active
                                    color: "#FFFFFF"
                                    font.pixelSize: 10
                                    font.bold: true
                                }
                            }
                            Text {
                                text: modelData.label
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontBody
                                font.weight: active ? Font.DemiBold : Font.Medium
                                color: active ? Theme.accent : Theme.textPrimary
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: controller.setLevel(modelData.lvl, !active)
                        }
                    }
                }
                AppButton { text: "SFW"; implicitHeight: 34; onClicked: controller.setLevelPreset([1, 2]) }
                AppButton { text: "Без XXX"; implicitHeight: 34; onClicked: controller.setLevelPreset([1, 2, 4, 8]) }
                AppButton { text: "Все"; implicitHeight: 34; onClicked: controller.setLevelPreset([1, 2, 4, 8, 16]) }
            }
        }

        QuickFilters { id: quickFilters; Layout.fillWidth: true }

    }
    }

    // Pinned Primary CTA Row (always visible at 1280x720+)
    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.sp12

        AppButton {
            variant: "primary"
            large: true
            text: page.tagMode ? "Скачать по тегам" : (controller.createZip ? "Начать загрузку и создать ZIP" : "Скачать галерею модели")
            enabled: page.canStartCurrent
            onClicked: page.startCurrentDownload()
        }

        Text {
            text: page.tagMode
                ? ("Режим: по тегам (" + (controller.globalTags.trim() || "теги не выбраны") + ")")
                : (controller.urlValid ? "Режим: галерея модели" : "Режим: укажите ссылку на модель")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontCaption
            color: Theme.textSecondary
            elide: Text.ElideRight
            Layout.fillWidth: true
        }

        AppButton {
            text: "Пакетная загрузка"
            onClicked: page.openBatch()
        }

        AppButton {
            variant: "ghost"
            text: "Открыть папку"
            onClicked: controller.openOutputFolder()
        }
    }
}
