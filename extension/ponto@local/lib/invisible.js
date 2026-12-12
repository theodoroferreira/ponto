// A layer that is visible on the monitor but absent from screen capture.
// GNOME Shell 50 / Mutter 50 only. See docs/ARCHITECTURE.md.
//
//  - Monitor screencasts either repaint the stage into their own framebuffer
//    (stage paint_to_framebuffer/_to_buffer) or blit the monitor framebuffer
//    right after the stage's actors are painted (AFTER_ACTOR_PAINT watch,
//    inside MetaStage's paint vfunc), before the buffer swap.
//  - LatePaintEffect wraps the stage paint: it paints everything first (the
//    blit happens in there) and only then paints the layer, so the layer lands
//    in the framebuffer after the copy and before the swap.
//  - It paints the layer only into the framebuffer of the view being redrawn
//    (recorded on 'before-paint'), never into offscreen captures/screenshots.
//  - The layer's area is queued for redraw on every 'before-update', so stale
//    layer pixels in the back buffer are always repainted before any blit.
//  - setCapturable(true) turns all of that off for the layer: it is painted
//    like any other actor, so it shows up in recordings and screenshots.

import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

// Paints nothing during normal stage traversal. A plain Clutter.Actor draws
// nothing itself (an St widget at the root would still draw its background
// through paint_node), so gating the children is enough.
export const HiddenPanel = GObject.registerClass(
class HiddenPanel extends Clutter.Actor {
    _init(params) {
        super._init(params);
        this.allowPaint = false;
        this.capturable = false;  // painted in the normal traversal (captured)
    }

    vfunc_paint(paintContext) {
        if (this.allowPaint || this.capturable)
            super.vfunc_paint(paintContext);
    }
});

export const LatePaintEffect = GObject.registerClass(
class LatePaintEffect extends Clutter.Effect {
    _init(params) {
        super._init(params);
        this.panel = null;
        this.viewFramebuffer = null;
    }

    vfunc_paint(_node, paintContext, _flags) {
        this.get_actor().continue_paint(paintContext);

        const panel = this.panel;
        if (!panel || panel.capturable || !this.viewFramebuffer ||
            paintContext.get_framebuffer() !== this.viewFramebuffer)
            return;

        panel.allowPaint = true;
        try {
            panel.paint(paintContext);
        } finally {
            panel.allowPaint = false;
        }
    }
});

export class InvisibleLayer {
    constructor() {
        this._actor = null;
        this._effect = null;
        this._signals = [];
        this._updateId = 0;
        this._visible = true;
        this._capturable = false;
    }

    get capturable() {
        return this._capturable;
    }

    // true: the layer is drawn like a normal actor and appears in recordings,
    // screenshots and screen sharing. false (default): monitor only.
    setCapturable(capturable) {
        this._capturable = Boolean(capturable);
        if (!this._actor)
            return;
        this._actor.capturable = this._capturable;
        this._actor.queue_redraw();
        global.stage.queue_redraw();
    }

    get actor() {
        return this._actor;
    }

    get visible() {
        return this._visible;
    }

    enable() {
        if (this._actor)
            return;
        this._actor = new HiddenPanel({reactive: false});
        Main.layoutManager.uiGroup.add_child(this._actor);

        this._effect = new LatePaintEffect();
        this._effect.panel = this._actor;
        global.stage.add_effect(this._effect);

        const stage = global.stage;
        this._signals = [
            stage.connect('before-paint', (_stage, view) => {
                if (this._effect)
                    this._effect.viewFramebuffer = view.get_framebuffer();
            }),
            stage.connect('after-paint', () => {
                if (this._effect)
                    this._effect.viewFramebuffer = null;
            }),
        ];
        this._actor.capturable = this._capturable;
        this.setVisible(this._visible);
    }

    setVisible(visible) {
        this._visible = visible;
        if (!this._actor)
            return;
        this._actor.visible = visible;
        if (visible && !this._updateId) {
            this._updateId = global.stage.connect('before-update',
                () => this._actor?.queue_redraw());
        } else if (!visible && this._updateId) {
            global.stage.disconnect(this._updateId);
            this._updateId = 0;
        }
        global.stage.queue_redraw();
    }

    disable() {
        if (this._updateId) {
            global.stage.disconnect(this._updateId);
            this._updateId = 0;
        }
        for (const id of this._signals)
            global.stage.disconnect(id);
        this._signals = [];
        if (this._effect) {
            global.stage.remove_effect(this._effect);
            this._effect = null;
        }
        if (this._actor) {
            this._actor.destroy();
            this._actor = null;
        }
    }
}
