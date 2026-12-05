import QtQuick 2.12
import QtQuick.Layouts 1.12
import Lomiri.Components 1.3

Page {
    id: statsPage
    property var appRoot
    property var palette

    property int totalReviews: 0
    property int reviewsToday: 0
    property int streak: 0
    property int longestStreak: 0
    property real retentionPct: 0.0
    property var states: ({ "new": 0, "learning": 0, "review": 0, "relearning": 0, "suspended": 0, "total": 0 })
    property var heatmapCells: []
    property var forecast: []
    property int maxForecast: 1
    property string selectedDayText: "Tap a day cell to inspect"

    function refreshStats() {
        if (!appRoot || !appRoot.backendReady) return;
        appRoot.pyCall("get_stats", [365], function(st) {
            if (!st) return;
            totalReviews = st.total_reviews || 0;
            reviewsToday = st.reviews_today || 0;
            streak = st.streak || 0;
            longestStreak = st.longest_streak || 0;
            retentionPct = st.retention_pct || 0.0;
            states = st.states || ({ "new": 0, "learning": 0, "review": 0, "relearning": 0, "suspended": 0, "total": 0 });

            var raw = st.heatmap || [];
            var cells = [];
            if (raw.length > 0) {
                var pad = raw[0].weekday || 0;
                for (var p = 0; p < pad; p++) {
                    cells.push({ date: "", count: 0, level: -1 });
                }
                for (var i = 0; i < raw.length; i++) {
                    cells.push(raw[i]);
                }
            }
            heatmapCells = cells;

            var fc = st.forecast || [];
            var mx = 1;
            for (var j = 0; j < fc.length; j++) {
                if ((fc[j].count || 0) > mx) mx = fc[j].count;
            }
            maxForecast = mx;
            forecast = fc;
        });
    }

    Connections {
        target: appRoot
        function onCollectionUpdated() { refreshStats(); }
    }

    Component.onCompleted: refreshStats()

    header: PageHeader {
        id: statsHeader
        title: "Statistics"
        trailingActionBar.actions: [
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

        Flickable {
            anchors.top: parent.top
            anchors.topMargin: statsHeader.height
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            contentWidth: width
            contentHeight: statsCol.implicitHeight + units.gu(5)
            clip: true

            ColumnLayout {
                id: statsCol
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(parent.width - units.gu(3), units.gu(72))
                y: units.gu(1.8)
                spacing: units.gu(1.8)

                // KPI Grid (2x2)
                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    rowSpacing: units.gu(1)
                    columnSpacing: units.gu(1)

                    Repeater {
                        model: [
                            { title: "Streak",   val: streak + " d",           sub: "Best: " + longestStreak + " d", col: palette.warningColor },
                            { title: "Retention",val: retentionPct + "%",      sub: "Review pass rate",              col: palette.successColor },
                            { title: "Today",    val: String(reviewsToday),    sub: "Total: " + totalReviews,        col: palette.accent },
                            { title: "Cards",    val: String(states.total || 0), sub: (states.review || 0) + " review · " + (states["new"] || 0) + " new", col: palette.textPrimary }
                        ]
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: kpiCol.implicitHeight + units.gu(2.2)
                            radius: units.gu(1.1)
                            color: palette.cardBg
                            border.width: 1
                            border.color: palette.borderSubtle

                            ColumnLayout {
                                id: kpiCol
                                anchors.fill: parent
                                anchors.margins: units.gu(1.1)
                                spacing: units.gu(0.3)

                                Label {
                                    text: modelData.title
                                    fontSize: "x-small"
                                    color: palette.textSecondary
                                }
                                Label {
                                    text: modelData.val
                                    fontSize: "x-large"
                                    font.bold: true
                                    color: modelData.col
                                }
                                Label {
                                    text: modelData.sub
                                    fontSize: "x-small"
                                    color: palette.textSecondary
                                    elide: Text.ElideRight
                                }
                            }
                        }
                    }
                }

                // 365-Day Review Heatmap
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: hmCol.implicitHeight + units.gu(2.4)
                    radius: units.gu(1.1)
                    color: palette.cardBg
                    border.width: 1
                    border.color: palette.borderSubtle

                    ColumnLayout {
                        id: hmCol
                        anchors.fill: parent
                        anchors.margins: units.gu(1.2)
                        spacing: units.gu(1)

                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                Layout.fillWidth: true
                                text: "365-Day Review Heatmap"
                                fontSize: "medium"
                                font.bold: true
                                color: palette.textPrimary
                            }
                            Row {
                                spacing: units.gu(0.35)
                                Label { text: "Less"; fontSize: "x-small"; color: palette.textSecondary }
                                Repeater {
                                    model: [0, 1, 2, 3, 4]
                                    delegate: Rectangle {
                                        width: units.gu(1.2)
                                        height: units.gu(1.2)
                                        radius: units.dp(2)
                                        color: palette.heatmapColor(modelData)
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                }
                                Label { text: "More"; fontSize: "x-small"; color: palette.textSecondary }
                            }
                        }

                        Flickable {
                            id: heatmapFlick
                            Layout.fillWidth: true
                            height: hmGrid.implicitHeight + units.gu(0.5)
                            contentWidth: hmGrid.implicitWidth
                            contentHeight: height
                            clip: true

                            onContentWidthChanged: {
                                if (contentWidth > width) {
                                    contentX = contentWidth - width;
                                }
                            }

                            Grid {
                                id: hmGrid
                                flow: Grid.TopToBottom
                                rows: 7
                                spacing: units.dp(3)

                                Repeater {
                                    model: statsPage.heatmapCells
                                    delegate: Rectangle {
                                        width: units.gu(1.5)
                                        height: units.gu(1.5)
                                        radius: units.dp(2)
                                        color: modelData.level < 0 ? "transparent" : palette.heatmapColor(modelData.level)

                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: modelData.level >= 0
                                            onClicked: {
                                                statsPage.selectedDayText = modelData.date + ": " + modelData.count
                                                    + " review" + (modelData.count === 1 ? "" : "s");
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            text: statsPage.selectedDayText
                            fontSize: "x-small"
                            color: palette.textSecondary
                        }
                    }
                }

                // Cards by State
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: stCol.implicitHeight + units.gu(2.4)
                    radius: units.gu(1.1)
                    color: palette.cardBg
                    border.width: 1
                    border.color: palette.borderSubtle

                    ColumnLayout {
                        id: stCol
                        anchors.fill: parent
                        anchors.margins: units.gu(1.2)
                        spacing: units.gu(0.9)

                        Label {
                            text: "Cards by State"
                            fontSize: "medium"
                            font.bold: true
                            color: palette.textPrimary
                        }

                        Repeater {
                            model: [
                                { label: "New",        count: states["new"] || 0,      col: palette.newBadge },
                                { label: "Learning",   count: (states.learning || 0) + (states.relearning || 0), col: palette.learnBadge },
                                { label: "Review",     count: states.review || 0,      col: palette.reviewBadge },
                                { label: "Suspended",  count: states.suspended || 0,   col: palette.textSecondary }
                            ]
                            delegate: RowLayout {
                                Layout.fillWidth: true
                                spacing: units.gu(1)

                                Label {
                                    Layout.preferredWidth: units.gu(10)
                                    text: modelData.label
                                    fontSize: "small"
                                    color: palette.textPrimary
                                }
                                Rectangle {
                                    Layout.fillWidth: true
                                    height: units.gu(1.6)
                                    radius: units.gu(0.8)
                                    color: palette.elevatedBg

                                    Rectangle {
                                        height: parent.height
                                        width: (states.total || 0) > 0
                                               ? Math.max(modelData.count > 0 ? units.gu(0.8) : 0, parent.width * (modelData.count / states.total))
                                               : 0
                                        radius: parent.radius
                                        color: modelData.col
                                    }
                                }
                                Label {
                                    Layout.preferredWidth: units.gu(5)
                                    horizontalAlignment: Text.AlignRight
                                    text: modelData.count
                                    fontSize: "small"
                                    font.bold: true
                                    color: palette.textPrimary
                                }
                            }
                        }
                    }
                }

                // 14-Day Upcoming Forecast
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: fcCol.implicitHeight + units.gu(2.4)
                    radius: units.gu(1.1)
                    color: palette.cardBg
                    border.width: 1
                    border.color: palette.borderSubtle

                    ColumnLayout {
                        id: fcCol
                        anchors.fill: parent
                        anchors.margins: units.gu(1.2)
                        spacing: units.gu(1)

                        Label {
                            text: "Upcoming 14-Day Review Forecast"
                            fontSize: "medium"
                            font.bold: true
                            color: palette.textPrimary
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            height: units.gu(14)
                            spacing: units.dp(4)

                            Repeater {
                                model: statsPage.forecast
                                delegate: ColumnLayout {
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    spacing: units.dp(3)

                                    Label {
                                        Layout.alignment: Qt.AlignHCenter
                                        text: modelData.count > 0 ? modelData.count : ""
                                        fontSize: "xx-small"
                                        color: palette.textSecondary
                                    }

                                    Item {
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true

                                        Rectangle {
                                            anchors.bottom: parent.bottom
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            height: modelData.count > 0
                                                    ? Math.max(units.dp(4), parent.height * (modelData.count / statsPage.maxForecast))
                                                    : units.dp(2)
                                            radius: units.dp(3)
                                            color: modelData.day_offset === 0 ? palette.accent : palette.reviewBadge
                                            opacity: modelData.count > 0 ? 1.0 : 0.25
                                        }
                                    }

                                    Label {
                                        Layout.alignment: Qt.AlignHCenter
                                        text: (index === 0 || index === 3 || index === 7 || index === 13) ? modelData.label : ""
                                        fontSize: "xx-small"
                                        color: palette.textSecondary
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
