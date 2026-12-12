// Global shortcuts registered by the Shell (the only way on Wayland).

import Meta from 'gi://Meta';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const REPEATING = new Set(['scroll-up', 'scroll-down', 'move-up', 'move-down', 'move-left', 'move-right']);

let registered = [];

export function registerKeys(settings, handlers) {
    unregisterKeys();
    for (const [name, handler] of Object.entries(handlers)) {
        const flags = REPEATING.has(name) ? Meta.KeyBindingFlags.NONE
            : Meta.KeyBindingFlags.IGNORE_AUTOREPEAT;
        const action = Main.wm.addKeybinding(name, settings, flags, Shell.ActionMode.ALL, () => {
            try {
                handler();
            } catch (e) {
                console.error(`ponto: shortcut ${name} failed: ${e.message}`);
            }
        });
        if (action !== Meta.KeyBindingAction.NONE)
            registered.push(name);
        else
            console.warn(`ponto: could not register shortcut ${name}`);
    }
}

export function unregisterKeys() {
    for (const name of registered)
        Main.wm.removeKeybinding(name);
    registered = [];
}
