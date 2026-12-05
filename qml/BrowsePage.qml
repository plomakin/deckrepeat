import QtQuick 2.12
import QtQuick.Layouts 1.12
import Lomiri.Components 1.3
import Lomiri.Components.Popups 1.3

Page {
    id: browsePage
    property var appRoot
    property var palette
    property int filterDeckId: 0
    property string filterDeckName: ""

    property string statusFilter: ""   // "" | "is:due" | "is:new" | "is:suspended"
    property var notes: []
    property int pendingNoteId: 0
    property string pendingNoteTitle: ""

    function refreshNotes() {
        if (!appRoot || !appRoot.backendReady) return;
        var q = searchField.text.trim();
        if (statusFilter) {
            q = (q ? (q + " ") : "") + statusFilter;
        }
        appRoot.pyCall("search_notes", [q, filterDeckId, 300], function(items) {
            notes = items || [];
        });
    }

    Connections {
        target: appRoot
        function onCollectionUpdated() { refreshNotes(); }
    }

    Component.onCompleted: refreshNotes()

    header: PageHeader {
        id: browseHeader
        title: browsePage.filterDeckName ? ("Browse: " + browsePage.filterDeckName) : "Browse Notes"

        trailingActionBar.actions: [
            Action {
                iconName: "add"
                text: "Add Note"
                onTriggered: {
                    pageStack.push(Qt.resolvedUrl("NoteEditorPage.qml"), {
                        appRoot: appRoot,
                        palette: palette,
                        noteId: 0,
                        defaultDeckId: browsePage.filterDeckId
                    });
                }
            },
            Action {
                iconName: palette.fullScreen ? "view-collapse" : "view-expand"
                text: palette.fullScreen ? "Exit Fullscreen" : "Fullscreen"
                onTriggered: appRoot.toggleFullScreen()
            }
        ]
    }

    Rectangle {
        anchors.fill: parent
        color: palette.pageBg

        ColumnLayout {
            anchors.top: parent.top
            anchors.topMargin: browseHeader.height
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            spacing: 0

            // Search + filter bar
            Rectangle {
                Layout.fillWidth: true
                height: filterCol.implicitHeight + units.gu(2)
                color: palette.cardBg
                border.width: 1
                border.color: palette.borderSubtle

                ColumnLayout {
                    id: filterCol
                    anchors.fill: parent
                    anchors.margins: units.gu(1)
                    spacing: units.gu(0.8)

                    TextField {
                        id: searchField
                        Layout.fillWidth: true
                        placeholderText: "Search text, tag:geo, deck:Name, is:due..."
                        onTextChanged: searchTimer.restart()
                    }

                    Timer {
                        id: searchTimer
                        interval: 180
                        repeat: false
                        onTriggered: browsePage.refreshNotes()
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: units.gu(0.6)

                        Repeater {
                            model: [
                                { id: "",             label: "All" },
                                { id: "is:due",       label: "Due" },
                                { id: "is:new",       label: "New" },
                                { id: "is:suspended", label: "Suspended" }
                            ]
                            delegate: Rectangle {
                                Layout.fillWidth: true
                                height: units.gu(3.6)
                                radius: units.gu(0.8)
                                color: browsePage.statusFilter === modelData.id ? palette.accent : palette.elevatedBg

                                Label {
                                    anchors.centerIn: parent
                                    text: modelData.label
                                    fontSize: "small"
                                    font.bold: browsePage.statusFilter === modelData.id
                                    color: browsePage.statusFilter === modelData.id ? "#FFFFFF" : palette.textPrimary
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    onClicked: {
                                        browsePage.statusFilter = modelData.id;
                                        browsePage.refreshNotes();
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                Layout.margins: units.gu(1.2)
                visible: browsePage.notes.length === 0
                text: "No matching notes found."
                horizontalAlignment: Text.AlignHCenter
                color: palette.textSecondary
            }

            ListView {
                id: notesListView
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: browsePage.notes.length > 0
                clip: true
                model: browsePage.notes
                spacing: units.gu(0.6)
                topMargin: units.gu(0.8)
                bottomMargin: units.gu(2)

                delegate: ListItem {
                    width: notesListView.width
                    height: noteCard.implicitHeight + units.gu(0.4)
                    divider.visible: false

                    leadingActions: ListItemActions {
                        actions: [
                            Action {
                                iconName: "delete"
                                text: "Delete"
                                onTriggered: {
                                    browsePage.pendingNoteId = modelData.note_id;
                                    browsePage.pendingNoteTitle = modelData.sort_field;
                                    PopupUtils.open(deleteNoteConfirmComponent);
                                }
                            }
                        ]
                    }

                    trailingActions: ListItemActions {
                        actions: [
                            Action {
                                iconName: modelData.suspended ? "media-playback-start" : "media-playback-pause"
                                text: modelData.suspended ? "Unsuspend" : "Suspend"
                                onTriggered: {
                                    appRoot.pyCall("set_note_suspended", [modelData.note_id, !modelData.suspended], function() {
                                        appRoot.showToast(modelData.suspended ? "Note unsuspended" : "Note suspended", false);
                                    });
                                }
                            }
                        ]
                    }

                    onClicked: {
                        pageStack.push(Qt.resolvedUrl("NoteEditorPage.qml"), {
                            appRoot: appRoot,
                            palette: palette,
                            noteId: modelData.note_id,
                            defaultDeckId: browsePage.filterDeckId
                        });
                    }

                    Rectangle {
                        id: noteCard
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.leftMargin: units.gu(1.2)
                        anchors.rightMargin: units.gu(1.2)
                        anchors.verticalCenter: parent.verticalCenter
                        implicitHeight: noteCol.implicitHeight + units.gu(1.8)
                        radius: units.gu(1.0)
                        color: palette.cardBg
                        border.width: 1
                        border.color: modelData.suspended ? palette.warningColor : palette.borderSubtle
                        opacity: modelData.suspended ? 0.72 : 1.0

                        ColumnLayout {
                            id: noteCol
                            anchors.fill: parent
                            anchors.margins: units.gu(1.0)
                            spacing: units.gu(0.3)

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: units.gu(0.6)

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.sort_field
                                    fontSize: "medium"
                                    font.bold: true
                                    color: palette.textPrimary
                                    elide: Text.ElideRight
                                }
                                Rectangle {
                                    visible: !!modelData.suspended
                                    width: suspLbl.implicitWidth + units.gu(1)
                                    height: units.gu(2.4)
                                    radius: units.gu(0.6)
                                    color: palette.warningColor
                                    Label {
                                        id: suspLbl
                                        anchors.centerIn: parent
                                        text: "SUSPENDED"
                                        fontSize: "x-small"
                                        font.bold: true
                                        color: "#FFFFFF"
                                    }
                                }
                            }

                            Label {
                                Layout.fillWidth: true
                                visible: (modelData.second_field || "").length > 0
                                text: modelData.second_field
                                fontSize: "small"
                                color: palette.textSecondary
                                elide: Text.ElideRight
                            }

                            Label {
                                Layout.fillWidth: true
                                text: modelData.deck + "  •  " + modelData.notetype + " (" + modelData.cards + ")"
                                      + (modelData.tags ? ("  •  #" + modelData.tags.split(" ").join(" #")) : "")
                                fontSize: "x-small"
                                color: palette.textSecondary
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
        }
    }

    Component {
        id: deleteNoteConfirmComponent
        Dialog {
            id: dnDlg
            title: "Delete Note?"
            text: "Delete '" + browsePage.pendingNoteTitle + "'?"

            Button {
                text: "Delete"
                color: palette.dangerColor
                onClicked: {
                    appRoot.pyCall("delete_note", [browsePage.pendingNoteId], function() {
                        appRoot.showToast("Note deleted", false);
                    });
                    PopupUtils.close(dnDlg);
                }
            }
            Button {
                text: "Cancel"
                onClicked: PopupUtils.close(dnDlg)
            }
        }
    }
}
