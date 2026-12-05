import QtQuick 2.12
import QtQuick.Layouts 1.12
import QtMultimedia 5.12
import Lomiri.Components 1.3

Page {
    id: studyPage
    property var appRoot
    property var palette
    property int deckId: 0
    property string deckName: ""

    property bool sessionDone: false
    property bool flipped: false
    property int cardId: 0
    property int noteId: 0
    property string questionHtml: ""
    property string answerHtml: ""
    property var questionSounds: []
    property var answerSounds: []
    property var revealedHints: []
    property var counts: ({ "new": 0, "learn": 0, "review": 0 })
    property var previews: ({ "1": "<1m", "2": "6m", "3": "10m", "4": "4d" })
    property string nextLearningIn: ""
    property string cardDeckName: ""
    property string cardTags: ""
    property real cardShownMs: 0
    property var lastUndo: null

    readonly property var activeSounds: flipped ? answerSounds : questionSounds

    Audio {
        id: audioPlayer
        autoPlay: false
        onError: console.log("Audio playback notice:", errorString)
    }

    function playSound(url) {
        if (!url) return;
        audioPlayer.stop();
        audioPlayer.source = url;
        audioPlayer.play();
    }

    function playSideAudio(soundsList) {
        if (palette.autoPlayAudio && soundsList && soundsList.length > 0) {
            playSound(soundsList[0]);
        }
    }

    function loadNextCard() {
        if (!appRoot || !appRoot.backendReady || deckId <= 0) return;
        audioPlayer.stop();
        flipped = false;
        revealedHints = [];
        var maxImgW = Math.max(240, Math.round(studyPage.width - units.gu(8)));
        appRoot.pyCall("next_card", [deckId, maxImgW, []], function(res) {
            if (!res || res.done) {
                sessionDone = true;
                cardId = 0;
                noteId = 0;
                counts = (res && res.counts) ? res.counts : ({ "new": 0, "learn": 0, "review": 0 });
                nextLearningIn = (res && res.next_learning_in) ? res.next_learning_in : "";
                return;
            }
            sessionDone = false;
            cardId = res.card_id || 0;
            noteId = res.note_id || 0;
            questionHtml = res.question || "";
            answerHtml = res.answer || "";
            questionSounds = res.question_sounds || [];
            answerSounds = res.answer_sounds || [];
            counts = res.counts || ({ "new": 0, "learn": 0, "review": 0 });
            previews = res.previews || ({ "1": "<1m", "2": "6m", "3": "10m", "4": "4d" });
            cardDeckName = res.deck || deckName;
            cardTags = res.tags || "";
            cardShownMs = Date.now();
            cardScroll.contentY = 0;
            playSideAudio(questionSounds);
        });
    }

    function refreshCurrentCard() {
        if (cardId <= 0) return;
        var maxImgW = Math.max(240, Math.round(studyPage.width - units.gu(8)));
        appRoot.pyCall("render_card", [cardId, maxImgW, revealedHints], function(res) {
            if (!res) return;
            questionHtml = res.question || "";
            answerHtml = res.answer || "";
            questionSounds = res.question_sounds || [];
            answerSounds = res.answer_sounds || [];
        });
    }

    function flipCard() {
        if (sessionDone || flipped || cardId <= 0) return;
        flipped = true;
        cardScroll.contentY = 0;
        playSideAudio(answerSounds);
    }

    function rateCard(rating) {
        if (sessionDone || !flipped || cardId <= 0) return;
        var elapsedMs = Math.max(0, Math.round(Date.now() - cardShownMs));
        appRoot.pyCall("answer_card", [cardId, rating, elapsedMs], function(res) {
            if (res && res.ok) {
                lastUndo = { before: res.before, revlog_id: res.revlog_id };
            }
            loadNextCard();
        });
    }

    function undoLast() {
        if (!lastUndo) return;
        var u = lastUndo;
        lastUndo = null;
        appRoot.pyCall("undo_answer", [u.before, u.revlog_id], function() {
            appRoot.showToast("Undid last review", false);
            loadNextCard();
        });
    }

    Connections {
        target: appRoot
        function onCollectionUpdated() {
            if (!sessionDone && cardId > 0) {
                refreshCurrentCard();
            }
        }
    }

    Component.onCompleted: loadNextCard()

    Item {
        anchors.fill: parent
        focus: true
        Keys.onPressed: {
            if (event.key === Qt.Key_Space) {
                if (!studyPage.flipped && !studyPage.sessionDone) {
                    studyPage.flipCard();
                    event.accepted = true;
                } else {
                    event.accepted = false;
                }
            } else if (studyPage.flipped && !studyPage.sessionDone) {
                if (event.key === Qt.Key_1) { studyPage.rateCard(1); event.accepted = true; }
                else if (event.key === Qt.Key_2) { studyPage.rateCard(2); event.accepted = true; }
                else if (event.key === Qt.Key_3) { studyPage.rateCard(3); event.accepted = true; }
                else if (event.key === Qt.Key_4) { studyPage.rateCard(4); event.accepted = true; }
                else { event.accepted = false; }
            } else {
                event.accepted = false;
            }
        }
    }

    header: PageHeader {
        id: studyHeader
        title: studyPage.deckName
        subtitle: studyPage.sessionDone
                  ? "Session complete"
                  : ("New " + (counts["new"] || 0) + " · Learn " + (counts.learn || 0) + " · Review " + (counts.review || 0))

        trailingActionBar.actions: [
            Action {
                iconName: "edit-undo"
                text: "Undo"
                enabled: studyPage.lastUndo !== null
                onTriggered: studyPage.undoLast()
            },
            Action {
                iconName: "edit"
                text: "Edit Note"
                enabled: !studyPage.sessionDone && studyPage.noteId > 0
                onTriggered: {
                    pageStack.push(Qt.resolvedUrl("NoteEditorPage.qml"), {
                        appRoot: appRoot,
                        palette: palette,
                        noteId: studyPage.noteId,
                        defaultDeckId: studyPage.deckId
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
            anchors.topMargin: studyHeader.height
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: units.gu(1.4)
            spacing: units.gu(1.2)

            // Remaining counts bar
            RowLayout {
                Layout.fillWidth: true
                visible: !studyPage.sessionDone
                spacing: units.gu(1)

                Label {
                    Layout.fillWidth: true
                    text: studyPage.cardDeckName + (studyPage.cardTags ? ("  •  #" + studyPage.cardTags.split(" ").join(" #")) : "")
                    fontSize: "x-small"
                    color: palette.textSecondary
                    elide: Text.ElideRight
                }

                Row {
                    spacing: units.gu(0.8)
                    Label {
                        text: counts["new"] || 0
                        fontSize: "small"
                        font.bold: true
                        color: palette.newBadge
                    }
                    Label {
                        text: counts.learn || 0
                        fontSize: "small"
                        font.bold: true
                        color: palette.learnBadge
                    }
                    Label {
                        text: counts.review || 0
                        fontSize: "small"
                        font.bold: true
                        color: palette.reviewBadge
                    }
                }
            }

            // Session Complete View
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: studyPage.sessionDone
                radius: units.gu(1.4)
                color: palette.cardBg
                border.width: 1
                border.color: palette.borderSubtle

                ColumnLayout {
                    anchors.centerIn: parent
                    width: Math.min(parent.width - units.gu(4), units.gu(42))
                    spacing: units.gu(1.6)

                    Icon {
                        Layout.alignment: Qt.AlignHCenter
                        name: "tick"
                        width: units.gu(6)
                        height: units.gu(6)
                        color: palette.successColor
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Congratulations! Deck complete."
                        fontSize: "large"
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        color: palette.textPrimary
                    }
                    Label {
                        Layout.fillWidth: true
                        text: studyPage.nextLearningIn
                              ? ("Next learning card due in " + studyPage.nextLearningIn + ".")
                              : "You have finished all due cards in this deck for now."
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
                            text: "Back to Decks"
                            color: palette.accent
                            onClicked: pageStack.pop()
                        }
                        Button {
                            Layout.fillWidth: true
                            text: "Check Again"
                            onClicked: studyPage.loadNextCard()
                        }
                    }
                }
            }

            // Flashcard Surface
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: !studyPage.sessionDone
                radius: units.gu(1.4)
                color: palette.cardBg
                border.width: 1
                border.color: palette.borderSubtle

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: units.gu(1.5)
                    spacing: units.gu(1)

                    // Side badge
                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            text: studyPage.flipped ? "ANSWER" : "QUESTION"
                            fontSize: "x-small"
                            font.bold: true
                            color: studyPage.flipped ? palette.successColor : palette.accent
                        }
                        Item { Layout.fillWidth: true }
                        Label {
                            visible: !studyPage.flipped
                            text: "Tap card or Space to flip"
                            fontSize: "x-small"
                            color: palette.textSecondary
                        }
                    }

                    Flickable {
                        id: cardScroll
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: width
                        contentHeight: Math.max(height, cardText.implicitHeight + units.gu(2))
                        clip: true

                        MouseArea {
                            width: cardScroll.width
                            height: cardScroll.contentHeight
                            onClicked: {
                                if (!studyPage.flipped) {
                                    studyPage.flipCard();
                                }
                            }
                        }

                        Text {
                            id: cardText
                            width: cardScroll.width - units.gu(1)
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: units.gu(1)
                            text: studyPage.flipped ? studyPage.answerHtml : studyPage.questionHtml
                            textFormat: Text.RichText
                            wrapMode: Text.WordWrap
                            horizontalAlignment: Text.AlignHCenter
                            color: palette.textPrimary
                            font.pixelSize: units.dp(20)
                            lineHeight: 1.35
                            onLinkActivated: {
                                if (link && link.indexOf("hint:") === 0) {
                                    var idx = parseInt(link.slice(5), 10);
                                    if (!isNaN(idx)) {
                                        var next = studyPage.revealedHints.slice();
                                        if (next.indexOf(idx) < 0) next.push(idx);
                                        studyPage.revealedHints = next;
                                        studyPage.refreshCurrentCard();
                                    }
                                }
                            }
                        }
                    }

                    // Audio buttons for [sound:...]
                    Flow {
                        Layout.fillWidth: true
                        visible: studyPage.activeSounds && studyPage.activeSounds.length > 0
                        spacing: units.gu(0.8)

                        Repeater {
                            model: studyPage.activeSounds || []
                            delegate: Button {
                                height: units.gu(4.2)
                                iconName: "audio-volume-high"
                                text: "Play Audio " + (index + 1)
                                onClicked: studyPage.playSound(modelData)
                            }
                        }
                    }
                }
            }

            // Bottom Action Bar: Show Answer OR 4 Rating Buttons
            Item {
                Layout.fillWidth: true
                visible: !studyPage.sessionDone
                height: units.gu(7.4)

                Button {
                    anchors.fill: parent
                    visible: !studyPage.flipped
                    text: "Show Answer"
                    color: palette.accent
                    onClicked: studyPage.flipCard()
                }

                RowLayout {
                    anchors.fill: parent
                    visible: studyPage.flipped
                    spacing: units.gu(0.8)

                    Repeater {
                        model: [
                            { rating: 1, title: "Again", col: palette.againColor, key: "1" },
                            { rating: 2, title: "Hard",  col: palette.hardColor,  key: "2" },
                            { rating: 3, title: "Good",  col: palette.goodColor,  key: "3" },
                            { rating: 4, title: "Easy",  col: palette.easyColor,  key: "4" }
                        ]
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            radius: units.gu(1.1)
                            color: modelData.col

                            ColumnLayout {
                                anchors.centerIn: parent
                                spacing: units.gu(0.2)
                                Label {
                                    Layout.alignment: Qt.AlignHCenter
                                    text: studyPage.previews[String(modelData.rating)] || ""
                                    fontSize: "x-small"
                                    color: "#FFFFFF"
                                    opacity: 0.92
                                }
                                Label {
                                    Layout.alignment: Qt.AlignHCenter
                                    text: modelData.title
                                    fontSize: "medium"
                                    font.bold: true
                                    color: "#FFFFFF"
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                onClicked: studyPage.rateCard(modelData.rating)
                            }
                        }
                    }
                }
            }
        }
    }
}
