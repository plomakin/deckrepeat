import QtQuick 2.12
import QtQuick.Layouts 1.12
import Lomiri.Components 1.3
import Lomiri.Components.Popups 1.3

Page {
    id: editorPage
    property var appRoot
    property var palette
    property int noteId: 0
    property int defaultDeckId: 0

    property var decks: []
    property var notetypes: []
    property int selectedDeckId: 0
    property string selectedDeckName: "Default"
    property int selectedNotetypeId: 0
    property string selectedNotetypeName: "Basic"
    property int selectedNotetypeKind: 0
    property var fieldNames: ["Front", "Back"]
    property var fieldValues: ["", ""]
    property int activeFieldIndex: 0
    property int nextClozeNum: 1

    function selectNotetypeById(ntid) {
        for (var i = 0; i < notetypes.length; i++) {
            var nt = notetypes[i];
            if (nt.id === ntid) {
                selectedNotetypeId = nt.id;
                selectedNotetypeName = nt.name;
                selectedNotetypeKind = nt.kind || 0;
                var newFields = nt.fields || ["Front", "Back"];
                var nextVals = [];
                for (var j = 0; j < newFields.length; j++) {
                    nextVals.push(j < fieldValues.length ? fieldValues[j] : "");
                }
                fieldValues = nextVals;
                fieldNames = newFields;
                return;
            }
        }
    }

    function selectDeckById(did) {
        for (var i = 0; i < decks.length; i++) {
            if (decks[i].id === did) {
                selectedDeckId = decks[i].id;
                selectedDeckName = decks[i].name;
                return;
            }
        }
        if (decks.length > 0) {
            selectedDeckId = decks[0].id;
            selectedDeckName = decks[0].name;
        }
    }

    function loadData() {
        if (!appRoot || !appRoot.backendReady) return;
        appRoot.pyCall("list_decks", [], function(dlist) {
            decks = dlist || [];
            appRoot.pyCall("list_notetypes", [], function(ntlist) {
                notetypes = ntlist || [];
                if (noteId > 0) {
                    appRoot.pyCall("get_note", [noteId], function(note) {
                        if (!note) return;
                        var nt = note.notetype || {};
                        selectedNotetypeId = note.notetype_id;
                        selectedNotetypeName = nt.name || "Note";
                        selectedNotetypeKind = nt.kind || 0;
                        fieldValues = note.fields ? note.fields.slice() : ["", ""];
                        fieldNames = nt.fields ? nt.fields.slice() : ["Front", "Back"];
                        tagsField.text = note.tags || "";
                        var cardDeck = (note.cards && note.cards.length > 0) ? note.cards[0].deck_id : defaultDeckId;
                        selectDeckById(cardDeck);
                    });
                } else {
                    selectDeckById(defaultDeckId > 0 ? defaultDeckId : (decks.length > 0 ? decks[0].id : 0));
                    var chosen = notetypes.length > 0 ? notetypes[0].id : 0;
                    for (var i = 0; i < notetypes.length; i++) {
                        if (notetypes[i].name === "Basic") { chosen = notetypes[i].id; break; }
                    }
                    if (chosen > 0) selectNotetypeById(chosen);
                }
            });
        });
    }

    function insertCloze() {
        var idx = Math.max(0, Math.min(activeFieldIndex, fieldValues.length - 1));
        var item = fieldRepeater.itemAt(idx);
        if (!item || !item.fieldInput) return;
        var ta = item.fieldInput;
        var txt = ta.text || "";
        var s = ta.selectionStart;
        var e = ta.selectionEnd;
        var n = nextClozeNum;
        nextClozeNum += 1;
        if (e > s) {
            var wrapped = "{{c" + n + "::" + txt.slice(s, e) + "}}";
            ta.text = txt.slice(0, s) + wrapped + txt.slice(e);
            ta.cursorPosition = s + wrapped.length;
        } else {
            var snippet = "{{c" + n + "::answer}}";
            var pos = ta.cursorPosition >= 0 ? ta.cursorPosition : txt.length;
            ta.text = txt.slice(0, pos) + snippet + txt.slice(pos);
            ta.cursorPosition = pos + snippet.length;
        }
    }

    function saveNote() {
        if (selectedDeckId <= 0 || selectedNotetypeId <= 0) {
            appRoot.showToast("Create or select a deck first", true);
            return;
        }
        var vals = [];
        for (var i = 0; i < fieldNames.length; i++) {
            var item = fieldRepeater.itemAt(i);
            vals.push(item && item.fieldInput ? item.fieldInput.text : (fieldValues[i] || ""));
        }
        var tags = tagsField.text.trim();
        if (noteId > 0) {
            appRoot.pyCall("update_note", [noteId, vals, tags, selectedDeckId], function(res) {
                if (res && res.ok) {
                    appRoot.showToast("Note updated", false);
                    pageStack.pop();
                } else {
                    appRoot.showToast("Could not update note", true);
                }
            });
        } else {
            appRoot.pyCall("add_note", [selectedNotetypeId, selectedDeckId, vals, tags], function(res) {
                if (res && res.ok) {
                    appRoot.showToast("Added " + res.card_ids.length + " card(s)", false);
                    var cleared = [];
                    for (var i = 0; i < fieldNames.length; i++) {
                        cleared.push("");
                        var item = fieldRepeater.itemAt(i);
                        if (item && item.fieldInput) item.fieldInput.text = "";
                    }
                    fieldValues = cleared;
                    nextClozeNum = 1;
                    if (fieldRepeater.count > 0 && fieldRepeater.itemAt(0).fieldInput) {
                        fieldRepeater.itemAt(0).fieldInput.forceActiveFocus();
                    }
                } else {
                    appRoot.showToast("Front field cannot be empty (or missing {{c1::...}} cloze)", true);
                }
            });
        }
    }

    Component.onCompleted: loadData()

    header: PageHeader {
        id: editorHeader
        title: editorPage.noteId > 0 ? "Edit Note" : "Add Note"

        trailingActionBar.actions: [
            Action {
                iconName: "delete"
                text: "Delete"
                visible: editorPage.noteId > 0
                enabled: editorPage.noteId > 0
                onTriggered: PopupUtils.open(deleteNoteDialogComponent)
            },
            Action {
                iconName: "ok"
                text: "Save"
                onTriggered: editorPage.saveNote()
            }
        ]
    }

    Rectangle {
        anchors.fill: parent
        color: palette.pageBg

        Flickable {
            anchors.top: parent.top
            anchors.topMargin: editorHeader.height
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
                spacing: units.gu(1.4)

                // Note Type selector
                Label {
                    text: "Note Type"
                    fontSize: "small"
                    font.bold: true
                    color: palette.textSecondary
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: units.gu(0.8)

                    Repeater {
                        model: editorPage.notetypes
                        delegate: Rectangle {
                            height: units.gu(4)
                            width: ntLbl.implicitWidth + units.gu(2.4)
                            radius: units.gu(0.9)
                            color: modelData.id === editorPage.selectedNotetypeId ? palette.accent : palette.elevatedBg
                            opacity: (editorPage.noteId > 0 && modelData.id !== editorPage.selectedNotetypeId) ? 0.45 : 1.0

                            Label {
                                id: ntLbl
                                anchors.centerIn: parent
                                text: modelData.name
                                fontSize: "small"
                                font.bold: modelData.id === editorPage.selectedNotetypeId
                                color: modelData.id === editorPage.selectedNotetypeId ? "#FFFFFF" : palette.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                enabled: editorPage.noteId === 0
                                onClicked: {
                                    editorPage.nextClozeNum = 1;
                                    editorPage.selectNotetypeById(modelData.id);
                                }
                            }
                        }
                    }
                }

                // Deck selector
                Label {
                    text: "Deck"
                    fontSize: "small"
                    font.bold: true
                    color: palette.textSecondary
                }

                Rectangle {
                    Layout.fillWidth: true
                    height: units.gu(5)
                    radius: units.gu(0.9)
                    color: palette.cardBg
                    border.width: 1
                    border.color: palette.borderSubtle

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: units.gu(1.2)
                        anchors.rightMargin: units.gu(1.2)

                        Label {
                            Layout.fillWidth: true
                            text: editorPage.selectedDeckName
                            color: palette.textPrimary
                            elide: Text.ElideMiddle
                        }
                        Icon {
                            name: "go-next"
                            width: units.gu(2)
                            height: units.gu(2)
                            color: palette.textSecondary
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        onClicked: PopupUtils.open(deckPickerDialogComponent)
                    }
                }

                // Cloze helper bar
                RowLayout {
                    Layout.fillWidth: true
                    visible: editorPage.selectedNotetypeKind === 1
                    spacing: units.gu(1)

                    Label {
                        Layout.fillWidth: true
                        text: "Use {{c1::answer}} or {{c1::answer::hint}}"
                        fontSize: "x-small"
                        color: palette.textSecondary
                        wrapMode: Text.Wrap
                    }
                    Button {
                        text: "+ Cloze c" + editorPage.nextClozeNum
                        onClicked: editorPage.insertCloze()
                    }
                }

                // Dynamic Fields
                Repeater {
                    id: fieldRepeater
                    model: editorPage.fieldNames
                    delegate: ColumnLayout {
                        property alias fieldInput: fieldArea
                        Layout.fillWidth: true
                        spacing: units.gu(0.5)

                        Label {
                            text: modelData
                            fontSize: "small"
                            font.bold: true
                            color: palette.textSecondary
                        }

                        TextArea {
                            id: fieldArea
                            Layout.fillWidth: true
                            height: units.gu(11)
                            text: index < editorPage.fieldValues.length ? editorPage.fieldValues[index] : ""
                            placeholderText: "Enter " + modelData + "..."
                            onActiveFocusChanged: {
                                if (activeFocus) editorPage.activeFieldIndex = index;
                            }
                        }
                    }
                }

                // Tags
                Label {
                    text: "Tags (space-separated)"
                    fontSize: "small"
                    font.bold: true
                    color: palette.textSecondary
                }

                TextField {
                    id: tagsField
                    Layout.fillWidth: true
                    placeholderText: "e.g. geography europe vocab"
                }

                Button {
                    Layout.fillWidth: true
                    height: units.gu(5.5)
                    text: editorPage.noteId > 0 ? "Save Changes" : "Add Note"
                    color: palette.accent
                    onClicked: editorPage.saveNote()
                }
            }
        }
    }

    Component {
        id: deckPickerDialogComponent
        Dialog {
            id: dpDlg
            title: "Choose Deck"

            Repeater {
                model: editorPage.decks
                delegate: Button {
                    text: modelData.name
                    color: modelData.id === editorPage.selectedDeckId ? palette.accent : palette.elevatedBg
                    onClicked: {
                        editorPage.selectDeckById(modelData.id);
                        PopupUtils.close(dpDlg);
                    }
                }
            }
            Button {
                text: "Cancel"
                onClicked: PopupUtils.close(dpDlg)
            }
        }
    }

    Component {
        id: deleteNoteDialogComponent
        Dialog {
            id: delDlg
            title: "Delete Note?"
            text: "Delete this note and all of its generated cards?"

            Button {
                text: "Delete Note"
                color: palette.dangerColor
                onClicked: {
                    appRoot.pyCall("delete_note", [editorPage.noteId], function() {
                        appRoot.showToast("Note deleted", false);
                        PopupUtils.close(delDlg);
                        pageStack.pop();
                    });
                }
            }
            Button {
                text: "Cancel"
                onClicked: PopupUtils.close(delDlg)
            }
        }
    }
}
