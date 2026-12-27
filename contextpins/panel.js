// An optional macOS panel. It only returns what the user submits.
ObjC.import("AppKit");

function build(project, tasks) {
    const alert = $.NSAlert.alloc.init;
    alert.messageText = "Add a note to Codex";
    alert.informativeText = "Share a fact with the next supported tool result. A note waits up to an hour and expires when the turn ends.";
    const icon = $.NSImage.imageWithSystemSymbolNameAccessibilityDescription("pin.fill", "ContextPins");
    if (icon) alert.icon = icon;
    const add = alert.addButtonWithTitle("Add note");
    add.keyEquivalent = "\r";
    add.keyEquivalentModifierMask = $.NSEventModifierFlagCommand;
    const cancel = alert.addButtonWithTitle("Cancel");
    cancel.keyEquivalent = "\x1b";

    const frame = $.NSMakeRect;
    const box = $.NSView.alloc.initWithFrame(frame(0, 0, 358, 186));
    const label = $.NSTextField.labelWithString(project);
    label.frame = frame(3, 165, 352, 19);
    label.lineBreakMode = $.NSLineBreakByTruncatingMiddle;
    label.font = $.NSFont.boldSystemFontOfSize(13);
    box.addSubview(label);

    const choice = $.NSPopUpButton.alloc.initWithFramePullsDown(frame(0, 133, 358, 28), false);
    if (tasks.length > 1) {
        choice.addItemWithTitle("Choose a chat…");
        tasks.forEach(task => choice.addItemWithTitle(task.label));
        choice.setAccessibilityLabel("Active chat");
        box.addSubview(choice);
    } else {
        const chat = $.NSTextField.labelWithString(tasks[0].label);
        chat.frame = frame(3, 142, 352, 19);
        chat.textColor = $.NSColor.secondaryLabelColor;
        box.addSubview(chat);
    }

    const scroll = $.NSScrollView.alloc.initWithFrame(frame(3, 25, 352, 100));
    scroll.borderType = $.NSBezelBorder;
    scroll.hasVerticalScroller = true;
    scroll.autohidesScrollers = true;
    const note = $.NSTextView.alloc.initWithFrame(frame(0, 0, 348, 96));
    note.richText = false;
    note.allowsUndo = true;
    note.font = $.NSFont.systemFontOfSize(14);
    note.automaticQuoteSubstitutionEnabled = false;
    note.automaticDashSubstitutionEnabled = false;
    note.automaticTextReplacementEnabled = false;
    note.automaticSpellingCorrectionEnabled = false;
    note.textContainerInset = $.NSMakeSize(5, 8);
    note.verticallyResizable = true;
    note.horizontallyResizable = false;
    note.textContainer.widthTracksTextView = true;
    note.setAccessibilityLabel("Note");
    scroll.documentView = note;
    box.addSubview(scroll);

    const help = $.NSTextField.labelWithString("Use only facts you’d share in this chat.       ⌘↩ to add");
    help.font = $.NSFont.systemFontOfSize(12);
    help.textColor = $.NSColor.secondaryLabelColor;
    help.frame = frame(3, 0, 352, 18);
    box.addSubview(help);
    alert.accessoryView = box;
    alert.window.initialFirstResponder = note;
    return {alert, choice, note, help, add, cancel};
}

function editingMenu() {
    // osascript does not supply an Edit menu for an NSTextView.
    const menu = $.NSMenu.alloc.initWithTitle("ContextPins");
    const edit = $.NSMenu.alloc.initWithTitle("Edit");
    const item = menu.addItemWithTitleActionKeyEquivalent("Edit", null, "");
    menu.setSubmenuForItem(edit, item);
    [["Undo", "undo:", "z"], ["Cut", "cut:", "x"], ["Copy", "copy:", "c"],
     ["Paste", "paste:", "v"], ["Select All", "selectAll:", "a"]].forEach(parts => {
        edit.addItemWithTitleActionKeyEquivalent(parts[0], parts[1], parts[2]);
    });
    return menu;
}

function run() {
    const raw = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
    const data = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(raw, $.NSUTF8StringEncoding)));
    const app = $.NSApplication.sharedApplication;
    app.mainMenu = editingMenu();
    const sheet = build(data.project, data.tasks);
    app.activateIgnoringOtherApps(true);
    if ("draft" in data) {
        sheet.alert.messageText = data.confirmed ? "This note wasn’t sent" : "Couldn’t confirm this note";
        sheet.alert.informativeText = data.reason;
        sheet.note.string = data.draft;
        sheet.note.editable = false;
        sheet.note.selectAll(null);
        sheet.add.hidden = true;
        sheet.add.enabled = false;
        sheet.cancel.title = "Close";
        sheet.help.stringValue = "Copy the text with ⌘C before closing.";
        sheet.alert.runModal;
        return "null";
    }
    if (data.headerBytes) {
        sheet.alert.informativeText = "Check the selected chat. You can paste its full ID or link on the first line, then add your note below.";
    }
    if (typeof data.revise === "string") {
        sheet.alert.informativeText = data.reason;
        sheet.note.string = data.revise;
    }
    return submit(sheet, data);
}

function submit(sheet, data) {
    while (Number(sheet.alert.runModal) === Number($.NSAlertFirstButtonReturn)) {
        const idx = data.tasks.length > 1 ? Number(sheet.choice.indexOfSelectedItem) - 1 : 0;
        const text = ObjC.unwrap(sheet.note.string);
        const size = Number($(text).lengthOfBytesUsingEncoding($.NSUTF8StringEncoding));
        // Python verifies the address and the actual body before saving.
        const extra = text.includes("\n") ? data.headerBytes || 0 : 0;
        if (idx >= 0 && text.trim() && size <= data.maxBytes + extra) {
            return JSON.stringify({index: idx, text});
        }
        sheet.help.textColor = $.NSColor.systemOrangeColor;
        if (idx < 0) sheet.help.stringValue = "Choose a chat before adding your note.";
        else if (!text.trim()) sheet.help.stringValue = "Write a note first.";
        else sheet.help.stringValue = "Shorten the note to " + data.maxBytes + " UTF-8 bytes.";
    }
    return "null";
}
