import QtQuick 2.12
import QtQuick.Layouts 1.12
import Lomiri.Components 1.3

Page {
    id: settingsPage
    property var appRoot
    property var palette

    property string schedulerKind: "fsrs"
    property real desiredRetention: 0.90

    function loadSettings() {
        if (!appRoot || !appRoot.backendReady) return;
        appRoot.pyCall("get_settings", [], function(cfg) {
            if (!cfg) return;
            schedulerKind = cfg.scheduler || "fsrs";
            desiredRetention = cfg.desired_retention || 0.90;
            newPerDayField.text = String(cfg.default_new_per_day !== undefined ? cfg.default_new_per_day : 20);
            revPerDayField.text = String(cfg.default_rev_per_day !== undefined ? cfg.default_rev_per_day : 200);
        });
    }

    function saveSchedulerAndLimits() {
        var newLim = parseInt(newPerDayField.text, 10);
        var revLim = parseInt(revPerDayField.text, 10);
        if (isNaN(newLim) || newLim < 0) newLim = 20;
        if (isNaN(revLim) || revLim < 0) revLim = 200;
        appRoot.pyCall("save_settings", [{
            scheduler: schedulerKind,
            desired_retention: desiredRetention,
            default_new_per_day: newLim,
            default_rev_per_day: revLim,
            apply_limits_to_all: true
        }], function() {
            appRoot.showToast("Scheduler and daily limits saved", false);
        });
    }

    Component.onCompleted: loadSettings()

    header: PageHeader {
        id: settingsHeader
        title: "Settings"
    }

    Rectangle {
        anchors.fill: parent
        color: palette.pageBg

        Flickable {
            anchors.top: parent.top
            anchors.topMargin: settingsHeader.height
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            contentWidth: width
            contentHeight: formCol.implicitHeight + units.gu(6)
            clip: true

            ColumnLayout {
                id: formCol
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(parent.width - units.gu(3), units.gu(68))
                y: units.gu(1.8)
                spacing: units.gu(1.6)

                // Spaced-Repetition Scheduler
                Label {
                    text: "Spaced-Repetition Scheduler"
                    fontSize: "large"
                    font.bold: true
                    color: palette.textPrimary
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: units.gu(1)

                    Repeater {
                        model: [
                            { id: "fsrs", label: "FSRS-5 (Recommended)" },
                            { id: "sm2",  label: "Classic SM-2" }
                        ]
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            height: units.gu(4.6)
                            radius: units.gu(1.0)
                            color: settingsPage.schedulerKind === modelData.id ? palette.accent : palette.elevatedBg

                            Label {
                                anchors.centerIn: parent
                                text: modelData.label
                                fontSize: "small"
                                font.bold: settingsPage.schedulerKind === modelData.id
                                color: settingsPage.schedulerKind === modelData.id ? "#FFFFFF" : palette.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: settingsPage.schedulerKind = modelData.id
                            }
                        }
                    }
                }

                // Desired Retention (FSRS)
                RowLayout {
                    Layout.fillWidth: true
                    visible: settingsPage.schedulerKind === "fsrs"
                    spacing: units.gu(1)

                    Label {
                        Layout.fillWidth: true
                        text: "FSRS desired retention: " + Math.round(settingsPage.desiredRetention * 100) + "%"
                        color: palette.textPrimary
                    }
                    Button {
                        text: "-"
                        width: units.gu(5)
                        onClicked: {
                            settingsPage.desiredRetention = Math.max(0.75, Math.round((settingsPage.desiredRetention - 0.01) * 100) / 100);
                        }
                    }
                    Button {
                        text: "+"
                        width: units.gu(5)
                        onClicked: {
                            settingsPage.desiredRetention = Math.min(0.97, Math.round((settingsPage.desiredRetention + 0.01) * 100) / 100);
                        }
                    }
                }

                // Daily Limits
                RowLayout {
                    Layout.fillWidth: true
                    spacing: units.gu(1)

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: units.gu(0.4)
                        Label {
                            text: "New cards / day"
                            fontSize: "small"
                            color: palette.textSecondary
                        }
                        TextField {
                            id: newPerDayField
                            Layout.fillWidth: true
                            inputMethodHints: Qt.ImhDigitsOnly
                            validator: IntValidator { bottom: 0; top: 9999 }
                            text: "20"
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: units.gu(0.4)
                        Label {
                            text: "Max reviews / day"
                            fontSize: "small"
                            color: palette.textSecondary
                        }
                        TextField {
                            id: revPerDayField
                            Layout.fillWidth: true
                            inputMethodHints: Qt.ImhDigitsOnly
                            validator: IntValidator { bottom: 0; top: 9999 }
                            text: "200"
                        }
                    }
                }

                Button {
                    Layout.fillWidth: true
                    text: "Save Scheduler & Limits"
                    color: palette.accent
                    onClicked: settingsPage.saveSchedulerAndLimits()
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: palette.borderSubtle }

                // Import / Export & Backups
                Label {
                    text: "Import & Export"
                    fontSize: "large"
                    font.bold: true
                    color: palette.textPrimary
                }

                Button {
                    Layout.fillWidth: true
                    text: "Import .apkg Deck or .json Backup"
                    onClicked: appRoot.openImportPicker()
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: units.gu(1)

                    Button {
                        Layout.fillWidth: true
                        text: "Export .apkg"
                        onClicked: {
                            appRoot.pyCall("export_apkg", [0], function(res) {
                                if (res && res.ok) {
                                    appRoot.showToast("Exported " + res.notes + " notes to .apkg", false);
                                    appRoot.openExportPicker(res.uri, "Share Collection (.apkg)");
                                }
                            });
                        }
                    }

                    Button {
                        Layout.fillWidth: true
                        text: "Export JSON Backup"
                        onClicked: {
                            appRoot.pyCall("export_json", [], function(res) {
                                if (res && res.ok) {
                                    appRoot.showToast("Saved backup: " + res.path, false);
                                    appRoot.openExportPicker(res.uri, "Share JSON Backup");
                                }
                            });
                        }
                    }
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: palette.borderSubtle }

                // Appearance & Display
                Label {
                    text: "Appearance & Display"
                    fontSize: "large"
                    font.bold: true
                    color: palette.textPrimary
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: units.gu(0.8)

                    Repeater {
                        model: [
                            { id: "light",  label: "Light" },
                            { id: "dark",   label: "Dark" },
                            { id: "amoled", label: "AMOLED" }
                        ]
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            height: units.gu(4.4)
                            radius: units.gu(0.9)
                            color: palette.themeMode === modelData.id ? palette.accent : palette.elevatedBg

                            Label {
                                anchors.centerIn: parent
                                text: modelData.label
                                fontSize: "small"
                                font.bold: palette.themeMode === modelData.id
                                color: palette.themeMode === modelData.id ? "#FFFFFF" : palette.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: palette.setThemeMode(modelData.id)
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        Layout.fillWidth: true
                        text: "Fullscreen mode (hide top panel edge-to-edge; F11 toggles)"
                        color: palette.textPrimary
                        wrapMode: Text.Wrap
                    }
                    Switch {
                        checked: palette.fullScreen
                        onClicked: appRoot.toggleFullScreen()
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        Layout.fillWidth: true
                        text: "Auto-play [sound:...] audio when card opens or flips"
                        color: palette.textPrimary
                        wrapMode: Text.Wrap
                    }
                    Switch {
                        checked: palette.autoPlayAudio
                        onClicked: palette.setAutoPlayAudio(checked)
                    }
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: palette.borderSubtle }

                // About
                Label {
                    text: "About DeckRepeat"
                    fontSize: "large"
                    font.bold: true
                    color: palette.textPrimary
                }

                Label {
                    Layout.fillWidth: true
                    text: "DeckRepeat v1.0.0 • MIT License\n100% offline, AppArmor-confined spaced-repetition flashcards for Ubuntu Touch 24.04.\nSupports FSRS-5 & SM-2 scheduling, Cloze & reversed cards, audio/image media, 365-day heatmap, and Anki .apkg (schema 11 & 18) import/export.\nSource: https://github.com/plomakin/deckrepeat"
                    fontSize: "small"
                    color: palette.textSecondary
                    wrapMode: Text.Wrap
                }
            }
        }
    }
}
