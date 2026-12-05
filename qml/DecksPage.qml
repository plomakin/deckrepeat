import QtQuick 2.12
import QtQuick.Layouts 1.12
import Lomiri.Components 1.3
import Lomiri.Components.Popups 1.3

Page {
    id: decksPage
    property var appRoot
    property var palette

    property var decks: []
    property int totalNew: 0
    property int totalLearn: 0
    property int totalReview: 0
    property int pendingDeckId: 0
    property string pendingDeckName: ""

    function refreshDecks() {
        if (!appRoot || !appRoot.backendReady) return;
        appRoot.pyCall("list_decks", [], function(items) {
            var list = items || [];
            decks = list;
            var n = 0, l = 0, r = 0;
            for (var i = 0; i < list.length; i++) {
                if (list[i].depth === 0) {
                    n += (list[i]["new"] || 0);
                    l += (list[i].learn || 0);
                    r += (list[i].review || 0);
                }
            }
            totalNew = n;
            totalLearn = l;
            totalReview = r;
        });
    }

    function openStudy(deckObj) {
        pageStack.push(Qt.resolvedUrl("StudyPage.qml"), {
            appRoot: appRoot,
            palette: palette,
            deckId: deckObj.id,
            deckName: deckObj.name
        });
    }

    function openEditor(noteId, defaultDeckId) {
        pageStack.push(Qt.resolvedUrl("NoteEditorPage.qml"), {
            appRoot: appRoot,
            palette: palette,
            noteId: noteId || 0,
            defaultDeckId: defaultDeckId || (decks.length > 0 ? decks[0].id : 0)
        });
    }

    Connections {
        target: appRoot
        function onCollectionUpdated() { refreshDecks(); }
        function onBackendReadyChanged() { if (appRoot.backendReady) refreshDecks(); }
    }

    Component.onCompleted: refreshDecks()

    header: PageHeader {
        id: decksHeader
        title: "DeckRepeat"

        trailingActionBar.actions: [
            Action {
                iconName: "add"
                text: "Add Note"
                onTriggered: decksPage.openEditor(0, 0)
            },
            Action {
                iconName: "import"
                text: "Import .apkg"
                onTriggered: appRoot.openImportPicker()
            },
            Action {
                iconName: "find"
                text: "Browse"
                onTriggered: {
                    pageStack.push(Qt.resolvedUrl("BrowsePage.qml"), {
                        appRoot: appRoot,
                        palette: palette,
                        filterDeckId: 0,
                        filterDeckName: ""
                    });
                }
            },
            Action {
                iconName: "history"
                text: "Stats"
                onTriggered: {
                    pageStack.push(Qt.resolvedUrl("StatsPage.qml"), {
                        appRoot: appRoot,
                        palette: palette
                    });
                }
            },
            Action {
                iconName: palette.fullScreen ? "view-collapse" : "view-expand"
                text: palette.fullScreen ? "Exit Fullscreen" : "Fullscreen"
                onTriggered: appRoot.toggleFullScreen()
            },
            Action {
                iconName: "settings"
                text: "Settings"
                onTriggered: {
                    pageStack.push(Qt.resolvedUrl("SettingsPage.qml"), {
                        appRoot: appRoot,
                        palette: palette
                    });
                }
            }
        ]
    }

    Rectangle {
        anchors.fill: parent
        color: palette.pageBg

        ColumnLayout {
            anchors.top: parent.top
            anchors.topMargin: decksHeader.height
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            spacing: 0

            // Top summary & quick actions bar
            Rectangle {
                Layout.fillWidth: true
                height: summaryCol.implicitHeight + units.gu(2.4)
                color: palette.cardBg
                border.width: 1
                border.color: palette.borderSubtle

                ColumnLayout {
                    id: summaryCol
                    anchors.fill: parent
                    anchors.margins: units.gu(1.2)
                    spacing: units.gu(1)

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: units.gu(1)

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: units.gu(0.2)

                            Label {
                                text: (totalNew + totalLearn + totalReview) + " cards due today"
                                fontSize: "medium"
                                font.bold: true
                                color: palette.textPrimary
                            }
                            Label {
                                text: "New: " + totalNew + "  •  Learn: " + totalLearn + "  •  Review: " + totalReview
                                fontSize: "small"
                                color: palette.textSecondary
                            }
                        }

                        Button {
                            text: "+ Deck"
                            onClicked: PopupUtils.open(newDeckDialogComponent)
                        }
                    }
                }
            }

            // Empty state
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: decks.length === 0

                ColumnLayout {
                    anchors.centerIn: parent
                    width: Math.min(parent.width - units.gu(4), units.gu(42))
                    spacing: units.gu(1.4)

                    Label {
                        Layout.fillWidth: true
                        text: "No Decks Yet"
                        fontSize: "large"
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        color: palette.textPrimary
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Create a deck, add flashcards, or import an Anki .apkg deck package."
                        fontSize: "small"
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        color: palette.textSecondary
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: units.gu(1)
                        Button {
                            Layout.fillWidth: true
                            text: "Create Deck"
                            color: palette.accent
                            onClicked: PopupUtils.open(newDeckDialogComponent)
                        }
                        Button {
                            Layout.fillWidth: true
                            text: "Import .apkg"
                            onClicked: appRoot.openImportPicker()
                        }
                    }
                }
            }

            // Deck ListView
            ListView {
                id: deckListView
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: decks.length > 0
                clip: true
                model: decks
                spacing: units.gu(0.8)
                topMargin: units.gu(1)
                bottomMargin: units.gu(2)

                delegate: ListItem {
                    id: deckRow
                    width: deckListView.width
                    height: deckCard.implicitHeight + units.gu(0.4)
                    divider.visible: false

                    leadingActions: ListItemActions {
                        actions: [
                            Action {
                                iconName: "delete"
                                text: "Delete"
                                onTriggered: {
                                    decksPage.pendingDeckId = modelData.id;
                                    decksPage.pendingDeckName = modelData.name;
                                    PopupUtils.open(deleteDeckDialogComponent);
                                }
                            }
                        ]
                    }

                    trailingActions: ListItemActions {
                        actions: [
                            Action {
                                iconName: "edit"
                                text: "Rename"
                                onTriggered: {
                                    decksPage.pendingDeckId = modelData.id;
                                    decksPage.pendingDeckName = modelData.name;
                                    PopupUtils.open(renameDeckDialogComponent);
                                }
                            },
                            Action {
                                iconName: "find"
                                text: "Browse"
                                onTriggered: {
                                    pageStack.push(Qt.resolvedUrl("BrowsePage.qml"), {
                                        appRoot: appRoot,
                                        palette: palette,
                                        filterDeckId: modelData.id,
                                        filterDeckName: modelData.name
                                    });
                                }
                            },
                            Action {
                                iconName: "share"
                                text: "Export .apkg"
                                onTriggered: {
                                    appRoot.pyCall("export_apkg", [modelData.id], function(res) {
                                        if (res && res.ok) {
                                            appRoot.openExportPicker(res.uri, "Share " + modelData.short_name + ".apkg");
                                        }
                                    });
                                }
                            }
                        ]
                    }

                    onClicked: decksPage.openStudy(modelData)

                    Rectangle {
                        id: deckCard
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.leftMargin: units.gu(1.2) + Math.min(modelData.depth || 0, 4) * units.gu(2)
                        anchors.rightMargin: units.gu(1.2)
                        anchors.verticalCenter: parent.verticalCenter
                        implicitHeight: rowLayout.implicitHeight + units.gu(2.2)
                        radius: units.gu(1.1)
                        color: palette.cardBg
                        border.width: 1
                        border.color: palette.borderSubtle

                        RowLayout {
                            id: rowLayout
                            anchors.fill: parent
                            anchors.margins: units.gu(1.2)
                            spacing: units.gu(1)

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: units.gu(0.3)

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.short_name
                                    fontSize: "medium"
                                    font.bold: true
                                    color: palette.textPrimary
                                    elide: Text.ElideRight
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: (modelData.total || 0) + " card" + (modelData.total === 1 ? "" : "s")
                                          + (modelData.depth > 0 ? ("  •  " + modelData.name) : "")
                                    fontSize: "x-small"
                                    color: palette.textSecondary
                                    elide: Text.ElideMiddle
                                }
                            }

                            // Due badges: New / Learn / Review
                            Row {
                                spacing: units.gu(0.6)

                                Rectangle {
                                    visible: (modelData["new"] || 0) > 0
                                    width: Math.max(units.gu(3.6), newLbl.implicitWidth + units.gu(1.2))
                                    height: units.gu(3.0)
                                    radius: units.gu(0.8)
                                    color: palette.newBadge
                                    Label {
                                        id: newLbl
                                        anchors.centerIn: parent
                                        text: modelData["new"]
                                        fontSize: "small"
                                        font.bold: true
                                        color: "#FFFFFF"
                                    }
                                }
                                Rectangle {
                                    visible: (modelData.learn || 0) > 0
                                    width: Math.max(units.gu(3.6), lrnLbl.implicitWidth + units.gu(1.2))
                                    height: units.gu(3.0)
                                    radius: units.gu(0.8)
                                    color: palette.learnBadge
                                    Label {
                                        id: lrnLbl
                                        anchors.centerIn: parent
                                        text: modelData.learn
                                        fontSize: "small"
                                        font.bold: true
                                        color: "#FFFFFF"
                                    }
                                }
                                Rectangle {
                                    visible: (modelData.review || 0) > 0
                                    width: Math.max(units.gu(3.6), revLbl.implicitWidth + units.gu(1.2))
                                    height: units.gu(3.0)
                                    radius: units.gu(0.8)
                                    color: palette.reviewBadge
                                    Label {
                                        id: revLbl
                                        anchors.centerIn: parent
                                        text: modelData.review
                                        fontSize: "small"
                                        font.bold: true
                                        color: "#FFFFFF"
                                    }
                                }
                                Label {
                                    visible: (modelData["new"] || 0) === 0 && (modelData.learn || 0) === 0 && (modelData.review || 0) === 0
                                    text: "Done"
                                    fontSize: "small"
                                    color: palette.successColor
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }

                            Icon {
                                name: "go-next"
                                width: units.gu(2)
                                height: units.gu(2)
                                color: palette.textSecondary
                            }
                        }
                    }
                }
            }
        }
    }

    Component {
        id: newDeckDialogComponent
        Dialog {
            id: ndDlg
            title: "Create Deck"
            text: "Use :: for nested subdecks (e.g. Languages::Spanish)."

            TextField {
                id: ndField
                width: parent.width
                placeholderText: "Deck name"
                Component.onCompleted: forceActiveFocus()
            }

            Button {
                text: "Create"
                color: palette.accent
                enabled: ndField.text.trim().length > 0
                onClicked: {
                    appRoot.pyCall("create_deck", [ndField.text.trim()], function() {
                        appRoot.showToast("Deck created", false);
                    });
                    PopupUtils.close(ndDlg);
                }
            }
            Button {
                text: "Cancel"
                onClicked: PopupUtils.close(ndDlg)
            }
        }
    }

    Component {
        id: renameDeckDialogComponent
        Dialog {
            id: rdDlg
            title: "Rename Deck"

            TextField {
                id: rdField
                width: parent.width
                text: decksPage.pendingDeckName
                Component.onCompleted: forceActiveFocus()
            }

            Button {
                text: "Save"
                color: palette.accent
                enabled: rdField.text.trim().length > 0
                onClicked: {
                    appRoot.pyCall("rename_deck", [decksPage.pendingDeckId, rdField.text.trim()], function() {
                        appRoot.showToast("Deck renamed", false);
                    });
                    PopupUtils.close(rdDlg);
                }
            }
            Button {
                text: "Cancel"
                onClicked: PopupUtils.close(rdDlg)
            }
        }
    }

    Component {
        id: deleteDeckDialogComponent
        Dialog {
            id: ddDlg
            title: "Delete Deck?"
            text: "Delete '" + decksPage.pendingDeckName + "' and all cards inside it? This cannot be undone."

            Button {
                text: "Delete Deck"
                color: palette.dangerColor
                onClicked: {
                    appRoot.pyCall("delete_deck", [decksPage.pendingDeckId], function(n) {
                        appRoot.showToast("Deleted " + (n || 0) + " card(s)", false);
                    });
                    PopupUtils.close(ddDlg);
                }
            }
            Button {
                text: "Cancel"
                onClicked: PopupUtils.close(ddDlg)
            }
        }
    }
}
