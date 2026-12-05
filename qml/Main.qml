import QtQuick 2.12
import QtQuick.Window 2.12
import QtQuick.Layouts 1.12
import Lomiri.Components 1.3
import Lomiri.Content 1.3
import io.thp.pyotherside 1.5

Window {
    id: rootWindow
    visible: true
    title: "DeckRepeat"
    color: appPalette.pageBg
    width: Screen.width > 0 ? Screen.width : units.gu(45)
    height: Screen.height > 0 ? Screen.height : units.gu(75)
    // Lomiri/Mir Staged-mode low-chrome fullscreen flag (0x00800000) hides top panel edge-to-edge
    flags: Qt.Window | 0x00800000
    visibility: appPalette.fullScreen ? Window.FullScreen : Window.AutomaticVisibility

    ThemePalette {
        id: appPalette
    }

    Component.onCompleted: {
        mainView.applyFullScreen(appPalette.fullScreen);
    }

    Timer {
        interval: 250
        running: true
        repeat: false
        onTriggered: {
            if (appPalette.fullScreen && rootWindow.visibility !== Window.FullScreen) {
                mainView.applyFullScreen(true);
            }
        }
    }

    MainView {
        id: mainView
        objectName: "mainView"
        applicationName: "deckrepeat.plm"
        automaticOrientation: true
        anchorToKeyboard: true
        anchors.fill: parent

        theme.name: appPalette.lomiriThemeName()
        backgroundColor: appPalette.pageBg

        property bool backendReady: false
        property bool busyImport: false
        property string toastText: ""
        property bool toastError: false
        property var pendingImports: []
        property var activeImportTransfer: null
        property var importContentType: ContentType.Documents

        signal collectionUpdated()
        signal importCompleted(var payload)

        function applyFullScreen(enabled) {
            if (enabled) {
                rootWindow.flags = Qt.Window | 0x00800000;
                rootWindow.visibility = Window.FullScreen;
                rootWindow.showFullScreen();
            } else {
                rootWindow.visibility = Window.Windowed;
                rootWindow.showNormal();
            }
        }

        function toggleFullScreen() {
            var next = !appPalette.fullScreen;
            appPalette.setFullScreen(next);
            applyFullScreen(next);
            showToast(next ? "Fullscreen enabled (F11 to exit)" : "Windowed mode", false);
        }

        function exitFullScreen() {
            if (appPalette.fullScreen || rootWindow.visibility === Window.FullScreen) {
                appPalette.setFullScreen(false);
                applyFullScreen(false);
            }
        }

        function showToast(msg, isError) {
            if (!msg) return;
            toastText = msg;
            toastError = !!isError;
            toastTimer.restart();
        }

        Timer {
            id: toastTimer
            interval: 3400
            repeat: false
            onTriggered: mainView.toastText = ""
        }

        Item {
            anchors.fill: parent
            focus: true
            Keys.onPressed: {
                if (event.key === Qt.Key_F11) {
                    mainView.toggleFullScreen();
                    event.accepted = true;
                } else if (event.key === Qt.Key_Escape && appPalette.fullScreen) {
                    mainView.exitFullScreen();
                    event.accepted = true;
                } else {
                    event.accepted = false;
                }
            }
        }

        Python {
            id: py
            Component.onCompleted: {
                var rootPath = Qt.resolvedUrl("..").toString().replace(/^file:\/\//, "");
                if (rootPath.endsWith("/")) {
                    rootPath = rootPath.slice(0, -1);
                }
                addImportPath(rootPath);
                importModule("src.app_backend", function() {
                    py.call("src.app_backend.init_app", [], function() {
                        mainView.backendReady = true;
                        mainView.collectionUpdated();
                        if (mainView.pendingImports.length > 0) {
                            var queued = mainView.pendingImports.slice();
                            mainView.pendingImports = [];
                            for (var i = 0; i < queued.length; i++) {
                                mainView.importFilePath(queued[i]);
                            }
                        }
                    });
                });
            }

            onError: {
                console.log("PyOtherSide error:", traceback);
                mainView.showToast("Backend error: " + traceback, true);
            }
        }

        Connections {
            target: py
            function onReceived(args) {
                if (!args || args.length === 0) return;
                var eventName = args[0];
                var payload = args.length > 1 ? args[1] : {};
                if (eventName === "collection_changed") {
                    mainView.collectionUpdated();
                } else if (eventName === "import_progress") {
                    if (payload && payload.message) {
                        mainView.showToast(payload.message, false);
                    }
                } else if (eventName === "import_finished") {
                    mainView.busyImport = false;
                    mainView.importCompleted(payload);
                    mainView.collectionUpdated();
                    if (payload && payload.message) {
                        mainView.showToast(payload.message, !payload.ok);
                    }
                }
            }
        }

        function pyCall(funcName, argsList, cb) {
            if (!backendReady) return;
            py.call("src.app_backend." + funcName, argsList || [], cb || function() {});
        }

        function importFilePath(pathOrUri) {
            if (!pathOrUri) return;
            if (!backendReady) {
                var next = pendingImports.slice();
                next.push(pathOrUri);
                pendingImports = next;
                return;
            }
            busyImport = true;
            showToast("Importing deck package...", false);
            pyCall("import_file_async", [pathOrUri]);
        }

        function handleIncomingTransfer(transfer) {
            if (!transfer || !transfer.items) return;
            var found = false;
            for (var i = 0; i < transfer.items.length; i++) {
                var item = transfer.items[i];
                if (item.url && item.url.toString().length > 0) {
                    found = true;
                    importFilePath(item.url.toString());
                }
            }
            if (!found) {
                showToast("Shared item had no file path.", true);
            }
            try {
                transfer.finalize();
            } catch (e) {
                try {
                    transfer.state = ContentTransfer.Collected;
                } catch (e2) {}
            }
        }

        function openImportPicker() {
            importPeerOverlay.visible = true;
        }

        function openExportPicker(fileUri, titleText) {
            exportPeerOverlay.exportUri = fileUri || "";
            exportPeerOverlay.headerTitle = titleText || "Share Exported File";
            exportPeerOverlay.visible = true;
        }

        Connections {
            target: ContentHub
            onShareRequested: mainView.handleIncomingTransfer(transfer)
            onImportRequested: mainView.handleIncomingTransfer(transfer)
        }

        PageStack {
            id: pageStack
            anchors.fill: parent

            Component.onCompleted: {
                pageStack.push(Qt.resolvedUrl("DecksPage.qml"), {
                    appRoot: mainView,
                    palette: appPalette
                });
            }
        }

        // ContentHub Import Picker Overlay
        Rectangle {
            id: importPeerOverlay
            visible: false
            anchors.fill: parent
            color: appPalette.pageBg
            z: 50

            PageHeader {
                id: impHeader
                title: "Import .apkg or .json Backup"
                leadingActionBar.actions: [
                    Action {
                        iconName: "close"
                        text: "Cancel"
                        onTriggered: importPeerOverlay.visible = false
                    }
                ]
            }

            RowLayout {
                id: impTypeBar
                anchors.top: impHeader.bottom
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: units.gu(1)
                height: units.gu(4.5)
                spacing: units.gu(1)

                Button {
                    Layout.fillWidth: true
                    text: "Documents"
                    color: mainView.importContentType === ContentType.Documents ? appPalette.accent : appPalette.elevatedBg
                    onClicked: mainView.importContentType = ContentType.Documents
                }
                Button {
                    Layout.fillWidth: true
                    text: "All Files"
                    color: mainView.importContentType === ContentType.All ? appPalette.accent : appPalette.elevatedBg
                    onClicked: mainView.importContentType = ContentType.All
                }
            }

            ContentPeerPicker {
                anchors.top: impTypeBar.bottom
                anchors.topMargin: units.gu(0.5)
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                showTitle: false
                contentType: mainView.importContentType
                handler: ContentHandler.Source
                onPeerSelected: {
                    importPeerOverlay.visible = false;
                    mainView.activeImportTransfer = peer.request();
                    if (mainView.activeImportTransfer) {
                        mainView.activeImportTransfer.stateChanged.connect(function() {
                            if (mainView.activeImportTransfer.state === ContentTransfer.Charged) {
                                mainView.handleIncomingTransfer(mainView.activeImportTransfer);
                            }
                        });
                    }
                }
                onCancelPressed: importPeerOverlay.visible = false
            }
        }

        // ContentHub Export/Share Picker Overlay
        Rectangle {
            id: exportPeerOverlay
            visible: false
            anchors.fill: parent
            color: appPalette.pageBg
            z: 51
            property string exportUri: ""
            property string headerTitle: "Share Exported File"

            PageHeader {
                id: expHeader
                title: exportPeerOverlay.headerTitle
                leadingActionBar.actions: [
                    Action {
                        iconName: "close"
                        text: "Close"
                        onTriggered: exportPeerOverlay.visible = false
                    }
                ]
            }

            ContentPeerPicker {
                anchors.top: expHeader.bottom
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                showTitle: false
                contentType: ContentType.Documents
                handler: ContentHandler.Destination
                onPeerSelected: {
                    exportPeerOverlay.visible = false;
                    var tr = peer.request();
                    if (tr) {
                        var item = Qt.createQmlObject('import Lomiri.Content 1.3; ContentItem {}', tr);
                        item.url = exportPeerOverlay.exportUri;
                        tr.items = [item];
                        tr.state = ContentTransfer.Charged;
                        mainView.showToast("Export shared", false);
                    }
                }
                onCancelPressed: exportPeerOverlay.visible = false
            }
        }

        // Toast bar
        Rectangle {
            id: toastBar
            visible: mainView.toastText.length > 0
            z: 999
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: units.gu(2.5)
            width: Math.min(parent.width - units.gu(4), toastLabel.implicitWidth + units.gu(4))
            height: Math.max(units.gu(4.6), toastLabel.implicitHeight + units.gu(2))
            radius: units.gu(1.2)
            color: mainView.toastError ? "#991B1B" : (appPalette.isDark ? "#1E293B" : "#111827")
            border.width: 1
            border.color: mainView.toastError ? "#EF4444" : appPalette.accent

            Label {
                id: toastLabel
                anchors.centerIn: parent
                width: Math.min(implicitWidth, mainView.width - units.gu(8))
                text: mainView.toastText
                color: "#FFFFFF"
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignHCenter
                fontSize: "small"
            }

            MouseArea {
                anchors.fill: parent
                onClicked: mainView.toastText = ""
            }
        }
    }
}
